### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze T-BC/T-TSC Class C noise tolerance (PERF-TBC002-R1/R2)"""

import numpy as np
from pandas import DataFrame

from .analyzer import Analyzer
from .holdover import _dataframe
from .pmc import STATE_LOCKED
from .ptp4l import _port_dataframe

LOCKED_STATES = frozenset({'s2', 's3'})


def _master_dataframe(rows):
    """Return a `DataFrame` of selected-master-clock events, sorted by timestamp"""
    columns = ('timestamp', 'clock_id')
    rows = list(rows)
    frame = DataFrame.from_records(rows, columns=columns) if rows else DataFrame(columns=columns)
    if not frame.empty:
        frame['timestamp'] = frame['timestamp'].apply(float)
        frame.sort_values('timestamp', inplace=True, ignore_index=True)
    return frame


def _cloud_event_dataframe(rows):
    """Return a `DataFrame` of published CloudEvents, sorted by timestamp"""
    columns = ('timestamp', 'event_type', 'latency_ns')
    rows = list(rows)
    frame = DataFrame.from_records(rows, columns=columns) if rows else DataFrame(columns=columns)
    if not frame.empty:
        frame['timestamp'] = frame['timestamp'].apply(float)
        frame.sort_values('timestamp', inplace=True, ignore_index=True)
    return frame


def _fit_step_amplitudes(frame, steps):
    """Return the per-step fitted amplitude (ns) of each stimulus tone in
    `frame`'s time-error series, or None if it cannot be fit.

    Alignment-free: rather than windowing the series around each step
    (which would need the series' CLOCK_MONOTONIC timestamps aligned to
    the sweep's wall-clock events), every configured tone frequency is
    fit jointly - DC plus a sine/cosine pair per step - across the whole
    series at once. Each tone occupies a known fraction of the series
    (its dwell), so its segment amplitude is the fitted coefficient
    rescaled by series-duration/dwell; the joint solve accounts for
    cross-talk between the (near-)neighbouring tone frequencies.

    Beware: the rescale multiplies whatever non-tone energy sits at each
    step frequency (leaked clock wander, reference drift) by that same
    series-duration/dwell ratio - up to 5.5x at the tolerance table's
    longest steps - so where the series is wall-clock aligned to the
    sweep prefer _fit_step_amplitudes_windowed, which fits each tone
    over only its own dwell and leaves such energy in the residual.
    """
    if frame is None or frame.empty or not steps:
        return None
    t = frame.timestamp.to_numpy(dtype=float)
    y = frame.terror.to_numpy(dtype=float)
    n_basis = 1 + 2 * len(steps)
    if len(t) < 2 * n_basis:
        return None
    t = t - t[0]
    design = np.empty((len(t), n_basis))
    design[:, 0] = 1.0
    for i, step in enumerate(steps):
        design[:, 1 + 2 * i] = np.sin(2.0 * np.pi * step['hz'] * t)
        design[:, 2 + 2 * i] = np.cos(2.0 * np.pi * step['hz'] * t)
    coeff, _residuals, rank, _sv = np.linalg.lstsq(design, y, rcond=None)
    if rank != n_basis:
        return None
    total = float(t[-1])
    amplitudes = []
    for i, step in enumerate(steps):
        raw = float(np.hypot(coeff[1 + 2 * i], coeff[2 + 2 * i]))
        amplitudes.append(raw * total / step['dwell_s'] if step['dwell_s'] else None)
    return amplitudes


