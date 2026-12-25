### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.rearrangement_transient"""

from decimal import Decimal
from unittest import TestCase

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.rearrangement_transient import RearrangementTransientAnalyzer


def rearrangement_config(max_time_error=30):
    """Return a `Config` for `RearrangementTransientAnalyzer` under test"""
    return Config(parameters={'max-time-error/ns': max_time_error})


def _output_rows(terrors, rate_hz=1, start=0):
    """Return 6-field ptp4l time-error rows, as if from an externally
    captured downstream port, from a sequence of `terrors`"""
    return tuple(
        (Decimal(start + i) / rate_hz, 'eth0', terror, 's0', 0, 12)
        for (i, terror) in enumerate(terrors)
    )


def _upstream_rows(states, rate_hz=1, start=0):
    """Return 6-field ptp4l time-error rows, as if from the SUT's own
    upstream-facing port, from a sequence of servo `states`"""
    return tuple(
        (Decimal(start + i) / rate_hz, 'master', 0, state, 0, 12)
        for (i, state) in enumerate(states)
    )


def _master_rows(*clock_ids_at):
    """Return SelectedMasterParser-shaped rows from (timestamp, clock_id) pairs"""
    return tuple((Decimal(ts), clock_id) for (ts, clock_id) in clock_ids_at)


class TestRearrangementTransientAnalyzer(TestCase):
    """Test cases for
    vse_sync_pp.analyzers.rearrangement_transient.RearrangementTransientAnalyzer"""

    def test_no_data(self):
        """No collected output data is an error"""
        analyzer = RearrangementTransientAnalyzer(rearrangement_config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_no_rearrangement_event(self):
        """Output data with no selected-master event is an error - there is
        no stimulus to baseline around"""
        analyzer = RearrangementTransientAnalyzer(rearrangement_config())
        analyzer.collect(_output_rows([1] * 50), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no rearrangement event observed")

    def test_baseline_reports_excursion_and_settling(self):
        """A single rearrangement event reports its excursion and the time
        taken to settle back within, and remain within, the configured
        limit - and this is a successful baseline, not a pass/fail verdict"""
        terrors = [5] * 10 + [200, 150, 80, 40, 10] + [5] * 10
        analyzer = RearrangementTransientAnalyzer(rearrangement_config(max_time_error=30))
        analyzer.collect(_output_rows(terrors), _master_rows((10, 'aaaaaa.fffe.111111')))
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        events = analyzer.analysis['events']
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['clock_id'], 'aaaaaa.fffe.111111')
        self.assertEqual(event['excursion/ns'], 200)
        # settles (stays <= 30) from index 13 (terror=40 is still over,
        # index 14 terror=10 is the first to stay within for the rest)
        self.assertEqual(event['settling_time/s'], 4)
        self.assertEqual(event['settling_limit/ns'], 30)

    def test_never_settling_is_reported_not_failed(self):
        """An excursion that never resettles within the capture is still a
        successful baseline (None settling time), not a failure - this
        requirement has no mask to assert against"""
        terrors = [5] * 5 + [500] * 10
        analyzer = RearrangementTransientAnalyzer(rearrangement_config(max_time_error=30))
        analyzer.collect(_output_rows(terrors), _master_rows((5, 'aaaaaa.fffe.111111')))
        self.assertTrue(analyzer.result)
        event = analyzer.analysis['events'][0]
        self.assertEqual(event['excursion/ns'], 500)
        self.assertIsNone(event['settling_time/s'])

    def test_multiple_events_each_reported(self):
        """Every selected-master event is baselined, not just the first -
        relock after a holdover/port-failover stimulus fires this same
        event even when the clock id is unchanged"""
        terrors = [5] * 50
        analyzer = RearrangementTransientAnalyzer(rearrangement_config())
        analyzer.collect(
            _output_rows(terrors),
            _master_rows((5, 'aaaaaa.fffe.111111'), (30, 'aaaaaa.fffe.111111')),
        )
        self.assertTrue(analyzer.result)
        events = analyzer.analysis['events']
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]['clock_id'], 'aaaaaa.fffe.111111')
        self.assertEqual(events[1]['clock_id'], 'aaaaaa.fffe.111111')
        self.assertNotEqual(events[0]['timestamp'], events[1]['timestamp'])

    def test_state_timeline_reported_from_upstream(self):
        """The SUT's own upstream-facing servo states observed after the
        event are reported as a timeline, in order of first occurrence"""
        analyzer = RearrangementTransientAnalyzer(rearrangement_config())
        analyzer.collect(
            _output_rows([5] * 20),
            _master_rows((10, 'aaaaaa.fffe.111111')),
            upstream_rows=_upstream_rows(
                ['s2'] * 10 + ['s1', 's1', 's2'] + ['s2'] * 7
            ),
        )
        timeline = analyzer.analysis['events'][0]['state_timeline']
        self.assertEqual([t['state'] for t in timeline], ['s1', 's2'])

    def test_no_upstream_rows_reports_empty_timeline(self):
        """Without an upstream capture, the state timeline is simply empty,
        not an error - it is optional context"""
        analyzer = RearrangementTransientAnalyzer(rearrangement_config())
        analyzer.collect(_output_rows([5] * 20), _master_rows((10, 'aaaaaa.fffe.111111')))
        self.assertEqual(analyzer.analysis['events'][0]['state_timeline'], [])
