### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze ptp4l log messages"""
from itertools import combinations

import allantools
import numpy as np
from pandas import DataFrame, merge_asof

from .analyzer import Analyzer
from .analyzer import TimeErrorAnalyzerBase
from .analyzer import TimeDeviationAnalyzerBase
from .analyzer import MaxTimeIntervalErrorAnalyzerBase
from .analyzer import TimeIntervalErrorAnalyzerBase
from .analyzer import calculate_filter


def _port_dataframe(rows):
    """Return a `DataFrame` of ptp4l time-error `rows`, sorted by timestamp"""
    columns = ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay')
    rows = list(rows)
    frame = DataFrame.from_records(rows, columns=columns) if rows else DataFrame(columns=columns)
    if not frame.empty:
        frame['timestamp'] = frame['timestamp'].apply(float)
        frame['terror'] = frame['terror'].apply(float)
        frame.sort_values('timestamp', inplace=True, ignore_index=True)
    return frame


def _normalize_compliance_class(declared_class):
    """Return 'C', 'D', or None from a free-form declared compliance class.

    Accepts 'C'/'D' or 'Class C'/'Class D' (case-insensitive); anything else,
    including None or an empty string, is treated as not declared.
    """
    if not declared_class:
        return None
    normalized = str(declared_class).strip().upper()
    if normalized in ('C', 'CLASS C'):
        return 'C'
    if normalized in ('D', 'CLASS D'):
        return 'D'
    return None


def _dtel_taus():
    """Return the tau (observation window, seconds) list evaluated for the
    low-pass filtered dynamic time error (dTEL) MTIE/TDEV masks: from 1
    second up to 1000 seconds.

    This is deliberately a narrower range than TimeIntervalErrorAnalyzerBase's
    own taus_list (which extends to ~95000s, for locked-mode wander
    analyzers): G.8273.2 Table 7-4 gives a 1000s constant-temperature mask,
    while Table 7-6's separate 10000s mask is for variable-temperature
    testing and is out of scope here. Evaluating taus beyond 1000s would
    test neither mask.
    """
    return np.array([
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 30, 40, 50, 60, 70, 80, 90,
        100, 200, 300, 400, 500, 600, 700, 800, 900, 1000,
    ])


class TimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze time error for ptp4l boundary clock"""
    id_ = 'ptp4l/time-error'
    parser = id_
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class OffsetToGrandmasterAnalyzer(TimeErrorAnalyzerBase):
    """Analyze ptp4l slave-port offset against a flat KPI target.

    Unlike TimeErrorAnalyzer, the threshold here is not derived from an ITU
    accuracy-budget percentage - it is a standalone KPI target in ns.
    """
    id_ = 'ptp4l/offset-to-grandmaster'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s2', 's3'})

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-time-error/ns')

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class DownstreamTimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze a downstream port's time error against a flat cTE KPI target.

    Unlike TimeErrorAnalyzer, the data here comes from an external ptp4l
    instance run in free-running monitor mode against the port under test
    (it never disciplines its own clock, so the raw offset it measures is
    the port's actual time error, not a self-reported value from the SUT
    itself). Consequently this never leaves servo state s0 - that is the
    expected steady state here, not a loss of lock - and the threshold is a
    standalone KPI target in ns, not an ITU accuracy-budget percentage.

    As the measurement is made externally, with its own measurement
    uncertainty (U), the analysis reports both the peak absolute time error
    and its time of occurrence, and the configured U, alongside this
    analyzer's existing pass/fail verdict. U is reported for context only;
    it is not combined into the pass/fail threshold.
    """
    id_ = 'ptp4l/downstream-time-error'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s0'})

    def __init__(self, config):
        super().__init__(config)
        self._uncertainty = config.parameter('measurement-uncertainty/ns')

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-time-error/ns')

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))

    def explain(self, data):
        analysis = super().explain(data)
        if not analysis:
            return analysis
        peak_idx = data.terror.abs().idxmax()
        peak_row = data.loc[peak_idx]
        analysis['peak_time_error/ns'] = round(float(peak_row.terror), 3)
        analysis['peak_timestamp'] = self._timestamp_from_dec(peak_row.timestamp)
        analysis['uncertainty/ns'] = float(self._uncertainty)
        return analysis


class FilteredDownstreamTimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze a downstream port's low-pass filtered time error (max|TEL|).

    Like DownstreamTimeErrorAnalyzer, the data here comes from an external
    ptp4l instance run in free-running monitor mode against the port under
    test, so it never leaves servo state s0. Here the raw time error is
    first passed through a first-order low-pass filter (0.1Hz bandwidth,
    matching calculate_filter()'s existing Butterworth implementation used
    elsewhere for MTIE/TDEV), and the peak absolute value of that filtered
    sequence is what's judged.

    The G.8273.2 Table 7-2 max|TEL| <= 5ns limit this is checked against
    applies only to Class D - it is not a Class C limit. The verdict
    therefore depends on the compliance class the T-BC is declared to meet,
    supplied by the caller (from the applied PtpConfig, or a campaign-setup
    fallback) as `declared_class`:
      - Class D: the peak is checked against the configured limit - a
        genuine pass/fail verdict.
      - Class C: the peak is reported as a baseline only; no verdict is
        possible, since the Class D limit doesn't apply to Class C.
      - Not declared: the peak is reported as a baseline, and the result is
        "error" (inconclusive) - defaulting to either class would risk
        passing or failing conforming hardware against the wrong limit.

    `prepare()` (inherited from TimeErrorAnalyzerBase) already trims the
    initial transient period by elapsed time, so calculate_filter() is
    called with a transient of 0 here, to avoid its own sample-count-based
    transient trim being applied a second time.
    """
    id_ = 'ptp4l/downstream-filtered-time-error'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s0'})

    def __init__(self, config, declared_class):
        super().__init__(config)
        self._declared_class = _normalize_compliance_class(declared_class)
        self._lpf_signal = None

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-time-error/ns')

    def _filtered(self, data):
        if self._lpf_signal is None:
            rate = TimeIntervalErrorAnalyzerBase.calculate_rate(data)
            self._lpf_signal = calculate_filter(data, 0, rate)
        return self._lpf_signal

    def _verdict(self, data):
        if len(data) == 0:
            return ("error", "no data")
        if frozenset(data.state.unique()).difference(self.locked): # pylint: disable=no-member
            return (False, "loss of lock")
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
            return (False, "short test duration")
        if self._sample_count(data) < self._duration_min:
            return (False, "short test samples")
        peak = np.max(np.abs(self._filtered(data)))
        if self._declared_class == 'D':
            if self._unacceptable <= peak:
                return (False, "unacceptable filtered time error")
            return (True, None)
        if self._declared_class == 'C':
            return (True, "baseline only: Table 7-2 max|TEL| limit applies to Class D, not Class C")
        return ("error", "compliance class not declared")

    def test(self, data):
        return self._check_missing_samples(data, *self._verdict(data))

    def explain(self, data):
        if len(data) == 0:
            return {}
        lpf_signal = self._filtered(data)
        peak_idx = int(np.argmax(np.abs(lpf_signal)))
        if self._declared_class == 'D':
            verdict_rule = f'Class D: max|TEL| <= {self._unacceptable}ns (G.8273.2 Table 7-2)'
        elif self._declared_class == 'C':
            verdict_rule = 'Class C: Table 7-2 max|TEL| limit applies to Class D only; baseline only'
        else:
            verdict_rule = 'compliance class not declared; baseline only, inconclusive'
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': data.iloc[-1].timestamp - data.iloc[0].timestamp,
            'filter': {
                'type': 'first-order butterworth low-pass, zero-phase (filtfilt)',
                'bandwidth/Hz': 0.1,
            },
            'declared_class': self._declared_class or 'undeclared',
            'verdict_rule': verdict_rule,
            'peak_time_error/ns': round(float(lpf_signal[peak_idx]), 3),
            'peak_timestamp': self._timestamp_from_dec(data.iloc[peak_idx].timestamp),
        }


class ConstantTimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze a downstream port's constant time error (cTE) against a flat
    KPI target.

    Like DownstreamTimeErrorAnalyzer, the data here comes from an external
    ptp4l instance run in free-running monitor mode against the port under
    test, so it never leaves servo state s0. Unlike DownstreamTimeErrorAnalyzer
    (a peak-limit check on every sample), cTE is estimated per ITU-T G.8260
    as the arithmetic mean of the time error over the test window, and
    checked against a flat +/-10ns KPI target (G.8273.2 Class C).

    The signed mean is reported, not just its magnitude: a consistent
    one-sided cTE is diagnostically significant - it points at uncompensated
    asymmetry, in the test setup as much as in the device under test - which
    an absolute value alone would hide.
    """
    id_ = 'ptp4l/downstream-constant-time-error'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s0'})

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-cte/ns')

    @staticmethod
    def _cte(data):
        return float(data.terror.mean())

    def _verdict(self, data):
        if len(data) == 0:
            return ("error", "no data")
        if frozenset(data.state.unique()).difference(self.locked): # pylint: disable=no-member
            return (False, "loss of lock")
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
            return (False, "short test duration")
        if self._sample_count(data) < self._duration_min:
            return (False, "short test samples")
        if self._unacceptable <= abs(self._cte(data)):
            return (False, "unacceptable constant time error")
        return (True, None)

    def test(self, data):
        return self._check_missing_samples(data, *self._verdict(data))

    def explain(self, data):
        if len(data) == 0:
            return {}
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': data.iloc[-1].timestamp - data.iloc[0].timestamp,
            'cte/ns': round(self._cte(data), 3),
            'samples': len(data),
        }


class DynamicTimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze a downstream port's low-pass filtered dynamic time error
    (dTEL) against the G.8273.2 Table 7-4 constant-temperature MTIE and TDEV
    masks.

    Like DownstreamTimeErrorAnalyzer, the data here comes from an external
    ptp4l instance run in free-running monitor mode against the port under
    test, so it never leaves servo state s0. The raw time error is first
    passed through the same first-order, 0.1Hz low-pass filter used by
    FilteredDownstreamTimeErrorAnalyzer (max|TEL|), giving the dTEL sequence,
    over which both MTIE and TDEV are computed for tau from 1s up to 1000s
    (see _dtel_taus()) - not the wider, variable-temperature 10000s mask,
    which is out of scope and must not be conflated with this one.

    MTIE needs only one full observation window per tau to be meaningful, so
    every tau up to 1000s that the capture supports is evaluated. TDEV's
    confidence interval instead needs roughly 12 independent observation
    windows per tau, so only taus with `12 * tau <= capture duration` are
    evaluated - a shorter capture simply evaluates TDEV over a shorter range
    of tau, which is reported explicitly as the longest tau evaluated,
    rather than silently claiming coverage of the mask beyond it.

    This requires the capture to have been taken under constant temperature
    (within +/-1K); that precondition is a property of the physical test
    campaign and is not, and cannot be, verified from the captured data
    itself - this harness has no ambient temperature capture.

    `prepare()` (inherited from TimeErrorAnalyzerBase) already trims the
    initial transient period by elapsed time, so calculate_filter() is
    called with a transient of 0 here, to avoid its own sample-count-based
    transient trim being applied a second time.
    """
    id_ = 'ptp4l/downstream-dynamic-time-error'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s0'})

    def __init__(self, config):
        super().__init__(config)
        self._tdev_unacceptable = config.parameter('max-tdev/ns')
        self._rate = None
        self._lpf_signal = None
        self._mtie_result = None
        self._tdev_result = None

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-mtie/ns')

    def _filtered(self, data):
        if self._lpf_signal is None:
            self._rate = TimeIntervalErrorAnalyzerBase.calculate_rate(data)
            self._lpf_signal = calculate_filter(data, 0, self._rate)
        return self._lpf_signal

    def _mtie(self, data):
        if self._mtie_result is None:
            lpf_signal = self._filtered(data)
            try:
                (taus, samples, _errors, _ns) = allantools.mtie(
                    lpf_signal, rate=self._rate, data_type="phase", taus=_dtel_taus(),
                )
            except UserWarning:
                # allantools raises this when no tau in the requested list has
                # enough data to produce a result (e.g. too short a capture)
                (taus, samples) = (np.array([]), np.array([]))
            self._mtie_result = (taus, samples)
        return self._mtie_result

    def _tdev(self, data):
        if self._tdev_result is None:
            lpf_signal = self._filtered(data)
            duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
            dtel_taus = _dtel_taus()
            valid_taus = dtel_taus[dtel_taus <= duration / 12]
            if len(valid_taus) == 0:
                self._tdev_result = (np.array([]), np.array([]))
            else:
                try:
                    (taus, samples, _errors, _ns) = allantools.tdev(
                        lpf_signal, rate=self._rate, data_type="phase", taus=valid_taus,
                    )
                except UserWarning:
                    (taus, samples) = (np.array([]), np.array([]))
                self._tdev_result = (taus, samples)
        return self._tdev_result

    def _verdict(self, data):
        if len(data) == 0:
            return ("error", "no data")
        if frozenset(data.state.unique()).difference(self.locked): # pylint: disable=no-member
            return (False, "loss of lock")
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
            return (False, "short test duration")
        if self._sample_count(data) < self._duration_min:
            return (False, "short test samples")
        (_mtie_taus, mtie_samples) = self._mtie(data)
        if len(mtie_samples) and self._unacceptable <= np.max(mtie_samples):
            return (False, "unacceptable mtie")
        (tdev_taus, tdev_samples) = self._tdev(data)
        if len(tdev_taus) == 0:
            return ("error", "insufficient duration to evaluate tdev at any tau")
        if self._tdev_unacceptable <= np.max(tdev_samples):
            return (False, "unacceptable tdev")
        return (True, None)

    def test(self, data):
        return self._check_missing_samples(data, *self._verdict(data))

    def explain(self, data):
        if len(data) == 0:
            return {}
        (mtie_taus, mtie_samples) = self._mtie(data)
        (tdev_taus, tdev_samples) = self._tdev(data)
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': data.iloc[-1].timestamp - data.iloc[0].timestamp,
            'filter': {
                'type': 'first-order butterworth low-pass, zero-phase (filtfilt)',
                'bandwidth/Hz': 0.1,
            },
            'mtie': self._statistics(mtie_samples, 'ns') if len(mtie_samples) else {},
            'mtie_longest_tau_evaluated/s': float(mtie_taus[-1]) if len(mtie_taus) else None,
            'tdev': self._statistics(tdev_samples, 'ns') if len(tdev_samples) else {},
            'tdev_longest_tau_evaluated/s': float(tdev_taus[-1]) if len(tdev_taus) else None,
        }


class HighPassDynamicTimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze a downstream port's high-pass filtered dynamic time error
    (dTEH) peak-to-peak amplitude against a flat KPI target.

    Like DownstreamTimeErrorAnalyzer, the data here comes from an external
    ptp4l instance run in free-running monitor mode against the port under
    test, so it never leaves servo state s0. dTEH is obtained with the
    high-pass filter complementary to the 0.1Hz low-pass used elsewhere
    (FilteredDownstreamTimeErrorAnalyzer, DynamicTimeErrorAnalyzer): raw
    time error minus its own low-pass filtered version, which cancels both
    the constant time error (cTE, a DC component that passes a low-pass
    filter unchanged) and the slow-moving dTEL content, leaving the fast
    dTEH residual.

    The requirement is on peak-to-peak amplitude (max - min of the dTEH
    sequence), not peak absolute value: asserting max|dTEH| instead is
    roughly twice as strict for a symmetric signal and would fail
    conforming hardware.

    `prepare()` (inherited from TimeErrorAnalyzerBase) already trims the
    initial transient period by elapsed time, so calculate_filter() is
    called with a transient of 0 here, to avoid its own sample-count-based
    transient trim being applied a second time.
    """
    id_ = 'ptp4l/downstream-high-pass-dynamic-time-error'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s0'})

    def __init__(self, config):
        super().__init__(config)
        self._dteh_signal = None

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-dteh-peak-to-peak/ns')

    def _dteh(self, data):
        if self._dteh_signal is None:
            rate = TimeIntervalErrorAnalyzerBase.calculate_rate(data)
            lpf_signal = calculate_filter(data, 0, rate)
            self._dteh_signal = data.terror.astype(float) - lpf_signal
        return self._dteh_signal

    def _verdict(self, data):
        if len(data) == 0:
            return ("error", "no data")
        if frozenset(data.state.unique()).difference(self.locked): # pylint: disable=no-member
            return (False, "loss of lock")
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
            return (False, "short test duration")
        if self._sample_count(data) < self._duration_min:
            return (False, "short test samples")
        dteh = self._dteh(data)
        peak_to_peak = np.max(dteh) - np.min(dteh)
        if self._unacceptable <= peak_to_peak:
            return (False, "unacceptable dTEH peak-to-peak")
        return (True, None)

    def test(self, data):
        return self._check_missing_samples(data, *self._verdict(data))

    def explain(self, data):
        if len(data) == 0:
            return {}
        dteh = self._dteh(data)
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': data.iloc[-1].timestamp - data.iloc[0].timestamp,
            'filter': {
                'type': 'high-pass, complementary to first-order butterworth low-pass (x - LPF(x))',
                'bandwidth/Hz': 0.1,
            },
            'dteh': self._statistics(dteh, 'ns'),
            'dteh_peak_to_peak/ns': round(float(np.max(dteh) - np.min(dteh)), 3),
        }