def _fit_step_amplitudes_windowed(frame, steps):
    """Return (amplitudes, residual-rms) lists of each stimulus step's
    tone as fitted in `frame`'s wall-clock-aligned time-error series, or
    (None, None) if it cannot be fit.

    The G.8273.2 Amd. 2 appendix VI option 3 method, as the reference
    noise-transfer script implements it: each step's tone is fit only
    over its own dwell window, with the window's DC (cTE) removed
    jointly with both quadratures, so the clock's own noise generation
    is left in the residual instead of leaking into the tone estimate -
    and nothing is rescaled by series-duration/dwell. Returns the
    residual RMS alongside each amplitude: it is the estimate of what
    the fit attributed to everything but the tone (the clock's own
    noise generation plus measurement noise), which bounds the
    amplitude's uncertainty. Steps whose window holds too few samples
    fit to None, without failing the rest.
    """
    if frame is None or frame.empty or not steps:
        return None, None
    t = frame.timestamp.to_numpy(dtype=float)
    y = frame.terror.to_numpy(dtype=float)
    finite = np.isfinite(y)
    amplitudes, residuals, any_samples = [], [], False
    for step in steps:
        start = float(step['epoch'])
        dwell = float(step['dwell_s'])
        window = finite & (t >= start) & (t < start + dwell)
        x = t[window] - start
        samples = y[window]
        if len(x) < max(4, int(2 * step['hz'] * dwell) + 4):
            amplitudes.append(None)
            residuals.append(None)
            continue
        any_samples = True
        phase = 2.0 * np.pi * step['hz'] * x
        design = np.column_stack((np.ones_like(x), np.sin(phase), np.cos(phase)))
        coeff, error, rank, _sv = np.linalg.lstsq(design, samples, rcond=None)
        if rank != 3 or not error.size:
            amplitudes.append(None)
            residuals.append(None)
            continue
        amplitudes.append(float(np.hypot(coeff[1], coeff[2])))
        residuals.append(float(np.sqrt(error[0] / len(x))))
    if not any_samples:
        return None, None
    return amplitudes, residuals


