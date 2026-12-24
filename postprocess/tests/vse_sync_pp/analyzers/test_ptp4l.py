### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.ptp4l"""

import random
from unittest import TestCase
from collections import namedtuple
from decimal import Decimal
import math

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.ptp4l import (
    OffsetToGrandmasterAnalyzer,
    DownstreamTimeErrorAnalyzer,
    FilteredDownstreamTimeErrorAnalyzer,
    ConstantTimeErrorAnalyzer,
    DynamicTimeErrorAnalyzer,
    HighPassDynamicTimeErrorAnalyzer,
    RelativeConstantTimeErrorAnalyzer,
    RelativeDynamicTimeErrorAnalyzer,
)

from .test_analyzer import AnalyzerTestBuilder

TERR = namedtuple('TERR', ('timestamp', 'terror', 'state'))


class TestOffsetToGrandmasterAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l.OffsetToGrandmasterAnalyzer"""
    constructor = OffsetToGrandmasterAnalyzer
    id_ = 'ptp4l/offset-to-grandmaster'
    parser = 'ptp4l/time-error'
    expect = (
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                # state s1 causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                # terror of 100 is unacceptable (exclusive upper bound)
                TERR(Decimal(3), 100, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "unacceptable time error",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 100,
                    'range': 100,
                    'mean': 20,
                    'stddev': round(math.sqrt(2000), 3),
                    'variance': 2000.0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 99, 's2'),
                TERR(Decimal(2), -99, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': -99,
                    'max': 99,
                    'range': 198,
                    'mean': 0,
                    'stddev': round(math.sqrt(99**2 * 2 / 4), 3),
                    'variance': round(99**2 * 2 / 4, 3),
                },
            },
        },
    )


class TestDownstreamTimeErrorAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l.DownstreamTimeErrorAnalyzer"""
    constructor = DownstreamTimeErrorAnalyzer
    id_ = 'ptp4l/downstream-time-error'
    parser = 'ptp4l/time-error'
    expect = (
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 30,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
                'measurement-uncertainty/ns': 50,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 30,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
                'measurement-uncertainty/ns': 50,
            },
            'rows': (
                TERR(Decimal(0), 0, 's0'),
                # any state other than s0 (free-running) causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's0'),
                TERR(Decimal(3), 0, 's0'),
                TERR(Decimal(4), 0, 's0'),
                TERR(Decimal(5), 0, 's0'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
                'peak_time_error/ns': 0,
                'peak_timestamp': Decimal(1),
                'uncertainty/ns': 50.0,
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 30,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
                'measurement-uncertainty/ns': 50,
            },
            'rows': (
                TERR(Decimal(0), 0, 's0'),
                TERR(Decimal(1), 0, 's0'),
                TERR(Decimal(2), 0, 's0'),
                # terror of 30 is unacceptable (exclusive upper bound)
                TERR(Decimal(3), 30, 's0'),
                TERR(Decimal(4), 0, 's0'),
                TERR(Decimal(5), 0, 's0'),
            ),
            'result': False,
            'reason': "unacceptable time error",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 30,
                    'range': 30,
                    'mean': 6,
                    'stddev': round(math.sqrt(180), 3),
                    'variance': 180.0,
                },
                'peak_time_error/ns': 30,
                'peak_timestamp': Decimal(3),
                'uncertainty/ns': 50.0,
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 30,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
                'measurement-uncertainty/ns': 50,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 29, 's0'),
                TERR(Decimal(2), -29, 's0'),
                TERR(Decimal(3), 0, 's0'),
                TERR(Decimal(4), 0, 's0'),
                TERR(Decimal(5), 0, 's0'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': -29,
                    'max': 29,
                    'range': 58,
                    'mean': 0,
                    'stddev': round(math.sqrt(29**2 * 2 / 4), 3),
                    'variance': round(29**2 * 2 / 4, 3),
                },
                'peak_time_error/ns': 29,
                'peak_timestamp': Decimal(1),
                'uncertainty/ns': 50.0,
            },
        },
    )


class TestConstantTimeErrorAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l.ConstantTimeErrorAnalyzer"""
    constructor = ConstantTimeErrorAnalyzer
    id_ = 'ptp4l/downstream-constant-time-error'
    parser = 'ptp4l/time-error'
    expect = (
        {
            'requirements': None,
            'parameters': {
                'max-cte/ns': 10,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {
                'max-cte/ns': 10,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's0'),
                # any state other than s0 (free-running) causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's0'),
                TERR(Decimal(3), 0, 's0'),
                TERR(Decimal(4), 0, 's0'),
                TERR(Decimal(5), 0, 's0'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'cte/ns': 0.0,
                'samples': 5,
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-cte/ns': 10,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's0'),
                # mean of 10 over the test window is unacceptable (exclusive upper bound)
                TERR(Decimal(1), 10, 's0'),
                TERR(Decimal(2), 10, 's0'),
                TERR(Decimal(3), 10, 's0'),
                TERR(Decimal(4), 10, 's0'),
                TERR(Decimal(5), 10, 's0'),
            ),
            'result': False,
            'reason': "unacceptable constant time error",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'cte/ns': 10.0,
                'samples': 5,
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-cte/ns': 10,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                # a consistent negative mean is reported signed, not just its magnitude
                TERR(Decimal(1), -5, 's0'),
                TERR(Decimal(2), -5, 's0'),
                TERR(Decimal(3), -5, 's0'),
                TERR(Decimal(4), -5, 's0'),
                TERR(Decimal(5), -5, 's0'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'cte/ns': -5.0,
                'samples': 5,
            },
        },
    )


def filtered_config(max_time_error=5, transient=0, min_test_duration=10):
    """Return a `Config` for `FilteredDownstreamTimeErrorAnalyzer` under test"""
    return Config(parameters={
        'max-time-error/ns': max_time_error,
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _filtered_rows(count, rate_hz=10, terror=1, jitter=0.5):
    """Return `count` TERR rows at `rate_hz`, with small pseudo-random jitter"""
    rng = random.Random(1)
    return tuple(
        TERR(Decimal(i) / rate_hz, terror + rng.uniform(-jitter, jitter), 's0')
        for i in range(count)
    )


class TestFilteredDownstreamTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.ptp4l.FilteredDownstreamTimeErrorAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'D')
        analyzer.collect()
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_loss_of_lock(self):
        """Any state other than s0 (free-running) causes failure"""
        rows = list(_filtered_rows(300))
        rows[10] = rows[10]._replace(state='s1')
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'D')
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "loss of lock")

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration errors"""
        rows = _filtered_rows(20)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(min_test_duration=100), 'D')
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_class_d_pass(self):
        """Class D with filtered peak under the limit passes"""
        rows = _filtered_rows(300, terror=1, jitter=0.5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'D')
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['declared_class'], 'D')
        self.assertIn('Class D', analysis['verdict_rule'])
        self.assertEqual(analysis['filter'], {
            'type': 'first-order butterworth low-pass, zero-phase (filtfilt)',
            'bandwidth/Hz': 0.1,
        })
        self.assertLess(abs(analysis['peak_time_error/ns']), 5)
        self.assertIsNotNone(analysis['peak_timestamp'])

    def test_class_d_fail(self):
        """Class D with filtered peak at or over the limit fails"""
        rows = _filtered_rows(300, terror=50, jitter=5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'D')
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable filtered time error")
        self.assertGreaterEqual(abs(analyzer.analysis['peak_time_error/ns']), 5)

    def test_class_c_reports_baseline_without_verdict(self):
        """Class C never fails: the Class D limit doesn't apply, baseline only"""
        rows = _filtered_rows(300, terror=50, jitter=5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'C')
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.reason, "baseline only: Table 7-2 max|TEL| limit applies to Class D, not Class C")
        analysis = analyzer.analysis
        self.assertEqual(analysis['declared_class'], 'C')
        self.assertGreaterEqual(abs(analysis['peak_time_error/ns']), 5)

    def test_class_undeclared_is_inconclusive(self):
        """An undeclared compliance class reports a baseline but no verdict"""
        rows = _filtered_rows(300, terror=1, jitter=0.5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), None)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "compliance class not declared")
        analysis = analyzer.analysis
        self.assertEqual(analysis['declared_class'], 'undeclared')
        self.assertIn('peak_time_error/ns', analysis)

    def test_class_normalization(self):
        """'Class D'/'class c' style strings and case are normalized"""
        rows = _filtered_rows(300, terror=1, jitter=0.5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'class d')
        analyzer.collect(*rows)
        self.assertEqual(analyzer.analysis['declared_class'], 'D')

        rows = _filtered_rows(300, terror=1, jitter=0.5)
        analyzer = FilteredDownstreamTimeErrorAnalyzer(filtered_config(), 'Class C')
        analyzer.collect(*rows)
        self.assertEqual(analyzer.analysis['declared_class'], 'C')


