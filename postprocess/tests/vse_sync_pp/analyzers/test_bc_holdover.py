### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.bc_holdover"""

from unittest import TestCase
from collections import namedtuple

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.bc_holdover import (
    BCHoldoverClockClassAnalyzer,
    BCHoldoverEntryTimeAnalyzer,
    BCHoldoverPerformanceAnalyzer,
    BCHoldoverTimeErrorAnalyzer,
)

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


def config(holdover_clock_classes=(STATE_HOLDOVER_1, STATE_HOLDOVER_2, STATE_FREERUN),
           freerun_clock_class=STATE_FREERUN):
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


PTP4L = namedtuple(
    'PTP4L', ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay')
)


def ptp4l_row(timestamp, terror):
    """Return a PTP4L row (a jumphost free-running monitor time-error sample)"""
    return PTP4L(timestamp, 'master', terror, 's0', 0, 0)


def entry_config(max_entry_time=30):
    """Return a `Config` for `BCHoldoverEntryTimeAnalyzer` under test"""
    return Config(parameters={'max-entry-time/s': max_entry_time})


def budget_config(max_time_error=500, holdover_duration=None):
    """Return a `Config` for `BCHoldoverTimeErrorAnalyzer` (and
    `BCHoldoverPerformanceAnalyzer`) under test"""
    parameters = {
        'max-time-error/ns': max_time_error,
        'holdover-clock-classes': [STATE_HOLDOVER_1, STATE_HOLDOVER_2, STATE_FREERUN],
        'freerun-clock-class': STATE_FREERUN,
    }
    if holdover_duration is not None:
        parameters['holdover-duration/s'] = holdover_duration
    return Config(parameters=parameters)


def full_progression_rows():
    """Return Announce-dump rows for a lock -> holdover -> freerun progression
    (fault at t=1, first holdover class at t=6, freerun from t=100)"""
    return (
        cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED), cc_row(2, STATE_LOCKED),
        cc_row(6, STATE_HOLDOVER_1), cc_row(7, STATE_HOLDOVER_1),
        cc_row(60, STATE_HOLDOVER_2), cc_row(61, STATE_HOLDOVER_2),
        cc_row(100, STATE_FREERUN), cc_row(101, STATE_FREERUN),
    )


def drifting_offset_rows():
    """Return monitor rows drifting away through the progression above"""
    return (
        ptp4l_row(0, 0), ptp4l_row(5, 50), ptp4l_row(20, -3), ptp4l_row(30, -120),
        ptp4l_row(61, -350), ptp4l_row(90, -900), ptp4l_row(120, -1500),
    )


class TestBCHoldoverEntryTimeAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.bc_holdover.BCHoldoverEntryTimeAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=1)
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_data_before_fault(self):
        """No Announce dump data preceding the fault timestamp produces an error"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(2, 5))
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(rows, ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data before upstream PTP loss")

    def test_not_locked_before_fault(self):
        """A clock not locked immediately before the fault produces an error"""
        rows = (cc_row(0, STATE_LOCKED), cc_row(1, STATE_HOLDOVER_1), cc_row(2, STATE_HOLDOVER_1))
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(rows, ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "clock not locked before upstream PTP loss")

    def test_never_enters_holdover(self):
        """A clock still locked after the fault fails"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(5))
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(rows, ())
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "clock did not enter holdover after upstream PTP loss")

    def test_entry_time_exceeds_target(self):
        """Entering holdover later than the KPI target fails"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(2, STATE_LOCKED),
            cc_row(33, STATE_HOLDOVER_1), cc_row(34, STATE_HOLDOVER_1),
        )
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(rows, ())
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "holdover entry time exceeded target")
        self.assertEqual(analyzer.analysis['holdover_entry_time/s'], 31)

    def test_entry_time_within_target(self):
        """Entering holdover within the KPI target passes, and the analysis
        reports each announced clockClass transition with its time and the
        nearest measured offset"""
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['holdover_entry_time/s'], 4)
        self.assertEqual(analysis['clock_class_after_entry'], STATE_HOLDOVER_1)
        self.assertEqual(analysis['clock_class_transitions'], [
            {'timestamp': 6.0, 'clock_class': STATE_HOLDOVER_1, 'offset/ns': 50.0},
            {'timestamp': 60.0, 'clock_class': STATE_HOLDOVER_2, 'offset/ns': -350.0},
            {'timestamp': 100.0, 'clock_class': STATE_FREERUN, 'offset/ns': -900.0},
        ])

    def test_transitions_without_offsets(self):
        """Transitions are still reported when no monitor offset data is present"""
        analyzer = BCHoldoverEntryTimeAnalyzer(entry_config(), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), ())
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.analysis['clock_class_transitions'], [
            {'timestamp': 6.0, 'clock_class': STATE_HOLDOVER_1},
            {'timestamp': 60.0, 'clock_class': STATE_HOLDOVER_2},
            {'timestamp': 100.0, 'clock_class': STATE_FREERUN},
        ])


class TestBCHoldoverTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.bc_holdover.BCHoldoverTimeErrorAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = BCHoldoverTimeErrorAnalyzer(budget_config(), fault_timestamp=1)
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_holdover_data(self):
        """A clock that never leaves locked produces an error"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(5))
        offsets = tuple(ptp4l_row(t, t) for t in range(5))
        analyzer = BCHoldoverTimeErrorAnalyzer(budget_config(), fault_timestamp=1)
        analyzer.collect(rows, offsets)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data within target duration")

    def test_offset_budget_exceeded(self):
        """A measured time error beyond the configured budget fails

        The sample at t=90 is measured while the holdover class announced is
        still STATE_HOLDOVER_2 (freerun is only announced from t=100), so it
        counts against the budget.
        """
        analyzer = BCHoldoverTimeErrorAnalyzer(budget_config(max_time_error=500), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows())
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "holdover time error exceeded target")
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 900)

    def test_offset_budget_met(self):
        """Measured time error within the configured budget passes"""
        analyzer = BCHoldoverTimeErrorAnalyzer(budget_config(max_time_error=1000), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 900)

    def test_freerun_excluded_from_window(self):
        """Samples measured after freerun is announced don't count against the
        budget: the holdover budget is exhausted once freerun is reached"""
        analyzer = BCHoldoverTimeErrorAnalyzer(budget_config(max_time_error=500), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), (ptp4l_row(t, 400) for t in (20, 105, 120)))
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 400)

    def test_time_based_budget_requires_full_duration(self):
        """A time-based budget errors when the data doesn't cover the target
        holdover duration"""
        analyzer = BCHoldoverTimeErrorAnalyzer(
            budget_config(holdover_duration=100), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows()[:6])
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "test duration shorter than target holdover duration")

    def test_time_based_budget_met(self):
        """A time-based budget passes when the full duration is covered and
        the measured error stays within budget"""
        analyzer = BCHoldoverTimeErrorAnalyzer(
            budget_config(max_time_error=1000, holdover_duration=100), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['holdover-duration/s'], 100)


class TestBCHoldoverPerformanceAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.bc_holdover.BCHoldoverPerformanceAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = BCHoldoverPerformanceAnalyzer(budget_config(), fault_timestamp=1)
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_holdover_data(self):
        """A clock that never leaves locked produces an error"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(5))
        offsets = tuple(ptp4l_row(t, t) for t in range(5))
        analyzer = BCHoldoverPerformanceAnalyzer(budget_config(), fault_timestamp=1)
        analyzer.collect(rows, offsets)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data to report")

    def test_holdover_metrics_reported(self):
        """Samples measured while a holdover class (other than freerun) is
        announced are reported with duration, statistics and drift rate"""
        analyzer = BCHoldoverPerformanceAnalyzer(budget_config(), fault_timestamp=2)
        analyzer.collect(full_progression_rows(), drifting_offset_rows())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        # Samples at t=20 (STATE_HOLDOVER_1), t=30 (STATE_HOLDOVER_1),
        # t=61 (STATE_HOLDOVER_2), t=90 (STATE_HOLDOVER_2); freerun is
        # announced from t=100, so t=120 is not part of the window.
        self.assertEqual(analysis['holdover_duration/s'], 70)
        self.assertTrue(analysis['holdover_recovered'])
        self.assertEqual(analysis['offset']['min'], -900)
        self.assertEqual(analysis['offset']['max'], -3)
        self.assertIsNotNone(analysis['drift_rate/ns per s'])

    def test_only_freerun_announced(self):
        """Samples measured only after freerun is announced produce no
        holdover window: the budget is exhausted once freerun is reached"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(2, STATE_LOCKED),
            cc_row(6, STATE_FREERUN), cc_row(7, STATE_FREERUN),
        )
        offsets = (ptp4l_row(6, -900), ptp4l_row(7, -950))
        analyzer = BCHoldoverPerformanceAnalyzer(budget_config(), fault_timestamp=2)
        analyzer.collect(rows, offsets)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data to report")
