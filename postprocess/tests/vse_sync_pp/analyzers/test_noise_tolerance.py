### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.noise_tolerance"""

import random
from decimal import Decimal
from unittest import TestCase

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.noise_tolerance import NoiseToleranceAnalyzer


def noise_tolerance_config(transient=0, min_test_duration=10):
    """Return a `Config` for `NoiseToleranceAnalyzer` under test"""
    return Config(parameters={
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _upstream_rows(count, state='s2', rate_hz=1, jitter=0.1, seed=1):
    """Return `count` 6-field ptp4l time-error rows at `rate_hz`, as if from
    the SUT's own upstream-facing port"""
    rng = random.Random(seed)
    return tuple(
        (Decimal(i) / rate_hz, 'master', rng.uniform(-jitter, jitter), state, 0, 12)
        for i in range(count)
    )


def _master_rows(*clock_ids_at):
    """Return SelectedMasterParser-shaped rows from (timestamp, clock_id) pairs"""
    return tuple((Decimal(ts), clock_id) for (ts, clock_id) in clock_ids_at)


class TestNoiseToleranceAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.noise_tolerance.NoiseToleranceAnalyzer"""

    def test_no_data(self):
        """No collected upstream data is an error"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A window shorter than min-test-duration/s fails"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config(min_test_duration=100))
        analyzer.collect(_upstream_rows(20), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_lost_lock(self):
        """Any state other than the locked set fails as a loss of lock"""
        rows = list(_upstream_rows(1200))
        rows[500] = rows[500][:3] + ('s1',) + rows[500][4:]
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(tuple(rows), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "lost lock")
        analysis = analyzer.analysis
        self.assertEqual(analysis['lock_loss_count'], 1)
        self.assertEqual(analysis['first_lock_loss']['state'], 's1')

    def test_reference_switch(self):
        """More than one distinct selected master clock id fails"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(
            _upstream_rows(1200),
            _master_rows((0, 'aaaaaa.fffe.111111'), (600, 'bbbbbb.fffe.222222')),
        )
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "reference switch detected")
        self.assertEqual(
            analyzer.analysis['selected_master_clock_ids'],
            ['aaaaaa.fffe.111111', 'bbbbbb.fffe.222222'],
        )

    def test_pass_no_master_events(self):
        """Zero selected-master events (the normal steady-state case) is not
        itself evidence of a reference switch"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(_upstream_rows(1200), ())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['selected_master_clock_ids'], [])
        self.assertEqual(analysis['lock_loss_count'], 0)
        self.assertNotIn('first_lock_loss', analysis)
        self.assertIsNone(analysis['output_time_error/ns'])

    def test_pass_single_master_event(self):
        """A single selected-master event (the initial selection) is not a switch"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(
            _upstream_rows(1200),
            _master_rows((0, 'aaaaaa.fffe.111111')),
        )
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(
            analyzer.analysis['selected_master_clock_ids'], ['aaaaaa.fffe.111111'])

    def test_output_time_error_reported_when_given(self):
        """A downstream capture, when given, is reported but does not affect
        the verdict even when it looks poor"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        downstream = tuple(
            (Decimal(i), 'eth0', 1000000, 's0', 0, 12) for i in range(1200)
        )
        analyzer.collect(_upstream_rows(1200), (), downstream_rows=downstream)
        self.assertTrue(analyzer.result)
        output_stats = analyzer.analysis['output_time_error/ns']
        self.assertIsNotNone(output_stats)
        self.assertEqual(output_stats['mean'], 1000000)

    def test_missing_samples(self):
        """A gap in the upstream capture fails as missing test samples"""
        rows = list(_upstream_rows(1200))
        rows = [
            (row[0] + Decimal(100), *row[1:]) if i >= 600 else row
            for (i, row) in enumerate(rows)
        ]
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(tuple(rows), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "missing test samples")