def dynamic_config(max_mtie=10, max_tdev=2, transient=0, min_test_duration=10):
    """Return a `Config` for `DynamicTimeErrorAnalyzer` under test"""
    return Config(parameters={
        'max-mtie/ns': max_mtie,
        'max-tdev/ns': max_tdev,
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _dynamic_rows(count, rate_hz=1, terror=0, jitter=1):
    """Return `count` TERR rows at `rate_hz`, with small pseudo-random jitter"""
    rng = random.Random(1)
    return tuple(
        TERR(Decimal(i) / rate_hz, terror + rng.uniform(-jitter, jitter), 's0')
        for i in range(count)
    )


class TestDynamicTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.ptp4l.DynamicTimeErrorAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config())
        analyzer.collect()
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_loss_of_lock(self):
        """Any state other than s0 (free-running) causes failure"""
        rows = list(_dynamic_rows(1200))
        rows[10] = rows[10]._replace(state='s1')
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config())
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "loss of lock")

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration errors"""
        rows = _dynamic_rows(5)
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config(min_test_duration=100))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_insufficient_duration_for_tdev(self):
        """A capture too short for even tau=1s's 12x TDEV margin is inconclusive for TDEV"""
        rows = _dynamic_rows(11)  # 10s duration: under TDEV's needed 12s for tau=1s
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config(min_test_duration=5))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "insufficient duration to evaluate tdev at any tau")
        self.assertEqual(analyzer.analysis['tdev_longest_tau_evaluated/s'], None)

    def test_pass_reports_mtie_and_tdev(self):
        """Sufficient low-jitter data passes, reporting both MTIE and TDEV baselines"""
        rows = _dynamic_rows(1200, jitter=1)
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config())
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['mtie']['units'], 'ns')
        self.assertEqual(analysis['tdev']['units'], 'ns')
        self.assertEqual(analysis['mtie_longest_tau_evaluated/s'], 1000)
        # duration is ~1199s; TDEV's 12x margin limits coverage well under 1000s
        self.assertLess(analysis['tdev_longest_tau_evaluated/s'], 1000)
        self.assertGreater(analysis['tdev_longest_tau_evaluated/s'], 0)

    def test_mtie_fail(self):
        """MTIE at or over the configured limit fails, independent of TDEV"""
        rows = _dynamic_rows(1200, jitter=1)
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config(max_mtie=0.0001))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable mtie")

    def test_tdev_fail(self):
        """TDEV at or over the configured limit fails when MTIE passes"""
        rows = _dynamic_rows(1200, jitter=1)
        analyzer = DynamicTimeErrorAnalyzer(dynamic_config(max_tdev=0.0001))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable tdev")


