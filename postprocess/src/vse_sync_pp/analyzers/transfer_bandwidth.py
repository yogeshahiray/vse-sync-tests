### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze the T-BC noise transfer bandwidth from an external measurement"""

import numpy as np

from .analyzer import Analyzer
from .holdover import _dataframe
from .pmc import STATE_LOCKED


def _fit_transfer(freqs, gains_db):
    """Fit the first-order low-pass transfer gain(f) = G0 - 10*log10(1 + (f/fc)^2).

    Return (G0, fc). fc is found by profiling over a dense log-grid of
    candidates: for each candidate the optimal DC gain is the least-squares
    constant (the mean of the gains shifted by the candidate's rolloff),
    so only fc needs a search.
    """
    lo = float(np.min(freqs)) / 10.0
    hi = float(np.max(freqs)) * 10.0
    best = None
    for fc in np.geomspace(lo, hi, 512):
        shifted = gains_db + 10.0 * np.log10(1.0 + (freqs / fc) ** 2)
        g0 = shifted.mean()
        sse = float(((shifted - g0) ** 2).sum())
        if best is None or sse < best[2]:
            best = (float(g0), float(fc), sse)
    return best[0], best[1]


class NoiseTransferBandwidthAnalyzer():
    """Verify the T-BC's noise transfer bandwidth falls within a target window.

    The stimulus is a sequence of sinusoidal time-error tones injected into
    the PTP input by the jumphost's grandmaster (the NOISE_GEN_NP
    management ID; see cmd/e2e.sh run_noise_transfer_sweep), at
    frequencies bracketing the target window with points on both sides, so
    the -3 dB point is located by fitting the measured transfer
    characteristic rather than asserted at a single frequency. The
    generator adds the tone to each Sync/Follow_Up correction field and
    subtracts it from Delay_Resp, so the stimulus reaches the T-BC as pure
    time error while the path delay measurement stays clean.

    The T-BC's response is measured externally: a free-running monitor on
    the jumphost, hardware-timestamped against the same GNSS-disciplined
    PHC the transmitter references, logs the downstream port's time error
    at 16 Hz. Each tone's output amplitude is recovered by a joint
    DC + sine + cosine least-squares fit over its measurement window
    (after the per-tone recovery period lets the servo transient decay),
    with ptp4l's per-sample path delay subtraction undone against the mean
    delay (a stable link assumed). The per-tone gain is 20*log10 of the
    ratio to the injected amplitude, and the fitted fc is the -3 dB
    bandwidth relative to the fitted DC gain G0.

    The verdict is inconclusive ("error") when the sweep is incomplete,
    the T-BC was not locked (clockClass 6) before the sweep, too few
    tones produced valid fits, the -3 dB crossing falls outside the
    measured frequency grid, or the grid is too coarse for the
    interpolated bandwidth to be resolved to better than the target
    window (the bracket around the crossing is at least as wide as the
    window itself). Tones during which the T-BC lost lock are excluded
    from the fit and reported as observations (repeated lock loss under
    a noise stimulus is the noise-tolerance test's verdict, not this
    test's - but data measured while alarm-flapping cannot certify the
    transfer characteristic). Otherwise it passes or fails according to
    whether the fitted bandwidth lies within the window.

    Like other multi-stream analyzers, this collects separately-sampled
    row streams rather than one, so it does not subclass the single-stream
    `Analyzer` base class. The monitor timestamps must already be aligned
    onto the wall-clock timeline by the caller (the sweep log's tone
    timestamps are wall-clock); the Announce dump's tcpdump timestamps
    are wall-clock already.
    """

    id_ = 'noise-transfer/bandwidth'

    def __init__(self, config):
        self._min_bw = float(config.parameter('min-bandwidth-hz'))
        self._max_bw = float(config.parameter('max-bandwidth-hz'))
        self._min_tones = int(config.parameter('min-tones'))
        self._bootstrap_samples = int(config.parameter('bootstrap-samples'))
        self._bootstrap_seed = int(config.parameter('bootstrap-seed'))
        self._announce = None
        self._monitor = None
        self._sweep = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, announce_rows, monitor_rows, sweep_events):
        """Collect parsed rows from the Announce dump and jumphost monitor
        streams, plus the sweep script's JSONL event records"""
        self._announce = _dataframe(
            announce_rows,
            ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'),
        )
        self._monitor = _dataframe(
            monitor_rows,
            ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'),
        )
        self._sweep = sorted(sweep_events, key=lambda event: float(event['epoch']))

    def _sweep_bounds(self):
        """Return (start_epoch, end_epoch, complete) of the sweep, or an error"""
        errors = [e for e in self._sweep if e.get('event') == 'sweep_error']
        if errors:
            return ("error", f"sweep aborted: {errors[0].get('reason', 'unknown reason')}")
        starts = [e for e in self._sweep if e.get('event') == 'sweep_start']
        ends = [e for e in self._sweep if e.get('event') == 'sweep_end']
        if not starts or not ends:
            return ("error", "incomplete sweep: missing start or end event")
        if not ends[-1].get('complete', False):
            return ("error", "incomplete sweep: injection was interrupted before the final tone")
        return float(starts[0]['epoch']), float(ends[-1]['epoch']), True

    def _tone_fits(self, corrected):
        """Fit each tone's output amplitude; return the per-tone results.

        Tones during which the T-BC's announced clockClass left 6 are
        excluded from the fit (data measured while alarm-flapping cannot
        certify the transfer characteristic) but reported as lock-loss
        observations.
        """
        tones = []
        lock_losses = []
        for event in self._sweep:
            if event.get('event') != 'tone':
                continue
            tone, lock_loss = self._fit_one_tone(corrected, event)
            tones.append(tone)
            if lock_loss is not None:
                lock_losses.append(lock_loss)
        self._lock_losses = lock_losses
        return tones

    def _fit_one_tone(self, corrected, event):
        """Return (tone_result, lock_loss_or_None) for one sweep tone event.

        Shared by the verdict path and plot_series(), so the report plots
        use exactly the windowing and fits the verdict was computed from.
        """
        hz = float(event['hz'])
        amp_ns = float(event['amp_ns'])
        recovery = float(event['recovery_s'])
        dwell = float(event['dwell_s'])
        start = float(event['epoch'])
        end = start + recovery + dwell
        announce = self._announce[
            (self._announce.timestamp >= start)
            & (self._announce.timestamp < end)]
        if announce.empty or (announce.clock_class != STATE_LOCKED).any():
            lock_loss = {
                'Frequency (Hz)': hz,
                'start': Analyzer._timestamp_from_dec(start),
                'duration/s': round(float(announce.timestamp.max() - announce.timestamp.min()), 3)
                if not announce.empty else 0.0,
                'classes': sorted(int(c) for c in announce.clock_class.unique()),
            }
            return {'Frequency (Hz)': hz, 'error': 'T-BC lock lost during tone'}, lock_loss
        window = corrected[
            (corrected.timestamp >= start + recovery)
            & (corrected.timestamp < start + recovery + dwell)
        ]
        if len(window) < 4 or len(window) <= 2 * hz * dwell:
            return {'Frequency (Hz)': hz, 'error': 'insufficient samples'}, None
        elapsed = window.timestamp - (start + recovery)
        phase = 2.0 * np.pi * hz * elapsed.to_numpy()
        design = np.column_stack((np.ones(len(window)), np.sin(phase), np.cos(phase)))
        coeff, _residuals, rank, _sv = np.linalg.lstsq(
            design, window.terror.to_numpy(dtype=float), rcond=None)
        if rank != 3:
            return {'Frequency (Hz)': hz, 'error': 'degenerate fit'}, None
        amplitude = float(np.hypot(coeff[1], coeff[2]))
        return {
            'Frequency (Hz)': hz,
            'Injected amplitude (ns)': amp_ns,
            'Recovery (s)': recovery,
            'Dwell (s)': dwell,
            'Start (s)': round(start, 3),
            'Samples': len(window),
            'DC (ns)': round(float(coeff[0]), 3),
            'Fitted amplitude (ns)': round(amplitude, 3),
            'Gain (dB)': round(20.0 * np.log10(amplitude / amp_ns), 3),
            'Fit phase (rad)': round(float(np.arctan2(coeff[2], coeff[1])), 4),
        }, None

    def _corrected(self):
        """Return the monitor series with ptp4l's per-sample path delay
        subtraction undone against the mean delay (the analyzer's
        fixed-delay estimate assumes a stable link), or None"""
        if self._monitor is None or self._monitor.empty:
            return None
        valid = self._monitor[self._monitor.path_delay > 0]
        if valid.empty:
            return None
        return self._monitor.assign(
            terror=self._monitor.terror + self._monitor.path_delay - valid.path_delay.mean())

    def plot_series(self):
        """Return chart-ready data for the report plots, or None.

        The fixed-delay corrected time series (times in sweep-relative
        seconds) plus the per-tone results enriched for plotting: window
        bounds, the fitted DC/sine/cos components, and, for the
        phase-averaged chart, everything needed to bin samples by tone
        phase. Uses the same _fit_one_tone the verdict is computed from,
        so the report's charts always match the verdict's data. Callers
        must read `result` first (tone fits are computed on demand).
        """
        if self._monitor is None or self._sweep is None or not self._sweep:
            return None
        starts = [e for e in self._sweep if e.get('event') == 'sweep_start']
        if not starts:
            return None
        sweep_start = float(starts[0]['epoch'])
        corrected = self._corrected()
        if corrected is None:
            return None
        tones = []
        for event in self._sweep:
            if event.get('event') != 'tone':
                continue
            tone, _lock_loss = self._fit_one_tone(corrected, event)
            tones.append(tone)
        return {
            'times': (corrected.timestamp - sweep_start).to_numpy(),
            'offsets': corrected.terror.to_numpy(dtype=float),
            'tones': tones,
        }

    def _crossing(self, g0, tones):
        """Return (f_low, f_high, f_3db) where the measured gains first cross
        the fitted G0 - 3 dB reference, or None if they never do"""
        reference = g0 - 3.0
        ordered = sorted(tones, key=lambda tone: tone['Frequency (Hz)'])
        for lower, upper in zip(ordered, ordered[1:]):
            ga, gb = lower['Gain (dB)'], upper['Gain (dB)']
            if ga >= reference > gb:
                la, lb = np.log10(lower['Frequency (Hz)']), np.log10(upper['Frequency (Hz)'])
                frac = (reference - ga) / (gb - ga)
                return lower['Frequency (Hz)'], upper['Frequency (Hz)'], float(10 ** (la + frac * (lb - la)))
        return None

    def _uncertainty(self, freqs, gains_db):
        """Return U: twice the standard deviation of the fitted bandwidth
        over seeded bootstrap resamples of the per-tone gains"""
        result = self._bootstrap(freqs, gains_db)
        return result[0] if result is not None else None

    def _bootstrap(self, freqs, gains_db):
        """Return (bandwidth U, DC-gain U): twice the standard deviations
        of the fitted bandwidth and DC gain over seeded bootstrap
        resamples of the per-tone gains, or None if too few resamples
        produced fits"""
        rng = np.random.default_rng(self._bootstrap_seed)
        bandwidths = []
        dc_gains = []
        for _ in range(self._bootstrap_samples):
            idx = rng.integers(0, len(freqs), len(freqs))
            freqs_sample, gains_sample = freqs[idx], gains_db[idx]
            if len(np.unique(freqs_sample)) < 3:
                continue
            g0, fc = _fit_transfer(freqs_sample, gains_sample)
            bandwidths.append(fc)
            dc_gains.append(g0)
        if len(bandwidths) < 2:
            return None
        return (round(2.0 * float(np.std(bandwidths)), 6),
                round(2.0 * float(np.std(dc_gains)), 6))

    def _prepared(self):
        """Shared verdict preconditions and fits for the noise transfer tests.

        Returns ("error", reason), or (g0, fc, tones, fitted, freqs, gains_db)
        where g0/fc are the fitted first-order transfer model's DC gain and
        corner frequency, tones is the per-tone result list and fitted the
        subset with valid gain fits. Also stages the shared analysis fields.
        """
        if self._announce is None or self._monitor is None or self._sweep is None:
            return ("error", "no data")
        if self._announce.empty or self._monitor.empty or not self._sweep:
            return ("error", "no data")

        bounds = self._sweep_bounds()
        if bounds[0] == "error":
            return (bounds[0], bounds[1])
        start_epoch, _end_epoch, _complete = bounds

        before = self._announce[self._announce.timestamp < start_epoch]
        if before.empty:
            return ("error", "no clockClass data before the sweep")
        if before.iloc[-1].clock_class != STATE_LOCKED:
            return ("error", "T-BC not locked before the sweep")
        # Lock during the sweep is enforced per tone (see _tone_fits): a
        # sweep-wide gate would discard the clean low-tone measurements
        # along with the alarm-flapped high ones.

        # Undo ptp4l's per-sample delay subtraction against the mean delay
        # (the analyzer's fixed-delay estimate assumes a stable link).
        corrected = self._corrected()
        if corrected is None:
            return ("error", "no path delay measurements")

        tones = self._tone_fits(corrected)
        fitted = [tone for tone in tones if 'Gain (dB)' in tone]
        if len(fitted) < self._min_tones:
            return ("error", f"insufficient valid tones ({len(fitted)} < {self._min_tones})")

        freqs = np.array([tone['Frequency (Hz)'] for tone in fitted])
        gains_db = np.array([tone['Gain (dB)'] for tone in fitted])
        g0, fc = _fit_transfer(freqs, gains_db)

        self._shared_analysis = {
            'Frequency grid (Hz)': [tone['Frequency (Hz)'] for tone in tones],
            'Recovery (s)': tones[0].get('Recovery (s)') if tones else None,
            'Dwell per tone (s)': [tone.get('Dwell (s)') for tone in tones],
            'Injected amplitude (ns)': tones[0].get('Injected amplitude (ns)') if tones else None,
            'Tone fits': tones,
            'Lock loss tones': getattr(self, '_lock_losses', []),
            'Fitted DC gain (dB)': round(g0, 3),
            'Fitted bandwidth (Hz)': round(fc, 6),
        }

        return g0, fc, tones, fitted, freqs, gains_db

    def _test(self):
        if self._result is not None:
            return
        (self._result, self._reason) = self._verdict()

    def _verdict(self):
        prepared = self._prepared()
        if prepared[0] == "error":
            return prepared
        g0, fc, tones, fitted, freqs, gains_db = prepared

        crossing = self._crossing(g0, fitted)
        if crossing is None:
            return ("error", "noise transfer bandwidth outside the measured frequency grid")
        f_low, f_high, f_interp = crossing

        window = self._max_bw - self._min_bw
        resolution = f_high - f_low
        uncertainty = self._uncertainty(freqs, gains_db)

        self._analysis_extra = dict(self._shared_analysis)
        self._analysis_extra.update({
            'Target window (Hz)': [self._min_bw, self._max_bw],
            'Interpolated bandwidth (Hz)': round(f_interp, 6),
            'Resolution (Hz)': round(resolution, 6),
            'Uncertainty (Hz)': uncertainty,
        })

        if resolution >= window:
            return ("error", "frequency grid too coarse to resolve the bandwidth window")
        if fc < self._min_bw or fc > self._max_bw:
            return (False, "noise transfer bandwidth outside target window")
        return (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        data = self._monitor
        if data is None or data.empty:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        analysis = {
            'Sweep start': None,
            'Sweep duration (s)': None,
        }
        bounds = self._sweep_bounds()
        if bounds[0] != "error":
            analysis['Sweep start'] = Analyzer._timestamp_from_dec(bounds[0])
            analysis['Sweep duration (s)'] = round(bounds[1] - bounds[0], 3)
        analysis.update(getattr(self, '_analysis_extra', {}))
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


class NoiseTransferPassbandGainAnalyzer(NoiseTransferBandwidthAnalyzer):
    """Verify the T-BC's noise transfer passband gain stays under a target.

    PERF-TBC003-R2. The passband gain is the gain the T-BC applies to
    input time errors it fully tracks - the DC gain G0 of the same
    fitted first-order transfer characteristic the bandwidth test
    (PERF-TBC003-R1) locates the -3 dB point of. A compliant T-BC
    reproduces tracked errors without amplifying them: G.8273.2 Table
    VI.4 caps the low-tone gain at 0.1 dB (~1.1%).

    Consumes the same sweep, monitor, Announce and offset inputs as the
    bandwidth test (see cmd/e2e.sh run_noise_transfer_sweep and
    T-BC-KPI/noise-transfer-bandwidth), so one bc-noise collection run
    feeds both tests. The verdict shares every precondition with R1 -
    complete sweep, T-BC locked before it, per-tone lock gating, minimum
    fitted tones - plus one of its own: the grid must provide passband
    coverage (tones below half the fitted corner frequency), since G0 is
    otherwise unconstrained by the data.

    The verdict is inconclusive ("error") when the passband gain cannot
    be resolved against the target: no passband coverage, or the fitted
    gain's bootstrap uncertainty straddles the target (the gain could lie
    on either side). Otherwise it passes when the fitted gain is below
    the target and fails when it is at or above it - i.e. the T-BC
    amplifies tracked input errors by more than the allowed margin.
    """

    id_ = 'noise-transfer/passband-gain'

    def __init__(self, config):
        self._max_gain = float(config.parameter('max-passband-gain/db'))
        try:
            self._allowance = float(config.parameter('noise-allowance/ns'))
        except KeyError:
            self._allowance = 0.0
        self._min_passband_tones = int(config.parameter('min-passband-tones'))
        self._min_tones = int(config.parameter('min-tones'))
        self._bootstrap_samples = int(config.parameter('bootstrap-samples'))
        self._bootstrap_seed = int(config.parameter('bootstrap-seed'))
        self._announce = None
        self._monitor = None
        self._sweep = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def _verdict(self):
        prepared = self._prepared()
        if prepared[0] == "error":
            return prepared
        g0, fc, _tones, fitted, freqs, gains_db = prepared

        # G0 is only constrained by the data when tones sit well inside
        # the passband: below half the fitted corner the first-order
        # rolloff is under 1 dB, so those tones measure the DC gain.
        passband = [tone for tone in fitted if tone['Frequency (Hz)'] < fc / 2.0]
        if len(passband) < self._min_passband_tones:
            return ("error", "frequency grid provides no passband coverage "
                             f"({len(passband)} tones below the fitted corner)")

        # G.8273.2 Table VI.4 applies an allowance N (ns, peak-to-peak) to
        # the output amplitude limits: the DUT's own noise generation
        # rides on top of the transferred noise, and N accounts for it
        # plus measurement uncertainty. The allowed maximum is the clean
        # maximum + N; against this run's injected passband amplitude
        # that widens the gain target accordingly. N is not fixed by the
        # ITU spec - it depends on the noise accounting method - and the
        # configured value mirrors the reference implementation's
        # Calnex-derived default.
        if self._allowance:
            input_pp = 2.0 * float(np.mean([tone['Injected amplitude (ns)'] for tone in passband]))
            max_gain = float(20.0 * np.log10(
                (input_pp * 10.0 ** (self._max_gain / 20.0) + self._allowance)
                / input_pp))
        else:
            max_gain = self._max_gain

        bootstrap = self._bootstrap(freqs, gains_db)
        uncertainty = bootstrap[1] if bootstrap is not None else None

        self._analysis_extra = dict(self._shared_analysis)
        self._analysis_extra.update({
            'Clean max passband gain (dB)': self._max_gain,
            'Noise allowance (ns)': self._allowance,
            'Adjusted max passband gain (dB)': round(max_gain, 3),
            'Fitted passband gain (dB)': round(g0, 3),
            'Uncertainty (dB)': uncertainty,
            'Passband tones': [
                {'Frequency (Hz)': tone['Frequency (Hz)'], 'Gain (dB)': tone['Gain (dB)']}
                for tone in sorted(passband, key=lambda tone: tone['Frequency (Hz)'])
            ],
        })

        if uncertainty is not None and g0 - uncertainty < max_gain <= g0 + uncertainty:
            return ("error", "passband gain not resolvable against the target")
        if g0 >= max_gain:
            return (False, "passband gain exceeds target")
        return (True, None)
