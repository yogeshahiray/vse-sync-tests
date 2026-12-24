### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze PTP Sync message transmission rate"""

from .analyzer import Analyzer


class SyncRateAnalyzer(Analyzer):
    """Analyze the transmission rate of PTP Sync messages on master ports.

    Verifies that Sync messages are transmitted at the configured rate
    (G.8275.1 section 6.2: default 16 messages per second, logSyncInterval
    = -4, i.e. an interval of 0.0625s) on every observed master port,
    throughout the test.
    """
    id_ = 'ptp4l/sync-rate'
    parser = id_

    def __init__(self, config):
        super().__init__(config)
        self._expected_interval = config.parameter('expected-interval/s')
        self._tolerance = config.parameter('tolerance/%') / 100
        self._duration_min = config.parameter('min-test-duration/s')
        # a handful of isolated out-of-tolerance intervals (e.g. a momentary
        # capture-pod scheduling delay) is tolerated over a long test; this
        # bounds how many before the interface is failed outright, so a
        # sustained problem still fails while rare, isolated blips don't.
        self._max_outliers = config.parameter('max-outliers')

    def _outliers(self, intervals):
        lo = self._expected_interval * (1 - self._tolerance)
        hi = self._expected_interval * (1 + self._tolerance)
        return (intervals < lo) | (intervals > hi)

    def _bad_interfaces(self, data):
        bad = []
        for interface, group in data.groupby('interface'):
            group = group.sort_values('timestamp')
            if len(group) < 2:
                bad.append(f'{interface} (insufficient samples)')
                continue
            intervals = group.timestamp.diff().dropna().astype(float)
            if self._outliers(intervals).sum() > self._max_outliers:
                bad.append(interface)
        return bad

    def test(self, data):
        if len(data) == 0:
            return ('error', 'no data')

        duration = float(data.timestamp.max() - data.timestamp.min())
        if duration < self._duration_min:
            return (False, 'short test duration')

        bad_interfaces = self._bad_interfaces(data)
        if bad_interfaces:
            return (False, f'Sync interval out of tolerance on: {", ".join(sorted(bad_interfaces))}')

        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}

        per_interface = {}
        outliers = {}
        for interface, group in data.groupby('interface'):
            group = group.sort_values('timestamp')
            intervals = group.timestamp.diff().dropna().astype(float)
            per_interface[interface] = self._statistics(intervals, 's') if len(intervals) else {}
            outliers[interface] = int(self._outliers(intervals).sum()) if len(intervals) else 0

        return {
            'timestamp': self._timestamp_from_dec(data.timestamp.min()),
            'duration': float(data.timestamp.max() - data.timestamp.min()),
            'expected-interval/s': self._expected_interval,
            'tolerance/%': self._tolerance * 100,
            'max-outliers': self._max_outliers,
            'interfaces': sorted(data.interface.unique().tolist()),
            'interval': per_interface,
            'outliers': outliers,
        }


class ExternalSyncRateAnalyzer(SyncRateAnalyzer):
    """Analyze PTP Sync message transmission rate, externally measured.

    Identical logic to `SyncRateAnalyzer` - it only ever reads `timestamp`
    and `interface` off the collected rows - but fed from a jumphost's
    free-running `ptp4l` monitor log ('ptp4l/time-error') instead of a
    wire capture taken on the SUT itself. Run with
    `--summary_interval` matching the expected Sync interval, the monitor
    logs one line per Sync message it actually receives, so this verifies
    the rate as observed by an independent downstream receiver, not just
    what the SUT believes it sent.
    """
    id_ = 'ptp4l/external-sync-rate'
    parser = 'ptp4l/time-error'