def dteh_config(max_pp=30, transient=0, min_test_duration=10):
    """Return a `Config` for `HighPassDynamicTimeErrorAnalyzer` under test"""
    return Config(parameters={
        'max-dteh-peak-to-peak/ns': max_pp,
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _dteh_rows(count, rate_hz=1, terror=0, jitter=1):
    """Return `count` TERR rows at `rate_hz`, with small pseudo-random jitter"""
    rng = random.Random(1)
    return tuple(
        TERR(Decimal(i) / rate_hz, terror + rng.uniform(-jitter, jitter), 's0')
        for i in range(count)
    )


class TestHighPassDynamicTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.ptp4l.HighPassDynamicTimeErrorAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config())
        analyzer.collect()
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_loss_of_lock(self):
        """Any state other than s0 (free-running) causes failure"""
        rows = list(_dteh_rows(1200))
        rows[10] = rows[10]._replace(state='s1')
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config())
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "loss of lock")

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration errors"""
        rows = _dteh_rows(20)
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config(min_test_duration=100))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_pass_reports_peak_to_peak(self):
        """Sufficient low-jitter data passes and reports a peak-to-peak baseline"""
        rows = _dteh_rows(1200, terror=1000, jitter=1)
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config())
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertLess(analysis['dteh_peak_to_peak/ns'], 30)
        self.assertEqual(analysis['dteh']['units'], 'ns')
        self.assertEqual(analysis['filter']['bandwidth/Hz'], 0.1)
        self.assertIn('high-pass', analysis['filter']['type'])

    def test_fail(self):
        """A peak-to-peak at or over the configured limit fails"""
        rows = _dteh_rows(1200, jitter=1)
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config(max_pp=0.0001))
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable dTEH peak-to-peak")

    def test_dteh_cancels_constant_offset(self):
        """A large constant offset (cTE) does not count toward dTEH peak-to-peak"""
        rows = _dteh_rows(1200, terror=10_000_000, jitter=1)
        analyzer = HighPassDynamicTimeErrorAnalyzer(dteh_config())
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertLess(analyzer.analysis['dteh_peak_to_peak/ns'], 30)


def cter_config(max_cter=12, transient=0, min_test_duration=10):
    """Return a `Config` for `RelativeConstantTimeErrorAnalyzer` under test"""
    return Config(parameters={
        'max-cter/ns': max_cter,
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _cter_rows(count, cte, state='s0', rate_hz=1, jitter=0.1):
    """Return `count` 6-field ptp4l time-error rows at `rate_hz`, centred on `cte`"""
    rng = random.Random(1)
    return tuple(
        (Decimal(i) / rate_hz, 'eth0', cte + rng.uniform(-jitter, jitter), state, 0, 12)
        for i in range(count)
    )


def _inject_gap(rows, index, gap_seconds):
    """Return `rows` with every timestamp from `index` onward shifted later
    by `gap_seconds`, simulating a dropped-samples gap in the capture"""
    rows = list(rows)
    for i in range(index, len(rows)):
        row = rows[i]
        rows[i] = (row[0] + gap_seconds,) + row[1:]
    return tuple(rows)


class TestRelativeConstantTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.ptp4l.RelativeConstantTimeErrorAnalyzer"""

    def test_no_ports(self):
        """No collected ports produces 'fewer than two ports to compare'"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "fewer than two ports to compare")
        self.assertEqual(analyzer.analysis, {})

    def test_single_port(self):
        """A single port is not enough to compute a relative quantity"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({'a': _cter_rows(20, 0)})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "fewer than two ports to compare")

    def test_port_with_no_data(self):
        """A port with no rows at all fails for that port by name"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({'a': _cter_rows(20, 0), 'b': ()})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data for port b")

    def test_loss_of_lock(self):
        """Any state other than s0 on any port causes failure, named by port"""
        rows_b = list(_cter_rows(20, 0))
        rows_b[5] = rows_b[5][:3] + ('s1',) + rows_b[5][4:]
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({'a': _cter_rows(20, 0), 'b': tuple(rows_b)})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "loss of lock on port b")

    def test_short_test_duration(self):
        """A port with too short a window fails for that port by name"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config(min_test_duration=100))
        analyzer.collect({'a': _cter_rows(1200, 0), 'b': _cter_rows(20, 0)})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration on port b")

    def test_missing_samples_on_one_port(self):
        """A port whose capture has a gap fails for that port by name, even
        though the other port's capture is otherwise fine"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        rows_b = _inject_gap(_cter_rows(1200, 0), 600, 100)
        analyzer.collect({'a': _cter_rows(1200, 0), 'b': rows_b})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "missing test samples on port b")

    def test_pass_reports_per_port_cte_and_worst_pair(self):
        """Ports within the cTER budget pass, reporting per-port cTE and the worst pair"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({
            'a': _cter_rows(1200, 0),
            'b': _cter_rows(1200, 5),
            'c': _cter_rows(1200, -5),
        })
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(set(analysis['per_port_cte/ns'].keys()), {'a', 'b', 'c'})
        self.assertAlmostEqual(analysis['per_port_cte/ns']['a'], 0, delta=0.1)
        self.assertAlmostEqual(analysis['per_port_cte/ns']['b'], 5, delta=0.1)
        self.assertAlmostEqual(analysis['per_port_cte/ns']['c'], -5, delta=0.1)
        self.assertEqual(set(analysis['worst_pair']), {'b', 'c'})
        self.assertAlmostEqual(abs(analysis['worst_pair_cter/ns']), 10, delta=0.2)

    def test_fail_on_excessive_cter(self):
        """Ports whose cTE differs by more than the cTER budget fail"""
        analyzer = RelativeConstantTimeErrorAnalyzer(cter_config())
        analyzer.collect({
            'a': _cter_rows(1200, 0),
            'b': _cter_rows(1200, 20),
        })
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable relative constant time error")
        self.assertEqual(set(analyzer.analysis['worst_pair']), {'a', 'b'})


