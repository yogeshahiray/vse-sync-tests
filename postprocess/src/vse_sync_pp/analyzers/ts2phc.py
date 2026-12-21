### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze ts2phc log messages"""
from .analyzer import Analyzer
from .analyzer import TimeErrorAnalyzerBase
from .analyzer import TimeDeviationAnalyzerBase
from .analyzer import MaxTimeIntervalErrorAnalyzerBase


class TimeErrorAnalyzer(TimeErrorAnalyzerBase):
    """Analyze time error"""
    id_ = 'ts2phc/time-error'
    parser = id_
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class OffsetToGnssAnalyzer(TimeErrorAnalyzerBase):
    """Analyze ts2phc PHC-to-GNSS offset against a flat KPI target.

    Unlike TimeErrorAnalyzer, the threshold here is not derived from an ITU
    accuracy-budget percentage - it is a standalone KPI target in ns.
    """
    id_ = 'ts2phc/offset-to-gnss'
    parser = 'ts2phc/time-error'
    locked = frozenset({'s2', 's3'})

    @staticmethod
    def _compute_unacceptable(config):
        return config.parameter('max-time-error/ns')

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class TimeDeviationAnalyzer(TimeDeviationAnalyzerBase):
    """Analyze time deviation"""
    id_ = 'ts2phc/time-deviation'
    parser = 'ts2phc/time-error'
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class MaxTimeIntervalErrorAnalyzer(MaxTimeIntervalErrorAnalyzerBase):
    """Analyze max time interval error"""
    id_ = 'ts2phc/mtie'
    parser = 'ts2phc/time-error'
    locked = frozenset({'s2', 's3'})

    def test(self, data):
        return self._check_missing_samples(data, *super().test(data))


class UpdateRateAnalyzer(Analyzer):
    """Analyze the update rate of ts2phc PHC-to-reference offset measurements.

    Verifies that the PHC synchroniser (ts2phc) logs a new offset
    measurement at least once per second throughout the test.
    """
    id_ = 'ts2phc/update-rate'
    parser = 'ts2phc/time-error'

    def __init__(self, config):
        super().__init__(config)
        self._max_interval = config.parameter('max-update-interval/s')
        # ts2phc's own logging has a few milliseconds of jitter around its
        # nominal cadence (observed on a live cluster: a 1.0s-cadence
        # synchroniser logging gaps up to 1.001s), so a small tolerance
        # avoids flagging that jitter as a missed update.
        self._tolerance = config.parameter('tolerance/%') / 100
        self._duration_min = config.parameter('min-test-duration/s')

    @property
    def _threshold(self):
        return self._max_interval * (1 + self._tolerance)

    @staticmethod
    def _intervals(data):
        return data.sort_values('timestamp').timestamp.diff().dropna().astype(float)

    def test(self, data):
        if len(data) == 0:
            return ('error', 'no data')
        if len(data) < 2:
            return (False, 'insufficient samples')
        duration = float(data.timestamp.max() - data.timestamp.min())
        if duration < self._duration_min:
            return (False, 'short test duration')
        if (self._intervals(data) > self._threshold).any():
            return (False, f'offset update interval exceeded {self._threshold}s')
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        intervals = self._intervals(data)
        return {
            'timestamp': self._timestamp_from_dec(data.timestamp.min()),
            'duration': float(data.timestamp.max() - data.timestamp.min()),
            'max-update-interval/s': self._max_interval,
            'tolerance/%': self._tolerance * 100,
            'interval': self._statistics(intervals, 's') if len(intervals) else {},
        }
