### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.chain"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.chain import ChainedTimeErrorAnalyzer

GNSS = namedtuple('GNSS', ('timestamp', 'state', 'terror'))
DPLL = namedtuple('DPLL', ('timestamp', 'eecstate', 'state', 'terror'))
PHC = namedtuple('PHC', ('timestamp', 'interface', 'terror', 'state'))


def config(limit=100, transient=0, duration_min=3):
    """Return a `Config` for `ChainedTimeErrorAnalyzer` under test"""
    return Config(requirements='G.8272/PRTC-A', parameters={
        'time-error-limit/%': limit,
        'transient-period/s': transient,
        'min-test-duration/s': duration_min,
    })


class TestChainedTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.chain.ChainedTimeErrorAnalyzer"""

    def test_no_data(self):
        """An empty stage produces 'no data'"""
        analyzer = ChainedTimeErrorAnalyzer(config())
        analyzer.collect((), (), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_combined_terror_within_limit(self):
        """Combined time error within the overall limit passes"""
        gnss = tuple(GNSS(Decimal(t), 5, 10) for t in range(5))
        dpll = tuple(DPLL(Decimal(t), 2, 2, 20) for t in range(5))
        phc = tuple(PHC(Decimal(t), 'eth0', 30, 's2') for t in range(5))
        analyzer = ChainedTimeErrorAnalyzer(config())
        analyzer.collect(gnss, dpll, phc)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['terror']['max'], 60)

    def test_combined_terror_exceeds_limit(self):
        """Combined time error exceeding the overall limit fails"""
        gnss = tuple(GNSS(Decimal(t), 5, 50) for t in range(5))
        dpll = tuple(DPLL(Decimal(t), 2, 2, 30) for t in range(5))
        phc = tuple(PHC(Decimal(t), 'eth0', 30, 's2') for t in range(5))
        analyzer = ChainedTimeErrorAnalyzer(config())
        analyzer.collect(gnss, dpll, phc)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "unacceptable time error")

    def test_loss_of_lock_on_any_stage(self):
        """Loss of lock on any one stage fails the combined result"""
        gnss = tuple(GNSS(Decimal(t), 5, 0) for t in range(5))
        dpll = tuple(
            DPLL(Decimal(t), 2, 1 if t == 3 else 2, 0) for t in range(5)
        )  # state 1 (DPLL_FREERUN) is not locked
        phc = tuple(PHC(Decimal(t), 'eth0', 0, 's2') for t in range(5))
        analyzer = ChainedTimeErrorAnalyzer(config())
        analyzer.collect(gnss, dpll, phc)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "loss of lock")

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration fails"""
        gnss = tuple(GNSS(Decimal(t), 5, 0) for t in range(5))
        dpll = tuple(DPLL(Decimal(t), 2, 2, 0) for t in range(5))
        phc = tuple(PHC(Decimal(t), 'eth0', 0, 's2') for t in range(5))
        analyzer = ChainedTimeErrorAnalyzer(config(duration_min=100))
        analyzer.collect(gnss, dpll, phc)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_short_test_samples(self):
        """Too few samples across a long enough window fails"""
        gnss = (GNSS(Decimal(0), 5, 0), GNSS(Decimal(100), 5, 0))
        dpll = (DPLL(Decimal(0), 2, 2, 0), DPLL(Decimal(100), 2, 2, 0))
        phc = (PHC(Decimal(0), 'eth0', 0, 's2'), PHC(Decimal(100), 'eth0', 0, 's2'))
        analyzer = ChainedTimeErrorAnalyzer(config(duration_min=50))
        analyzer.collect(gnss, dpll, phc)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "short test samples")

    def test_transient_period_ignored(self):
        """Samples within the initial transient period are ignored"""
        gnss = tuple(GNSS(Decimal(t), 5, 0) for t in range(5))
        dpll = tuple(DPLL(Decimal(t), 2, 2, 0) for t in range(5))
        # unlocked sample at t=0 only, inside the transient window
        phc = tuple(
            PHC(Decimal(t), 'eth0', 0, 's1' if t == 0 else 's2') for t in range(5)
        )
        analyzer = ChainedTimeErrorAnalyzer(config(transient=1))
        analyzer.collect(gnss, dpll, phc)
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.timestamp, 1.0)