def rel_dynamic_config(max_mtie=14, transient=0, min_test_duration=10):
    """Return a `Config` for `RelativeDynamicTimeErrorAnalyzer` under test"""
    return Config(parameters={
        'max-mtie/ns': max_mtie,
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _rel_rows(count, cte=0, drift_per_sample=0, state='s0', rate_hz=1, jitter=0.1, seed=1):
    """Return `count` 6-field ptp4l time-error rows at `rate_hz`, centred on
    `cte` with an optional linear drift. The same `seed` (default 1, matching
    jitter in other ports built the same way) reproduces identical jitter,
    isolating a constant offset or an injected drift as the only difference
    between two ports' sequences."""
    rng = random.Random(seed)
    return tuple(
        (Decimal(i) / rate_hz, 'eth0', cte + i * drift_per_sample + rng.uniform(-jitter, jitter), state, 0, 12)
        for i in range(count)
    )


class TestRelativeDynamicTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.ptp4l.RelativeDynamicTimeErrorAnalyzer"""

    def test_no_ports(self):
        """No collected ports produces 'fewer than two ports to compare'"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "fewer than two ports to compare")
        self.assertEqual(analyzer.analysis, {})

    def test_single_port(self):
        """A single port is not enough to compute a relative quantity"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({'a': _rel_rows(20)})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "fewer than two ports to compare")

    def test_port_with_no_data(self):
        """A port with no rows at all fails for that port by name"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({'a': _rel_rows(20), 'b': ()})
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data for port b")

    def test_loss_of_lock(self):
        """Any state other than s0 on any port causes failure, named by port"""
        rows_b = list(_rel_rows(20))
        rows_b[5] = rows_b[5][:3] + ('s1',) + rows_b[5][4:]
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({'a': _rel_rows(20), 'b': tuple(rows_b)})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "loss of lock on port b")

    def test_short_test_duration(self):
        """A port with too short a window fails for that port by name"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config(min_test_duration=100))
        analyzer.collect({'a': _rel_rows(1200), 'b': _rel_rows(20)})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration on port b")

    def test_missing_samples_on_one_port(self):
        """A port whose capture has a gap fails for that port by name, even
        though the other port's capture is otherwise fine"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        rows_b = _inject_gap(_rel_rows(1200), 600, 100)
        analyzer.collect({'a': _rel_rows(1200), 'b': rows_b})
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "missing test samples on port b")

    def test_large_cter_does_not_imply_failure_here(self):
        """A large constant offset between ports cancels in the difference
        sequence and does not by itself fail this test"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({
            'a': _rel_rows(1200, cte=0),
            'b': _rel_rows(1200, cte=1000),  # same seed -> identical jitter, huge cTER
        })
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(set(analysis['worst_pair']), {'a', 'b'})
        self.assertLess(analysis['worst_pair_mtie/ns'], 14)
        self.assertIn('a-b', analysis['pair_mtie_peak/ns'])

    def test_fail_on_diverging_drift(self):
        """A port pair whose dynamic (time-varying) components diverge fails,
        independent of any constant offset between them"""
        analyzer = RelativeDynamicTimeErrorAnalyzer(rel_dynamic_config())
        analyzer.collect({
            'a': _rel_rows(1200, cte=0, drift_per_sample=0),
            'b': _rel_rows(1200, cte=0, drift_per_sample=1),
        })
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "unacceptable relative mtie")
        self.assertEqual(set(analyzer.analysis['worst_pair']), {'a', 'b'})
        self.assertGreaterEqual(analyzer.analysis['worst_pair_mtie/ns'], 14)
