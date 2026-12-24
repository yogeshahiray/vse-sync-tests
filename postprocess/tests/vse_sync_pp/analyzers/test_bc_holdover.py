### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.bc_holdover"""

from unittest import TestCase
from collections import namedtuple

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.bc_holdover import BCHoldoverClockClassAnalyzer

CLOCK_CLASS = namedtuple(
    'ClockClass', ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance')
)

STATE_LOCKED = 6
STATE_HOLDOVER_1 = 135
STATE_HOLDOVER_2 = 165
STATE_FREERUN = 248


def cc_row(timestamp, clock_class):
    """Return a CLOCK_CLASS row (clockAccuracy/offsetScaledLogVariance unchecked)"""
    return CLOCK_CLASS(timestamp, clock_class, '0x00', '0x0000')


def config(holdover_clock_classes=(STATE_HOLDOVER_1, STATE_HOLDOVER_2, STATE_FREERUN), freerun_clock_class=STATE_FREERUN):
    """Return a `Config` for `BCHoldoverClockClassAnalyzer` under test"""
    return Config(parameters={
        'holdover-clock-classes': list(holdover_clock_classes),
        'freerun-clock-class': freerun_clock_class,
    })


class TestBCHoldoverClockClassAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.bc_holdover.BCHoldoverClockClassAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=2)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_data_before_fault(self):
        """No data preceding the fault timestamp produces an error"""
        rows = (cc_row(2, STATE_LOCKED), cc_row(3, STATE_HOLDOVER_1))
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data before upstream PTP loss")

    def test_not_locked_before_fault(self):
        """A clock not locked immediately before the fault produces an error"""
        rows = (cc_row(0, STATE_LOCKED), cc_row(1, STATE_FREERUN), cc_row(2, STATE_HOLDOVER_1))
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "clock not locked before upstream PTP loss")

    def test_no_data_after_fault(self):
        """No data at or after the fault timestamp fails"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(5))
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=10)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "no data after upstream PTP loss")

    def test_never_reaches_freerun(self):
        """A clock that only ever reaches an intermediate holdover class fails"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_HOLDOVER_1), cc_row(3, STATE_HOLDOVER_1),
        )
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=1)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "clock did not reach freerun")
        self.assertIsNone(analyzer.analysis['freerun_entry_time/s'])

    def test_wrong_clock_class(self):
        """A clock class outside the configured holdover ladder fails"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, 999),
        )
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=1)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "wrong clock class 999")

    def test_full_progression_reaches_freerun(self):
        """A progression through the configured holdover ladder to freerun passes"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_HOLDOVER_1),
            cc_row(3, STATE_HOLDOVER_2),
            cc_row(4, STATE_FREERUN),
        )
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=1)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['freerun_entry_time/s'], 3)
        self.assertEqual(analyzer.analysis['total_transitions'], 3)

    def test_direct_to_freerun(self):
        """Jumping straight to freerun (skipping intermediate tiers) still passes

        Unlike T-GM's HoldoverClockClassAnalyzer, no transition-legality
        graph is enforced here - the exact telecom-profile ladder a given
        deployment uses isn't assumed, only that observed classes stay
        within the configured set and that freerun is eventually reached.
        """
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_FREERUN),
        )
        analyzer = BCHoldoverClockClassAnalyzer(config(), fault_timestamp=1)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