class NoiseToleranceAnalyzer():
    """Analyze whether a T-BC/T-TSC tolerates upstream input noise at the
    G.8271.1 network limit (clause 7.3) without losing lock, switching
    reference, or raising an alarm.

    Two rows of evidence come from the SUT's own daemon log:

    - the SUT's own upstream-facing ptp4l port's time-error series (the
      same `ptp4l/time-error` rows `OffsetToGrandmasterAnalyzer` uses),
      whose `state` column must stay in the locked set the whole window -
      any excursion is treated as the "alarm"/loss-of-lock evidence
    - the SUT's BMCA best-master-clock selection events
      (`SelectedMasterParser`): this line is only logged on (re)selection,
      so an unchanging clock identity across every event seen - including
      the common case of zero events in a steady window - is the "no
      reference switch" evidence

    A third, optional row of evidence is a downstream port's externally
    captured time error (the same capture `DownstreamTimeErrorAnalyzer`
    uses) - recorded for context, exactly as G.8273.2 specifies no output
    limit under tolerance conditions: clean output while the input is at
    the network limit is evidence the clock tolerated the noise, but it
    is not itself a pass/fail criterion here.

    When the harness itself applied the stimulus (the sweep event log of
    cmd/e2e.sh's noise sweep, wired through the grandmaster's
    NOISE_GEN_NP management ID), three further verdict criteria apply:

    - the T-BC must stay locked externally too: every downstream Announce
      it relays during the sweep must carry the upstream GM's clockClass
      (6) - a class change is a holdover entry, exactly what a tolerance
      test must catch, and the servo-state check above cannot see it
    - no CloudEvent may be published during the sweep:
      cloud-event-proxy publishes only on state changes, so any event in
      the window is an alarm/state change
    - the applied stimulus must be evidenced by analysis of both the
      SUT-internal perceived TR offset (the instantaneous
      master-minus-local-clock difference its TR port reports each sync -
      not a measurement of the input, but exactly the quantity the
      ptp-operator's in-spec evaluation consumes) and the externally
      measured output series, whose fitted amplitudes must jointly reach a
      floor fraction of the configured amplitude. This works at every
      frequency because the two series are complementary in the local
      clock: perceived = master - local, measured output = local -
      reference, so their amplitudes sum to the applied stimulus
      (master - reference) whatever the servo state - the local clock
      cancels. The external measurement alone cannot evidence the
      high-frequency steps: the T-BC rejects them, leaving only 2-3 ns of
      output against the monitor noise floor. The measured-output
      amplitudes use the G.8273.2 Amd. 2 appendix VI option 3 method (as
      the reference noise-transfer script implements it): each tone is
      fit by least squares over only its own dwell window with the
      window's cTE removed jointly, leaving the clock's own noise
      generation in the reported residual instead of leaking it into the
      tone estimate - without this, the clock's wander inflates the
      low-frequency tone amplitudes and masquerades as amplification.
      A tolerance test that does not evidence the noise it applied
      proves nothing about tolerance.

    An interrupted sweep still yields a verdict when a criterion already
    fired - the failure happened during stimulus the sweep did apply -
    while a clean but interrupted sweep stays inconclusive: it cannot
    show the full mask was tolerated. The analysis marks the sweep's
    completeness and the step the interruption cut short.
    """

    id_ = 'ptp4l/noise-tolerance'
    locked = LOCKED_STATES

    def __init__(self, config):
        self._transient = config.parameter('transient-period/s')
        self._duration_min = config.parameter('min-test-duration/s')
        try:
            self._evidence_floor = float(config.parameter('stimulus-evidence-floor'))
        except KeyError:
            self._evidence_floor = 0.5
        self._upstream = None
        self._master_events = None
        self._downstream = None
        self._announce = None
        self._cloud_events = None
        self._sweep = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, upstream_rows, master_events, downstream_rows=(),
                announce_rows=(), cloud_event_rows=(), sweep_events=(),
                transition_rows=()):
        """Collect data.

        `upstream_rows` and `master_events` come from the SUT's own daemon
        log: `upstream_rows` is a sequence of ptp4l time-error rows (as
        parsed by TimeErrorParser) for the SUT's upstream-facing port,
        `master_events` a sequence of rows (as parsed by
        SelectedMasterParser) of its BMCA master-selection events.

        `downstream_rows`, if given, is a sequence of ptp4l time-error rows
        from an externally captured downstream port (as used by
        DownstreamTimeErrorAnalyzer) - recorded for context only, and used
        to evidence the applied stimulus when one was configured.

        `announce_rows` (AnnounceClockClassParser), `cloud_event_rows`
        (EventLatencyParser) and `sweep_events` (the harness sweep
        script's JSONL event records) enable the stimulus-applied verdict
        criteria; without a sweep there is no stimulus to verify against
        and the analyzer judges only the SUT's response, as before.

        `transition_rows`, if given, is a sequence of (epoch, kind,
        detail) tuples parsed from the daemon log's own state-machine
        lines (BC FSM transitions and IPC messages sent to the
        cloud-event-proxy) - the daemon's internal view of the alarms,
        reported alongside the externally observed evidence.
        """
        self._upstream = _port_dataframe(upstream_rows)
        if not self._upstream.empty:
            tstart = self._upstream.iloc[0].timestamp + self._transient
            self._upstream = self._upstream[self._upstream.timestamp >= tstart].reset_index(drop=True)
        self._master_events = _master_dataframe(master_events)
        self._downstream = _port_dataframe(downstream_rows) if downstream_rows else DataFrame()
        self._announce = _dataframe(
            announce_rows,
            ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'),
        )
        self._cloud_events = _cloud_event_dataframe(cloud_event_rows)
        self._sweep = sorted(sweep_events, key=lambda event: float(event['epoch'])) if sweep_events else []
        self._transitions = sorted(transition_rows, key=lambda row: float(row[0])) if transition_rows else []

    def _sweep_bounds(self, *frames):
        """Return (start_epoch, end_epoch, complete) of the sweep, or
        ("error", reason).

        An incomplete sweep (no sweep_end event, or one not marked
        complete) still yields bounds: the window closes at the last
        captured data of `frames`, and the returned `complete` flag
        records the truncation. A clean but truncated sweep stays
        inconclusive - an interrupted run cannot show the full mask was
        tolerated - but a criterion that already fired stands: the
        failure happened during stimulus the sweep did apply.
        """
        starts = [e for e in self._sweep if e.get('event') == 'sweep_start']
        if not starts:
            return ("error", "incomplete sweep: no start event")
        start = float(starts[0]['epoch'])
        ends = [e for e in self._sweep if e.get('event') == 'sweep_end']
        if ends and ends[-1].get('complete', False):
            return (start, float(ends[-1]['epoch']), True)
        last = [float(f.timestamp.iloc[-1]) for f in frames
                if f is not None and not f.empty]
        if not last:
            return ("error", "incomplete sweep: no data captured after the sweep started")
        return (start, max(last), False)

    def _steps(self):
        """Return the sweep's stimulus step records"""
        return [e for e in self._sweep if e.get('event') == 'tone']

    def _stimulus_verdict(self, start_epoch, end_epoch, complete=True):
        """Verdict criteria that apply when the harness applied the stimulus"""
        # The T-BC must stay locked externally: every Announce relayed
        # during the sweep carries the upstream GM's clockClass.
        if self._announce.empty:
            return ("error", "no clockClass data during the sweep")
        before = self._announce[self._announce.timestamp < start_epoch]
        if before.empty:
            return ("error", "no clockClass data before the sweep")
        if before.iloc[-1].clock_class != STATE_LOCKED:
            return ("error", "T-BC not locked before the sweep")
        during = self._announce[
            (self._announce.timestamp >= start_epoch)
            & (self._announce.timestamp <= end_epoch)]
        if during.empty:
            return ("error", "no clockClass data during the sweep")
        if (during.clock_class != STATE_LOCKED).any():
            return (False, "clock class left locked during the sweep")

        # cloud-event-proxy publishes only on state changes, so any event
        # in the window is an alarm/state change.
        events = self._cloud_events[
            (self._cloud_events.timestamp >= start_epoch)
            & (self._cloud_events.timestamp <= end_epoch)]
        if len(events):
            return (False, f"cloud event raised during the sweep "
                           f"({events.iloc[0].event_type})")

        if not complete:
            # Nothing failed before the interruption, but the remaining
            # steps of the mask were never applied: inconclusive.
            return ("error", f"incomplete sweep: interrupted after stimulus step "
                             f"{len(self._steps())}; nothing failed before the "
                             f"interruption, but the remaining steps of the mask "
                             f"were never applied")

        # The applied stimulus must be evidenced by measurement (see the
        # class docstring): the complementary perceived TR offset and
        # externally measured output fits
        # must jointly reach the configured amplitude for every step.
        if self._downstream.empty:
            return ("error", "no downstream capture to evidence the applied stimulus")
        steps = self._steps()
        if not steps:
            return ("error", "sweep recorded no stimulus steps")
        upstream_amplitudes = _fit_step_amplitudes(self._upstream, steps)
        downstream_amplitudes, downstream_residuals = _fit_step_amplitudes_windowed(
            self._downstream, steps)
        if downstream_amplitudes is None:
            # The wall-clock windowed fit found no samples in any step
            # window - fall back to the alignment-free global fit, whose
            # rescale (series-duration/dwell) inflates whatever non-tone
            # energy sits at each step frequency but still evidences the
            # tone itself.
            downstream_amplitudes = _fit_step_amplitudes(self._downstream, steps)
            downstream_residuals = None
        if upstream_amplitudes is None or downstream_amplitudes is None:
            return ("error", "stimulus steps cannot be fit on the measured series")
        self._step_amplitudes = (upstream_amplitudes, downstream_amplitudes)
        self._step_residuals = downstream_residuals
        for step, up, down in zip(steps, upstream_amplitudes, downstream_amplitudes):
            configured = 2.0 * float(step['amp_ns'])
            evidenced = 2.0 * ((up or 0.0) + (down or 0.0))
            if evidenced < self._evidence_floor * configured:
                return ("error", f"stimulus not evidenced at {step['hz']} Hz "
                                 f"({evidenced:.1f} ns pk-pk of {configured:.1f} ns configured pk-pk)")
        return (True, None)

    def _verdict(self, data):
        if data is None or data.empty:
            return ("error", "no data")
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
            return (False, "short test duration")
        if len(data) - 1 < self._duration_min:
            return (False, "short test samples")
        if frozenset(data.state.unique()).difference(self.locked):
            return (False, "lost lock")
        if len(self._master_events.clock_id.unique()) > 1:
            return (False, "reference switch detected")
        if self._sweep:
            bounds = self._sweep_bounds(self._announce, self._downstream, self._upstream)
            if bounds[0] == "error":
                return (bounds[0], bounds[1])
            return self._stimulus_verdict(*bounds)
        return (True, None)

    def _test(self):
        if self._result is not None:
            return
        (self._result, self._reason) = Analyzer._check_missing_samples(
            self._upstream, *self._verdict(self._upstream))

    def _explain(self):
        if self._analysis is not None:
            return
        self._test()
        data = self._upstream
        if data is None or data.empty:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        analysis = {
            'Perceived TR offset (ns)': Analyzer._statistics(data.terror, 'ns'),
            'Selected master clock IDs': self._master_events.clock_id.unique().tolist(),
        }
        lost_lock = data[~data.state.isin(self.locked)]
        analysis['Lock loss count'] = int(len(lost_lock))
        if not lost_lock.empty:
            first = lost_lock.iloc[0]
            analysis['First lock loss'] = {
                'timestamp': Analyzer._timestamp_from_dec(first.timestamp),
                'state': first.state,
            }
        if not self._downstream.empty:
            analysis['Measured output time error (ns)'] = Analyzer._statistics(self._downstream.terror, 'ns')
        else:
            analysis['Measured output time error (ns)'] = None

        if self._sweep:
            bounds = self._sweep_bounds(self._announce, self._downstream, self._upstream)
            if bounds[0] == "error":
                analysis['Sweep start'] = None
            else:
                start, end, complete = bounds
                analysis['Sweep start'] = Analyzer._timestamp_from_dec(start)
                analysis['Sweep'] = {
                    'start': Analyzer._timestamp_from_dec(start),
                    'end': Analyzer._timestamp_from_dec(end),
                    'complete': complete,
                }
            steps = self._steps()
            amplitudes = getattr(self, '_step_amplitudes', None)
            residuals = getattr(self, '_step_residuals', None)
            if amplitudes:
                upstream_amplitudes, downstream_amplitudes = amplitudes
            elif steps:
                # The verdict may have short-circuited before the evidence
                # gate (a failed criterion, or a truncated sweep): the fits
                # are still the report's evidence, so compute them here.
                upstream_amplitudes = _fit_step_amplitudes(self._upstream, steps)
                downstream_amplitudes, residuals = _fit_step_amplitudes_windowed(
                    self._downstream, steps)
                if downstream_amplitudes is None:
                    downstream_amplitudes = _fit_step_amplitudes(self._downstream, steps)
                    residuals = None
            else:
                upstream_amplitudes, downstream_amplitudes = None, None
            analysis['Evidence floor'] = self._evidence_floor
            analysis['Stimulus evidence per step'] = [
                {
                    'Frequency (Hz)': step['hz'],
                    'Configured peak (ns)': float(step['amp_ns']),
                    'Configured pk-pk (ns)': 2.0 * float(step['amp_ns']),
                    'Dwell (s)': float(step['dwell_s']),
                    'Truncated': bool(
                        bounds[0] != "error"
                        and float(step['epoch']) + float(step['dwell_s']) > bounds[1]),
                    'Perceived TR pk-pk (ns)': (
                        round(2.0 * upstream_amplitudes[i], 3)
                        if upstream_amplitudes and upstream_amplitudes[i] is not None else None),
                    'Measured output pk-pk (ns)': (
                        round(2.0 * downstream_amplitudes[i], 3)
                        if downstream_amplitudes and downstream_amplitudes[i] is not None else None),
                    'Residual (ns)': (
                        round(residuals[i], 3)
                        if residuals and residuals[i] is not None else None),
                }
                for i, step in enumerate(steps)
            ]
            if not self._cloud_events.empty and bounds[0] != "error":
                during = self._cloud_events[
                    (self._cloud_events.timestamp >= bounds[0])
                    & (self._cloud_events.timestamp <= bounds[1])]
                analysis['Cloud events during sweep'] = [
                    {
                        'Timestamp': Analyzer._timestamp_from_dec(row.timestamp),
                        'Event type': row.event_type,
                    }
                    for _, row in during.iterrows()
                ]

            # The daemon's own state-machine transitions (BC FSM and IPC
            # messages sent to the cloud-event-proxy) during the sweep:
            # its internal view of the alarms, complementing the
            # externally observed Announce clockClass and the published
            # CloudEvents above. Always included so that an empty table
            # in a passing run is itself the evidence that the daemon
            # stayed quiet - absence would be ambiguous.
            if bounds[0] != "error":
                analysis['Daemon state transitions during sweep'] = [
                    {
                        'Timestamp': Analyzer._timestamp_from_dec(float(ts)),
                        'Source': 'BC FSM' if kind == 'fsm' else 'IPC',
                        'Transition': detail,
                    }
                    for ts, kind, detail in self._transitions
                    if bounds[0] <= float(ts) <= bounds[1]
                ]
        self._analysis = analysis

    @property
    def result(self):
        """The boolean result from this analyzer's test of the collected data"""
        self._test()
        return self._result

    @property
    def reason(self):
        """A string qualifying :attr:`result` (or None if unqualified)"""
        self._test()
        return self._reason

    @property
    def timestamp(self):
        """The ISO 8601 date-time timestamp, when the test started"""
        self._explain()
        return self._timestamp

    @property
    def duration(self):
        """The test duration in seconds"""
        self._explain()
        return self._duration

    @property
    def analysis(self):
        """A structured analysis of the collected data"""
        self._explain()
        return self._analysis
