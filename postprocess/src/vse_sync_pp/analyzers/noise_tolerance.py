### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze T-BC/T-TSC Class C noise tolerance (PERF-TBC002-R1/R2)"""

from pandas import DataFrame

from .analyzer import Analyzer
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


class NoiseToleranceAnalyzer():
    """Analyze whether a T-BC/T-TSC tolerates upstream input noise at the
    G.8271.1 network limit (clause 7.3) without losing lock, switching
    reference, or raising an alarm.

    The noise itself is applied by external test equipment (a PTP
    impairment generator or analyser in emulated-GM mode) for the whole
    observation period - this harness has no such generator, so the
    stimulus and its conformance to the G.8271.1 mask must be verified
    independently by that equipment; this analyzer only judges the SUT's
    response, from data already collected by this harness.

    Two rows of evidence come from the SUT's own daemon log:

    - the SUT's own upstream-facing ptp4l port's time-error series (the
      same `ptp4l/time-error` rows `OffsetToGrandmasterAnalyzer` uses),
      whose `state` column must stay in the locked set the whole window -
      any excursion is treated as the "alarm"/loss-of-lock evidence, since
      this harness has no separate feed of Prometheus alerts or Kubernetes
      events to consult directly
    - the SUT's BMCA best-master-clock selection events
      (`SelectedMasterParser`): this line is only logged on (re)selection,
      so an unchanging clock identity across every event seen - including
      the common case of zero events in a steady window - is the "no
      reference switch" evidence

    A third, optional row of evidence is a downstream port's externally
    captured time error (the same capture `DownstreamTimeErrorAnalyzer`
    uses) - reported for context only, exactly as G.8273.2 specifies no
    output limit under tolerance conditions: clean output while the input
    is at the network limit is evidence the clock tolerated the noise, but
    it is not itself a pass/fail criterion here.
    """
    id_ = 'ptp4l/noise-tolerance'
    locked = LOCKED_STATES

    def __init__(self, config):
        self._transient = config.parameter('transient-period/s')
        self._duration_min = config.parameter('min-test-duration/s')
        self._upstream = None
        self._master_events = None
        self._downstream = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, upstream_rows, master_events, downstream_rows=()):
        """Collect data.

        `upstream_rows` and `master_events` come from the SUT's own daemon
        log: `upstream_rows` is a sequence of ptp4l time-error rows (as
        parsed by TimeErrorParser) for the SUT's upstream-facing port,
        `master_events` a sequence of rows (as parsed by
        SelectedMasterParser) of its BMCA master-selection events.

        `downstream_rows`, if given, is a sequence of ptp4l time-error rows
        from an externally captured downstream port (as used by
        DownstreamTimeErrorAnalyzer) - reported for context only.
        """
        self._upstream = _port_dataframe(upstream_rows)
        if not self._upstream.empty:
            tstart = self._upstream.iloc[0].timestamp + self._transient
            self._upstream = self._upstream[self._upstream.timestamp >= tstart].reset_index(drop=True)
        self._master_events = _master_dataframe(master_events)
        self._downstream = _port_dataframe(downstream_rows) if downstream_rows else DataFrame()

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
            'upstream_time_error/ns': Analyzer._statistics(data.terror, 'ns'),
            'selected_master_clock_ids': self._master_events.clock_id.unique().tolist(),
        }
        lost_lock = data[~data.state.isin(self.locked)]
        analysis['lock_loss_count'] = int(len(lost_lock))
        if not lost_lock.empty:
            first = lost_lock.iloc[0]
            analysis['first_lock_loss'] = {
                'timestamp': Analyzer._timestamp_from_dec(first.timestamp),
                'state': first.state,
            }
        if not self._downstream.empty:
            analysis['output_time_error/ns'] = Analyzer._statistics(self._downstream.terror, 'ns')
        else:
            analysis['output_time_error/ns'] = None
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
