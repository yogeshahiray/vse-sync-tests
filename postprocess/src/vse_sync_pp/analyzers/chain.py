### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze end-to-end chained time error from GNSS receiver through to PHC"""

from pandas import DataFrame, merge_asof

from .analyzer import Analyzer

# 'state' values are assumed to be u-blox gpsFix values (see parsers.gnss)
GNSS_LOCKED = frozenset({3, 4, 5})
# 'state' values are the DPLL netlink lock status enumeration (see parsers.dpll)
DPLL_LOCKED = frozenset({2, 3})
# 'state' values are ts2phc servo states (see parsers.ts2phc)
PHC_LOCKED = frozenset({'s2', 's3'})


def _trim_transient(rows, transient):
    """Return `rows` with those preceding the initial `transient` period removed"""
    if not rows:
        return rows
    tstart = rows[0].timestamp + transient
    idx = 0
    while idx < len(rows) and rows[idx].timestamp < tstart:
        idx += 1
    return rows[idx:]


def _dataframe(rows, columns):
    """Return a `DataFrame` of `columns` built from `rows`, sorted by timestamp"""
    frame = DataFrame.from_records(rows, columns=columns) if rows else DataFrame(columns=columns)
    if not frame.empty:
        frame['timestamp'] = frame['timestamp'].apply(float)
        frame.sort_values('timestamp', inplace=True)
    return frame


class ChainedTimeErrorAnalyzer():
    """Analyze the combined, end-to-end time error across cascaded sync stages.

    Each stage's time error is referenced to its own immediate upstream
    source (GNSS receiver vs constellation, DPLL vs 1PPS, PHC vs DPLL), so
    the algebraic sum of all three stages at a common point in time is the
    total time error of the T-GM's PHC output relative to the
    GNSS-disciplined UTC reference.

    Stages are independently sampled, at different rates; each PHC sample
    is paired with the nearest-in-time sample from the other two stages.
    """
    id_ = 'chain/time-error'

    def __init__(self, config):
        accuracy = config.requirement('time-error-in-locked-mode/ns')
        limit = config.parameter('time-error-limit/%')
        # exclusive upper bound on absolute time error for any sample
        self._unacceptable = accuracy * (limit / 100)
        # samples in the initial transient period are ignored
        self._transient = config.parameter('transient-period/s')
        # minimum test duration for a valid test
        self._duration_min = config.parameter('min-test-duration/s')
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, gnss_rows, dpll_rows, phc_rows):
        """Collect parsed rows from the GNSS, DPLL and PHC (ts2phc) stages"""
        gnss = _dataframe(_trim_transient(list(gnss_rows), self._transient),
                           ('timestamp', 'state', 'terror'))
        dpll = _dataframe(_trim_transient(list(dpll_rows), self._transient),
                           ('timestamp', 'eecstate', 'state', 'terror'))
        phc = _dataframe(_trim_transient(list(phc_rows), self._transient),
                          ('timestamp', 'interface', 'terror', 'state'))

        if gnss.empty or dpll.empty or phc.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'locked'))
            return

        gnss = gnss.assign(locked=gnss['state'].isin(GNSS_LOCKED), terror=gnss['terror'].astype(float))
        dpll = dpll.assign(locked=dpll['state'].isin(DPLL_LOCKED), terror=dpll['terror'].astype(float))
        phc = phc.assign(locked=phc['state'].isin(PHC_LOCKED), terror=phc['terror'].astype(float))

        combined = merge_asof(
            phc[['timestamp', 'terror', 'locked']],
            dpll[['timestamp', 'terror', 'locked']],
            on='timestamp', direction='nearest', suffixes=('', '_dpll'),
        )
        combined = merge_asof(
            combined,
            gnss[['timestamp', 'terror', 'locked']],
            on='timestamp', direction='nearest', suffixes=('', '_gnss'),
        )
        combined['terror'] = combined['terror'] + combined['terror_dpll'] + combined['terror_gnss']
        combined['locked'] = combined['locked'] & combined['locked_dpll'] & combined['locked_gnss']
        self._combined = combined[['timestamp', 'terror', 'locked']]

    def _test(self):
        if self._result is None:
            data = self._combined
            if data is None or len(data) == 0:
                (self._result, self._reason) = ("error", "no data")
            elif not data['locked'].all():
                (self._result, self._reason) = (False, "loss of lock")
            elif self._unacceptable <= data['terror'].abs().max():
                (self._result, self._reason) = (False, "unacceptable time error")
            elif data.iloc[-1].timestamp - data.iloc[0].timestamp < self._duration_min:
                (self._result, self._reason) = (False, "short test duration")
            elif len(data) - 1 < self._duration_min:
                (self._result, self._reason) = (False, "short test samples")
            else:
                (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is None:
            data = self._combined
            if data is None or len(data) == 0:
                self._analysis = {}
            else:
                self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
                self._duration = data.iloc[-1].timestamp - data.iloc[0].timestamp
                self._analysis = {'terror': Analyzer._statistics(data['terror'], 'ns')}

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
