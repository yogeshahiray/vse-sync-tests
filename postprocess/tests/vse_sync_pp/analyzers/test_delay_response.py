### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.delay_response"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.delay_response import DelayResponseAnalyzer

Row = namedtuple('Row', ('timestamp', 'interface', 'port', 'seq', 'requester'))


def config(min_requests=3, duration_min=3):
    """Return a `Config` for `DelayResponseAnalyzer` under test"""
    return Config(requirements=None, parameters={
        'min-test-duration/s': duration_min,
        'min-requests': min_requests,
    })


def row(timestamp, seq, requester='abc-2', interface='eth0', port=1):
    """Return a `Row` for `timestamp`/`seq`/`requester`"""
    return Row(Decimal(timestamp), interface, port, seq, requester)


class TestDelayResponseAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.delay_response.DelayResponseAnalyzer"""

    def test_no_data(self):
        """No Delay_Req observed produces 'no data'"""
        analyzer = DelayResponseAnalyzer(config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration fails"""
        reqs = tuple(row(t, t) for t in range(5))
        resps = tuple(row(t, t) for t in range(5))
        analyzer = DelayResponseAnalyzer(config(duration_min=100))
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_insufficient_samples(self):
        """Fewer requests than the configured minimum fails"""
        reqs = tuple(row(t, t) for t in range(2))
        resps = tuple(row(t, t) for t in range(2))
        analyzer = DelayResponseAnalyzer(config(min_requests=5, duration_min=1))
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "insufficient samples")

    def test_every_request_answered(self):
        """Every Delay_Req matched by a Delay_Resp (same requester and seq) passes"""
        reqs = tuple(row(t, t) for t in range(5))
        resps = tuple(row(t + 0.0001, t) for t in range(5))
        analyzer = DelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis, {
            'requesters': ['abc-2'],
            'requests': 5,
            'responses': 5,
            'unanswered': 0,
        })

    def test_unanswered_request_fails(self):
        """A Delay_Req with no matching Delay_Resp fails"""
        reqs = tuple(row(t, t) for t in range(5))
        # seq 3 never answered
        resps = tuple(row(t + 0.0001, t) for t in range(5) if t != 3)
        analyzer = DelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "1 of 5 Delay_Req unanswered (from: abc-2)")
        self.assertEqual(analyzer.analysis['unanswered'], 1)

    def test_response_with_mismatched_requester_does_not_count(self):
        """A response matching the seq but not the requester does not count"""
        reqs = tuple(row(t, t, requester='abc-2') for t in range(5))
        # seq 0's "response" shares its seq but comes from a different requester
        resps = (row(0.0001, 0, requester='xyz-9'),) + \
            tuple(row(t + 0.0001, t, requester='abc-2') for t in range(1, 5))
        analyzer = DelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "1 of 5 Delay_Req unanswered (from: abc-2)")

    def test_responses_from_multiple_requesters(self):
        """Requests and responses from more than one requester are each matched independently"""
        reqs = tuple(row(t, t, requester='abc-2') for t in range(4)) + \
            tuple(row(t, t, requester='xyz-9') for t in range(4))
        resps = tuple(row(t + 0.0001, t, requester='abc-2') for t in range(4)) + \
            tuple(row(t + 0.0001, t, requester='xyz-9') for t in range(4))
        analyzer = DelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertTrue(analyzer.result)
        self.assertEqual(analyzer.analysis['requesters'], ['abc-2', 'xyz-9'])
        self.assertEqual(analyzer.analysis['requests'], 8)