class RelativeConstantTimeErrorAnalyzer():
    """Analyze constant time error (cTE) relative to other downstream PTP
    ports (cTER) against a flat KPI target.

    Each port's data comes from its own external, free-running ptp4l
    monitor instance, run simultaneously with the others against a
    multi-port T-BC in Locked state, all on the same jumphost (so they
    share one time base) - sequential per-port measurement does not measure
    a relative quantity and is not acceptable here. cTE is estimated per
    port exactly as ConstantTimeErrorAnalyzer does (the arithmetic mean of
    time error over the test window), then the worst-case difference across
    every port pair is checked against the KPI target.

    This analyzer covers PTP output ports only. The equivalent requirement
    across 1PPS output ports needs a multi-channel time-interval analyser
    with its own time base, which this harness has no hardware to drive, so
    1PPS ports are out of scope here.

    This analyzer does not track per-port asymmetry compensation (e.g. cable
    length or port latency calibration) - no such data source exists in
    this harness. Since uncalibrated differences between measurement
    channels appear directly as cTER, and can be comparable to the whole
    budget, the per-port cTE values are reported so this can be
    investigated against the test setup, same as ConstantTimeErrorAnalyzer
    reports the signed cTE for the same reason.
    """
    id_ = 'ptp4l/relative-constant-time-error'
    locked = frozenset({'s0'})

    def __init__(self, config):
        self._transient = config.parameter('transient-period/s')
        self._duration_min = config.parameter('min-test-duration/s')
        self._unacceptable = config.parameter('max-cter/ns')
        self._per_port = None
        self._ctes = None
        self._invalid = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, port_rows):
        """Collect per-port rows.

        `port_rows` is a dict mapping port name to a sequence of ptp4l
        time-error rows (as parsed by TimeErrorParser) from that port's own
        jumphost capture.
        """
        self._per_port = {}
        for (port, rows) in port_rows.items():
            data = _port_dataframe(rows)
            if not data.empty:
                tstart = data.iloc[0].timestamp + self._transient
                data = data[data.timestamp >= tstart].reset_index(drop=True)
            self._per_port[port] = data

    def _prepare(self):
        if self._ctes is not None or self._invalid is not None:
            return
        if not self._per_port or len(self._per_port) < 2:
            self._invalid = ("error", "fewer than two ports to compare")
            return
        ctes = {}
        for (port, data) in self._per_port.items():
            if data.empty:
                self._invalid = ("error", f"no data for port {port}")
                return
            if frozenset(data.state.unique()).difference(self.locked):
                self._invalid = (False, f"loss of lock on port {port}")
                return
            if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
                self._invalid = (False, f"short test duration on port {port}")
                return
            if len(data) - 1 < self._duration_min:
                self._invalid = (False, f"short test samples on port {port}")
                return
            (valid, _) = Analyzer._check_missing_samples(data, True, None)
            if not valid:
                self._invalid = (False, f"missing test samples on port {port}")
                return
            ctes[port] = float(data.terror.mean())
        self._ctes = ctes

    def _worst_pair(self):
        worst = None
        for ((port_a, cte_a), (port_b, cte_b)) in combinations(self._ctes.items(), 2):
            cter = cte_a - cte_b
            if worst is None or abs(cter) > abs(worst[1]):
                worst = ((port_a, port_b), cter)
        return worst

    def _test(self):
        if self._result is not None:
            return
        self._prepare()
        if self._invalid is not None:
            (self._result, self._reason) = self._invalid
            return
        (_pair, worst_cter) = self._worst_pair()
        if self._unacceptable <= abs(worst_cter):
            (self._result, self._reason) = (False, "unacceptable relative constant time error")
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        self._prepare()
        if self._invalid is not None:
            self._analysis = {}
            return
        starts = [data.iloc[0].timestamp for data in self._per_port.values()]
        ends = [data.iloc[-1].timestamp for data in self._per_port.values()]
        self._timestamp = Analyzer._timestamp_from_dec(min(starts))
        self._duration = float(max(ends) - min(starts))
        (pair, worst_cter) = self._worst_pair()
        self._analysis = {
            'per_port_cte/ns': {port: round(cte, 3) for (port, cte) in self._ctes.items()},
            'worst_pair': list(pair),
            'worst_pair_cter/ns': round(worst_cter, 3),
        }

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


