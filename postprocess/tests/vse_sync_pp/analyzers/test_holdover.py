### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.holdover"""

from unittest import TestCase
from collections import namedtuple

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.holdover import (
    HoldoverEntryTimeAnalyzer,
    HoldoverClockClassAnalyzer,
    HoldoverTimeErrorAnalyzer,
    HoldoverPerformanceAnalyzer,
    HoldoverInSpecOffsetAnalyzer,
    ExternalInSpecOffsetAnalyzer,
    ExternalHoldoverPerformanceAnalyzer,
    HoldoverModelConservatismAnalyzer,
    HoldoverMTIEAnalyzer,
)
from vse_sync_pp.analyzers.pmc import (
    CLOCK_ACCURACY_FOR_CLOCK_CLASS,
    OFFSET_SCALED_LOG_VARIANCE_FOR_CLOCK_CLASS,
    STATE_FREERUN,
    STATE_HOLDOVER_OUT_OF_SPEC1,
    STATE_HOLDOVER_OUT_OF_SPEC2,
    STATE_HOLDOVER_OUT_OF_SPEC3,
)

CLOCK_CLASS = namedtuple(
    'ClockClass', ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance')
)
DPLL_ROW = namedtuple('DpllRow', ('timestamp', 'eecstate', 'state', 'terror'))
PTP4L_ROW = namedtuple('Ptp4lRow', ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))

STATE_LOCKED = 6
STATE_HOLDOVER_IN_SPEC = 7
DPLL_LOCKED = 2
DPLL_HOLDOVER = 4


def config(max_entry_time=30):
    """Return a `Config` for `HoldoverEntryTimeAnalyzer` under test"""
    return Config(parameters={'max-entry-time/s': max_entry_time})


def row(timestamp, clock_class):
    return CLOCK_CLASS(timestamp, clock_class, '0x21', '0x4E5D')


class TestHoldoverEntryTimeAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverEntryTimeAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverEntryTimeAnalyzer(config(), gnss_loss_timestamp=2)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_data_before_gnss_loss(self):
        """No data preceding the GNSS-loss timestamp produces an error"""
        rows = (row(2, STATE_LOCKED), row(3, STATE_LOCKED), row(4, STATE_HOLDOVER_IN_SPEC))
        analyzer = HoldoverEntryTimeAnalyzer(config(), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data before GNSS loss")

    def test_not_locked_before_gnss_loss(self):
        """A clock not locked immediately before GNSS loss produces an error"""
        rows = (row(0, STATE_LOCKED), row(1, 248), row(2, STATE_LOCKED), row(3, STATE_HOLDOVER_IN_SPEC))
        analyzer = HoldoverEntryTimeAnalyzer(config(), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "clock not locked before GNSS loss")

    def test_never_enters_holdover(self):
        """A clock that stays locked after GNSS loss fails"""
        rows = tuple(row(t, STATE_LOCKED) for t in range(6))
        analyzer = HoldoverEntryTimeAnalyzer(config(), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "clock did not enter holdover after GNSS loss")
        self.assertIsNone(analyzer.analysis['holdover_entry_time/s'])

    def test_entry_time_within_target(self):
        """A holdover entry within the KPI target passes"""
        rows = (
            row(0, STATE_LOCKED), row(1, STATE_LOCKED), row(2, STATE_LOCKED),
            row(3, STATE_LOCKED), row(4, STATE_LOCKED), row(5, STATE_HOLDOVER_IN_SPEC),
        )
        analyzer = HoldoverEntryTimeAnalyzer(config(max_entry_time=30), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['holdover_entry_time/s'], 3)
        self.assertEqual(analyzer.analysis['clock_class_after_entry'], STATE_HOLDOVER_IN_SPEC)

    def test_entry_time_exceeds_target(self):
        """A holdover entry exceeding the KPI target fails"""
        rows = (
            row(0, STATE_LOCKED), row(1, STATE_LOCKED), row(2, STATE_LOCKED),
            row(3, STATE_LOCKED), row(4, STATE_LOCKED), row(5, STATE_HOLDOVER_IN_SPEC),
        )
        analyzer = HoldoverEntryTimeAnalyzer(config(max_entry_time=2), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "holdover entry time exceeded target")
        self.assertEqual(analyzer.analysis['holdover_entry_time/s'], 3)


def cc_row(timestamp, clock_class):
    """Return a CLOCK_CLASS row with legal clockAccuracy/offsetScaledLogVariance for `clock_class`"""
    return CLOCK_CLASS(
        timestamp,
        clock_class,
        CLOCK_ACCURACY_FOR_CLOCK_CLASS[clock_class],
        OFFSET_SCALED_LOG_VARIANCE_FOR_CLOCK_CLASS[clock_class],
    )


class TestHoldoverClockClassAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverClockClassAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=2)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_data_before_gnss_loss(self):
        """No data preceding the GNSS-loss timestamp produces an error"""
        rows = (cc_row(2, STATE_LOCKED), cc_row(3, STATE_HOLDOVER_IN_SPEC))
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data before GNSS loss")

    def test_not_locked_before_gnss_loss(self):
        """A clock not locked immediately before GNSS loss produces an error"""
        rows = (cc_row(0, STATE_LOCKED), cc_row(1, STATE_FREERUN), cc_row(2, STATE_HOLDOVER_IN_SPEC))
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=2)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "clock not locked before GNSS loss")

    def test_no_data_after_gnss_loss(self):
        """No data at or after the GNSS-loss timestamp fails"""
        rows = tuple(cc_row(t, STATE_LOCKED) for t in range(5))
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "no data after GNSS loss")

    def test_never_reaches_freerun(self):
        """A clock that only ever reaches in-spec holdover fails"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_HOLDOVER_IN_SPEC), cc_row(3, STATE_HOLDOVER_IN_SPEC),
        )
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=1)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "clock did not reach freerun")
        self.assertIsNone(analyzer.analysis['freerun_entry_time/s'])

    def test_illegal_transition(self):
        """Skipping straight from locked to an out-of-spec holdover tier fails"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_HOLDOVER_OUT_OF_SPEC1), cc_row(3, STATE_FREERUN),
        )
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=1)
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "illegal state transition")

    def test_full_legal_progression_reaches_freerun(self):
        """A legal progression through holdover tiers to freerun passes"""
        rows = (
            cc_row(0, STATE_LOCKED), cc_row(1, STATE_LOCKED),
            cc_row(2, STATE_HOLDOVER_IN_SPEC),
            cc_row(3, STATE_HOLDOVER_OUT_OF_SPEC1),
            cc_row(4, STATE_HOLDOVER_OUT_OF_SPEC2),
            cc_row(5, STATE_HOLDOVER_OUT_OF_SPEC3),
            cc_row(6, STATE_FREERUN),
        )
        analyzer = HoldoverClockClassAnalyzer(Config(), gnss_loss_timestamp=1)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['freerun_entry_time/s'], 5)
        self.assertEqual(analyzer.analysis['total_transitions'], 5)


def te_config(max_time_error=1500, holdover_duration=100):
    """Return a `Config` for `HoldoverTimeErrorAnalyzer` under test.

    `holdover_duration=None` omits 'holdover-duration/s' entirely, matching
    an offset-based SUT's config.yaml (see HoldoverTimeErrorAnalyzer).
    """
    parameters = {'max-time-error/ns': max_time_error}
    if holdover_duration is not None:
        parameters['holdover-duration/s'] = holdover_duration
    return Config(parameters=parameters)


def dpll_row(timestamp, state, terror=0):
    return DPLL_ROW(timestamp, 0, state, terror)


class TestHoldoverTimeErrorAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverTimeErrorAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverTimeErrorAnalyzer(te_config(), gnss_loss_timestamp=2)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_duration_shorter_than_target(self):
        """Data not spanning the target holdover duration produces an error"""
        rows = tuple(dpll_row(t, DPLL_HOLDOVER) for t in range(10, 50, 10))
        analyzer = HoldoverTimeErrorAnalyzer(te_config(holdover_duration=100), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "test duration shorter than target holdover duration")

    def test_no_holdover_data_within_target(self):
        """A clock that never reports the holdover state produces an error"""
        rows = tuple(dpll_row(t, DPLL_LOCKED) for t in range(0, 120, 10))
        analyzer = HoldoverTimeErrorAnalyzer(te_config(holdover_duration=100), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data within target duration")

    def test_time_error_within_target(self):
        """A holdover time error within the KPI target passes"""
        rows = (
            dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100),
            dpll_row(60, DPLL_HOLDOVER, 500), dpll_row(110, DPLL_HOLDOVER, 1000),
        )
        analyzer = HoldoverTimeErrorAnalyzer(
            te_config(max_time_error=1500, holdover_duration=100), gnss_loss_timestamp=10
        )
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 1000)

    def test_time_error_exceeds_target(self):
        """A holdover time error exceeding the KPI target fails"""
        rows = (
            dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100),
            dpll_row(60, DPLL_HOLDOVER, -2000), dpll_row(110, DPLL_HOLDOVER, 1000),
        )
        analyzer = HoldoverTimeErrorAnalyzer(
            te_config(max_time_error=1500, holdover_duration=100), gnss_loss_timestamp=10
        )
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "holdover time error exceeded target")
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 2000)

    def test_offset_based_budget_needs_no_minimum_duration(self):
        """Omitting holdover-duration/s (an offset-based budget) gives a
        verdict from a short capture, rather than erroring"""
        rows = (dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100))
        analyzer = HoldoverTimeErrorAnalyzer(
            te_config(max_time_error=1500, holdover_duration=None), gnss_loss_timestamp=10
        )
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertIsNone(analyzer.analysis['holdover-duration/s'])
        self.assertEqual(analyzer.analysis['holdover_time_error/ns'], 100)

    def test_offset_based_budget_still_fails_on_excess_offset(self):
        """An offset-based budget still fails once the offset limit is exceeded"""
        rows = (dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 2000))
        analyzer = HoldoverTimeErrorAnalyzer(
            te_config(max_time_error=1500, holdover_duration=None), gnss_loss_timestamp=10
        )
        analyzer.collect(*rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "holdover time error exceeded target")

    def test_offset_based_budget_still_requires_holdover_data(self):
        """An offset-based budget still errors if the clock never holds over"""
        rows = tuple(dpll_row(t, DPLL_LOCKED) for t in range(0, 30, 10))
        analyzer = HoldoverTimeErrorAnalyzer(
            te_config(max_time_error=1500, holdover_duration=None), gnss_loss_timestamp=10
        )
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data within target duration")


class TestHoldoverPerformanceAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverPerformanceAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=2)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_holdover_data(self):
        """A clock that never reports the holdover state produces an error"""
        rows = tuple(dpll_row(t, DPLL_LOCKED) for t in range(0, 30, 10))
        analyzer = HoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data to report")

    def test_reports_metrics(self):
        """Holdover offset, duration and drift rate are reported, without a verdict"""
        rows = (
            dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100),
            dpll_row(60, DPLL_HOLDOVER, 500), dpll_row(110, DPLL_HOLDOVER, 1000),
        )
        analyzer = HoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['holdover_duration/s'], 100)
        self.assertFalse(analysis['holdover_recovered'])
        self.assertEqual(analysis['drift_rate/ns per s'], 9.0)
        self.assertEqual(analysis['offset']['min'], 100)
        self.assertEqual(analysis['offset']['max'], 1000)
        self.assertEqual(analysis['offset']['mean'], 533.333)
        self.assertEqual(analysis['offset']['stddev'], 450.925)
        self.assertEqual(analysis['offset']['variance'], 203333.333)

    def test_holdover_recovered_flag(self):
        """Exiting holdover before the observation window ends is reported"""
        rows = (
            dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100),
            dpll_row(60, DPLL_HOLDOVER, 500), dpll_row(120, DPLL_LOCKED, 0),
        )
        analyzer = HoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertTrue(analyzer.analysis['holdover_recovered'])

    def test_single_holdover_sample_has_no_drift_rate(self):
        """A single holdover sample reports offset but no drift rate"""
        rows = (dpll_row(0, DPLL_LOCKED, 0), dpll_row(10, DPLL_HOLDOVER, 100))
        analyzer = HoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(*rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.analysis['drift_rate/ns per s'])
        self.assertEqual(analyzer.analysis['holdover_duration/s'], 0)


