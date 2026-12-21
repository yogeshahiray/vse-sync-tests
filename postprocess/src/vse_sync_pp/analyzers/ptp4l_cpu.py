### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze ptp4l process CPU usage"""

from pandas import Series

from .analyzer import Analyzer

# USER_HZ: the kernel clock tick rate used for utime/stime accounting in
# /proc/<pid>/stat. This has been fixed at 100 on every architecture Linux
# currently supports since the tickless/HRTIMER changes, so it is not worth
# sourcing from the target at collection time.
CLK_TCK = 100


class CpuUsageAnalyzer(Analyzer):
    """Analyze the CPU overhead of the ptp4l process against a flat KPI target.

    Computes ptp4l's CPU usage, in millicores, from the delta in its
    cumulative utime+stime (as sampled from /proc/<pid>/stat) between
    consecutive polls, and verifies it does not exceed a flat KPI target.
    """
    id_ = 'ptp4l/cpu-usage'
    parser = id_

    def __init__(self, config):
        super().__init__(config)
        self._max_millicpu = config.parameter('max-cpu/millicpu')
        # minimum window over which to aggregate ticks before computing a
        # rate. /proc/<pid>/stat only has 10ms tick granularity, so at the
        # collector's ~1s poll cadence a single tick of rounding noise is a
        # large relative error; aggregating over a longer window averages
        # that noise out while still catching sustained overuse.
        self._min_interval = config.parameter('min-interval/s')
        # samples in the initial transient period are ignored
        self._transient = config.parameter('transient-period/s')
        # minimum test duration for a valid test
        self._duration_min = config.parameter('min-test-duration/s')

    def prepare(self, rows):
        idx = 0
        try:
            tstart = rows[0].timestamp + self._transient
        except IndexError:
            pass
        else:
            while idx < len(rows):
                if tstart <= rows[idx].timestamp:
                    break
                idx += 1
        return super().prepare(rows[idx:])

    def _millicpu(self, data):
        """Return a Series of millicpu usage over non-overlapping windows.

        Samples are accumulated into a window until at least
        `min-interval/s` of wall-clock time has passed, then a rate is
        computed for that whole window and a new one started from the
        sample that closed it. A window spanning a ptp4l restart (pid
        change) is dropped rather than reported, since the cumulative
        utime/stime counters reset and a delta across them is meaningless.
        """
        ordered = data.sort_values('timestamp')
        millicpu = []
        start = None
        for row in ordered.itertuples():
            if start is None or row.pid != start.pid:
                start = row
                continue
            elapsed = float(row.timestamp - start.timestamp)
            if elapsed >= self._min_interval:
                delta_ticks = (row.utime + row.stime) - (start.utime + start.stime)
                millicpu.append((delta_ticks / CLK_TCK / elapsed) * 1000)
                start = row
        return Series(millicpu, dtype=float)

    def test(self, data):
        if len(data) == 0:
            return ('error', 'no data')
        duration = float(data.timestamp.max() - data.timestamp.min())
        if duration < self._duration_min:
            return (False, 'short test duration')
        millicpu = self._millicpu(data)
        if len(millicpu) == 0:
            return ('error', 'no data')
        if millicpu.max() >= self._max_millicpu:
            return (False, 'unacceptable CPU usage')
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        millicpu = self._millicpu(data)
        return {
            'timestamp': self._timestamp_from_dec(data.timestamp.min()),
            'duration': float(data.timestamp.max() - data.timestamp.min()),
            'max-cpu/millicpu': self._max_millicpu,
            'millicpu': self._statistics(millicpu, 'millicpu') if len(millicpu) else {},
        }