class RelativeDynamicTimeErrorAnalyzer():
    """Analyze MTIE of the low-pass filtered difference sequence between
    downstream PTP ports (dTERL) against a flat KPI target.

    Like RelativeConstantTimeErrorAnalyzer, each port's data comes from its
    own external, free-running ptp4l instance, run simultaneously with the
    others on the same jumphost (so they share one time base) - this reuses
    that same multi-port capture. For every port pair, the two streams are
    paired by nearest timestamp to form a difference sequence (port A's
    time error minus port B's, at each paired sample), which is passed
    through the same first-order, 0.1Hz low-pass filter used elsewhere
    (FilteredDownstreamTimeErrorAnalyzer, DynamicTimeErrorAnalyzer) before
    computing MTIE for tau from 1s up to 1000s (see _dtel_taus()) - not the
    wider, out-of-scope variable-temperature range, for the same reason
    DynamicTimeErrorAnalyzer excludes it.

    A constant per-port offset (cTE) cancels in the difference sequence
    before any filtering happens, so this is independent of
    RelativeConstantTimeErrorAnalyzer's result: a cTER failure there does
    not by itself imply a failure here, and the two are reported
    separately.

    Like RelativeConstantTimeErrorAnalyzer, this covers PTP output ports
    only, and requires the capture to have been taken under constant
    temperature (within +/-1K) - a precondition of the physical test
    campaign that this harness cannot verify from the captured data itself.
    """
    id_ = 'ptp4l/relative-dynamic-time-error'
    locked = frozenset({'s0'})

    def __init__(self, config):
        self._transient = config.parameter('transient-period/s')
        self._duration_min = config.parameter('min-test-duration/s')
        self._unacceptable = config.parameter('max-mtie/ns')
        self._per_port = None
        self._invalid = None
        self._pair_mtie = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, port_rows):
        """Collect per-port rows.

        `port_rows` is a dict mapping port name to a sequence of ptp4l
        time-error rows (as parsed by TimeErrorParser) from that port's own
        jumphost capture.
        """
        self._per_port = {}
        for (port, rows) in port_rows.items():
            data = _port_dataframe(rows)
            if not data.empty:
                tstart = data.iloc[0].timestamp + self._transient
                data = data[data.timestamp >= tstart].reset_index(drop=True)
            self._per_port[port] = data

    def _validate_ports(self):
        if self._invalid is not None or self._pair_mtie is not None:
            return
        if not self._per_port or len(self._per_port) < 2:
            self._invalid = ("error", "fewer than two ports to compare")
            return
        for (port, data) in self._per_port.items():
            if data.empty:
                self._invalid = ("error", f"no data for port {port}")
                return
            if frozenset(data.state.unique()).difference(self.locked):
                self._invalid = (False, f"loss of lock on port {port}")
                return
            if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
                self._invalid = (False, f"short test duration on port {port}")
                return
            if len(data) - 1 < self._duration_min:
                self._invalid = (False, f"short test samples on port {port}")
                return
            (valid, _) = Analyzer._check_missing_samples(data, True, None)
            if not valid:
                self._invalid = (False, f"missing test samples on port {port}")
                return
        self._pair_mtie = {}

    def _difference(self, port_a, port_b):
        data_a = self._per_port[port_a][['timestamp', 'terror']]
        data_b = self._per_port[port_b][['timestamp', 'terror']]
        merged = merge_asof(data_a, data_b, on='timestamp', direction='nearest', suffixes=('_a', '_b'))
        return merged.assign(terror=merged.terror_a - merged.terror_b)

    def _mtie_for_pair(self, port_a, port_b):
        key = frozenset((port_a, port_b))
        if key not in self._pair_mtie:
            diff = self._difference(port_a, port_b)
            rate = TimeIntervalErrorAnalyzerBase.calculate_rate(diff)
            lpf_signal = calculate_filter(diff, 0, rate)
            try:
                (taus, samples, _errors, _ns) = allantools.mtie(
                    lpf_signal, rate=rate, data_type="phase", taus=_dtel_taus(),
                )
            except UserWarning:
                (taus, samples) = (np.array([]), np.array([]))
            self._pair_mtie[key] = (taus, samples)
        return self._pair_mtie[key]

    def _worst_across_pairs(self):
        worst = None
        for (port_a, port_b) in combinations(self._per_port.keys(), 2):
            (taus, samples) = self._mtie_for_pair(port_a, port_b)
            if len(samples) == 0:
                continue
            idx = int(np.argmax(samples))
            candidate = ((port_a, port_b), float(taus[idx]), float(samples[idx]))
            if worst is None or candidate[2] > worst[2]:
                worst = candidate
        return worst

    def _pair_peaks(self):
        peaks = {}
        for (port_a, port_b) in combinations(self._per_port.keys(), 2):
            (_taus, samples) = self._mtie_for_pair(port_a, port_b)
            if len(samples):
                peaks[f'{port_a}-{port_b}'] = round(float(np.max(samples)), 3)
        return peaks

    def _test(self):
        if self._result is not None:
            return
        self._validate_ports()
        if self._invalid is not None:
            (self._result, self._reason) = self._invalid
            return
        worst = self._worst_across_pairs()
        if worst is None:
            (self._result, self._reason) = ("error", "no valid tau evaluated for any pair")
            return
        (_pair, _tau, mtie_value) = worst
        if self._unacceptable <= mtie_value:
            (self._result, self._reason) = (False, "unacceptable relative mtie")
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        self._validate_ports()
        if self._invalid is not None:
            self._analysis = {}
            return
        starts = [data.iloc[0].timestamp for data in self._per_port.values()]
        ends = [data.iloc[-1].timestamp for data in self._per_port.values()]
        self._timestamp = Analyzer._timestamp_from_dec(min(starts))
        self._duration = float(max(ends) - min(starts))
        analysis = {
            'filter': {
                'type': 'first-order butterworth low-pass, zero-phase (filtfilt)',
                'bandwidth/Hz': 0.1,
            },
            'pair_mtie_peak/ns': self._pair_peaks(),
        }
        worst = self._worst_across_pairs()
        if worst is not None:
            (pair, tau, mtie_value) = worst
            analysis['worst_pair'] = list(pair)
            analysis['worst_pair_tau/s'] = tau
            analysis['worst_pair_mtie/ns'] = round(mtie_value, 3)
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


class TimeDeviationAnalyzer(TimeDeviationAnalyzerBase):
    """Analyze time deviation for ptp4l boundary clock"""
    id_ = 'ptp4l/time-deviation'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class MaxTimeIntervalErrorAnalyzer(MaxTimeIntervalErrorAnalyzerBase):
    """Analyze max time interval error for ptp4l boundary clock"""
    id_ = 'ptp4l/mtie'
    parser = 'ptp4l/time-error'
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))