def in_spec_config(max_in_spec_offset=100):
    """Return a `Config` for `HoldoverInSpecOffsetAnalyzer` under test"""
    return Config(parameters={'max-in-spec-offset/ns': max_in_spec_offset})


class TestHoldoverInSpecOffsetAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverInSpecOffsetAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverInSpecOffsetAnalyzer(in_spec_config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_in_spec_data(self):
        """No DPLL samples paired with an in-spec clock class produces an error"""
        pmc_rows = (cc_row(0, STATE_LOCKED),)
        dpll_rows = (dpll_row(5, DPLL_LOCKED, 50),)
        analyzer = HoldoverInSpecOffsetAnalyzer(in_spec_config())
        analyzer.collect(pmc_rows, dpll_rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no in-spec holdover data")

    def test_offset_within_target(self):
        """An in-spec holdover offset within the KPI target passes"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        dpll_rows = (dpll_row(5, DPLL_LOCKED, 50), dpll_row(15, DPLL_HOLDOVER, 80))
        analyzer = HoldoverInSpecOffsetAnalyzer(in_spec_config(max_in_spec_offset=100))
        analyzer.collect(pmc_rows, dpll_rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['in_spec_sample_count'], 1)
        self.assertEqual(analyzer.analysis['in_spec_offset']['max'], 80)

    def test_offset_exceeds_target(self):
        """An in-spec holdover offset exceeding the KPI target fails"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        dpll_rows = (dpll_row(5, DPLL_LOCKED, 50), dpll_row(15, DPLL_HOLDOVER, 150))
        analyzer = HoldoverInSpecOffsetAnalyzer(in_spec_config(max_in_spec_offset=100))
        analyzer.collect(pmc_rows, dpll_rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "in-spec holdover offset exceeded target")
        self.assertEqual(analyzer.analysis['in_spec_offset']['max'], 150)


def ptp4l_row(timestamp, terror, state='s0'):
    return PTP4L_ROW(timestamp, 'eth0', terror, state, 0, 12)


class TestExternalInSpecOffsetAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.ExternalInSpecOffsetAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = ExternalInSpecOffsetAnalyzer(in_spec_config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_in_spec_data(self):
        """No jumphost samples paired with an in-spec clock class produces an error"""
        pmc_rows = (cc_row(0, STATE_LOCKED),)
        ptp4l_rows = (ptp4l_row(5, 50),)
        analyzer = ExternalInSpecOffsetAnalyzer(in_spec_config())
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no in-spec holdover data")

    def test_offset_within_target(self):
        """An in-spec holdover offset within the KPI target passes"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        ptp4l_rows = (ptp4l_row(5, 50), ptp4l_row(15, 80))
        analyzer = ExternalInSpecOffsetAnalyzer(in_spec_config(max_in_spec_offset=100))
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis['in_spec_sample_count'], 1)
        self.assertEqual(analyzer.analysis['in_spec_offset']['max'], 80)

    def test_offset_exceeds_target(self):
        """An in-spec holdover offset exceeding the KPI target fails"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        ptp4l_rows = (ptp4l_row(5, 50), ptp4l_row(15, 150))
        analyzer = ExternalInSpecOffsetAnalyzer(in_spec_config(max_in_spec_offset=100))
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "in-spec holdover offset exceeded target")
        self.assertEqual(analyzer.analysis['in_spec_offset']['max'], 150)

    def test_field_order_not_swapped(self):
        """terror and state must not be swapped despite differing field order from dpll rows"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        # state is the string 's0', terror is the integer 80 - if collect()
        # mixed up field positions, this would either raise or treat 's0' as
        # the time error value.
        ptp4l_rows = (ptp4l_row(15, 80, state='s0'),)
        analyzer = ExternalInSpecOffsetAnalyzer(in_spec_config(max_in_spec_offset=100))
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.analysis['in_spec_offset']['max'], 80)


class TestExternalHoldoverPerformanceAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.ExternalHoldoverPerformanceAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = ExternalHoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=2)
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_holdover_data(self):
        """A clock that never reports a holdover clockClass produces an error"""
        pmc_rows = (cc_row(0, STATE_LOCKED),)
        ptp4l_rows = tuple(ptp4l_row(t, 0) for t in range(0, 30, 10))
        analyzer = ExternalHoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no holdover data to report")

    def test_reports_metrics(self):
        """Holdover offset, duration and drift rate are reported, without a verdict"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        ptp4l_rows = (
            ptp4l_row(0, 0), ptp4l_row(10, 100),
            ptp4l_row(60, 500), ptp4l_row(110, 1000),
        )
        analyzer = ExternalHoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['holdover_duration/s'], 100)
        self.assertFalse(analysis['holdover_recovered'])
        self.assertEqual(analysis['drift_rate/ns per s'], 9.0)
        self.assertEqual(analysis['offset']['min'], 100)
        self.assertEqual(analysis['offset']['max'], 1000)
        self.assertEqual(analysis['offset']['mean'], 533.333)
        self.assertEqual(analysis['offset']['stddev'], 450.925)
        self.assertEqual(analysis['offset']['variance'], 203333.333)

    def test_holdover_recovered_flag(self):
        """Exiting holdover before the observation window ends is reported"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC), cc_row(120, STATE_LOCKED))
        ptp4l_rows = (
            ptp4l_row(0, 0), ptp4l_row(10, 100),
            ptp4l_row(60, 500), ptp4l_row(120, 0),
        )
        analyzer = ExternalHoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertTrue(analyzer.result)
        self.assertTrue(analyzer.analysis['holdover_recovered'])

    def test_single_holdover_sample_has_no_drift_rate(self):
        """A single holdover sample reports offset but no drift rate"""
        pmc_rows = (cc_row(0, STATE_LOCKED), cc_row(10, STATE_HOLDOVER_IN_SPEC))
        ptp4l_rows = (ptp4l_row(0, 0), ptp4l_row(10, 100))
        analyzer = ExternalHoldoverPerformanceAnalyzer(Config(), gnss_loss_timestamp=10)
        analyzer.collect(pmc_rows, ptp4l_rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.analysis['drift_rate/ns per s'])
        self.assertEqual(analyzer.analysis['holdover_duration/s'], 0)


def conservatism_config(uncertainty=10, holdover_duration=5):
    """Return a `Config` for `HoldoverModelConservatismAnalyzer` under test.

    `holdover_duration=None` omits 'holdover-duration/s' entirely, matching
    an offset-based SUT's config.yaml (see HoldoverModelConservatismAnalyzer).
    """
    parameters = {'measurement-uncertainty/ns': uncertainty}
    if holdover_duration is not None:
        parameters['holdover-duration/s'] = holdover_duration
    return Config(parameters=parameters)


class TestHoldoverModelConservatismAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverModelConservatismAnalyzer"""

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverModelConservatismAnalyzer(conservatism_config(), fault_timestamp=0)
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A test window shorter than the target holdover duration errors"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(3))
        measured = tuple(ptp4l_row(t, 100) for t in range(3))
        analyzer = HoldoverModelConservatismAnalyzer(conservatism_config(holdover_duration=100), fault_timestamp=0)
        analyzer.collect(modelled, measured)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "test duration shorter than target holdover duration")

    def test_model_conservative_passes(self):
        """Measured time error within the modelled bound (plus uncertainty) passes"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(6))
        measured = tuple(ptp4l_row(t + 0.001, 95) for t in range(6))
        analyzer = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=5), fault_timestamp=0)
        analyzer.collect(modelled, measured)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)

    def test_model_not_conservative_fails(self):
        """A measured sample exceeding the modelled bound (plus uncertainty) fails"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(6))
        measured = [ptp4l_row(t + 0.001, 95) for t in range(6)]
        measured[3] = ptp4l_row(3.001, 500)
        analyzer = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=5), fault_timestamp=0)
        analyzer.collect(modelled, tuple(measured))
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "model not conservative: measured time error exceeded model")

    def test_uncertainty_widens_tolerance(self):
        """A larger measurement uncertainty tolerates a measured sample a stricter one would fail"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(6))
        measured = tuple(ptp4l_row(t + 0.001, 105) for t in range(6))
        strict = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=0, holdover_duration=5), fault_timestamp=0)
        strict.collect(modelled, measured)
        self.assertFalse(strict.result)

        lenient = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=5), fault_timestamp=0)
        lenient.collect(modelled, measured)
        self.assertTrue(lenient.result)

    def test_worst_case_margin_reported(self):
        """The smallest conservatism margin, and when it occurs, is reported"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(6))
        measured = [ptp4l_row(t + 0.001, 90) for t in range(6)]
        measured[2] = ptp4l_row(2.001, 99)
        analyzer = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=5), fault_timestamp=0)
        analyzer.collect(modelled, tuple(measured))
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.analysis['worst_case_margin/ns'], 11)
        self.assertEqual(analyzer.analysis['samples'], 6)
        self.assertEqual(analyzer.analysis['uncertainty/ns'], 10)

    def test_offset_based_budget_needs_no_minimum_duration(self):
        """Omitting holdover-duration/s (an offset-based budget) gives a
        verdict from a short capture, rather than erroring"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(3))
        measured = tuple(ptp4l_row(t + 0.001, 95) for t in range(3))
        analyzer = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=None), fault_timestamp=0)
        analyzer.collect(modelled, measured)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)

    def test_offset_based_budget_still_detects_non_conservative_model(self):
        """An offset-based budget still fails once the model is not conservative"""
        modelled = tuple(dpll_row(t, 4, terror=100) for t in range(3))
        measured = [ptp4l_row(t + 0.001, 95) for t in range(3)]
        measured[1] = ptp4l_row(1.001, 500)
        analyzer = HoldoverModelConservatismAnalyzer(
            conservatism_config(uncertainty=10, holdover_duration=None), fault_timestamp=0)
        analyzer.collect(modelled, tuple(measured))
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "model not conservative: measured time error exceeded model")


def mtie_config(transient=0, min_test_duration=10):
    """Return a `Config` for `HoldoverMTIEAnalyzer` under test"""
    return Config(parameters={
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


class TestHoldoverMTIEAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.holdover.HoldoverMTIEAnalyzer"""

    @staticmethod
    def _rows(count, rate_hz=16, terror=100, jitter=5):
        """Return `count` ptp4l rows at `rate_hz`, with small pseudo-random jitter"""
        import random
        rng = random.Random(1)
        return tuple(
            ptp4l_row(i / rate_hz, terror + rng.uniform(-jitter, jitter))
            for i in range(count)
        )

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = HoldoverMTIEAnalyzer(mtie_config(), fault_timestamp=0)
        analyzer.collect(())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration errors"""
        rows = self._rows(20)
        analyzer = HoldoverMTIEAnalyzer(mtie_config(min_test_duration=100), fault_timestamp=0)
        analyzer.collect(rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "short test duration")

    def test_rows_before_fault_excluded(self):
        """Rows preceding the fault timestamp don't count toward the test window"""
        rows = self._rows(2000)
        analyzer = HoldoverMTIEAnalyzer(mtie_config(), fault_timestamp=200)
        analyzer.collect(rows)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")

    def test_reports_mtie_baseline_without_verdict(self):
        """Sufficient post-fault data reports MTIE statistics, always as a baseline (no verdict)"""
        rows = self._rows(2000)
        analyzer = HoldoverMTIEAnalyzer(mtie_config(), fault_timestamp=0)
        analyzer.collect(rows)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertIn('mtie', analyzer.analysis)
        self.assertEqual(analyzer.analysis['mtie']['units'], 'ns')
        self.assertIn('fault_timestamp', analyzer.analysis)
