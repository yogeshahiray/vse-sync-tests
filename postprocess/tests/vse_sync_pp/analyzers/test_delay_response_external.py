### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.delay_response.ExternalDelayResponseAnalyzer"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.delay_response import ExternalDelayResponseAnalyzer

Row = namedtuple('Row', ('timestamp', 'interface'))


def config(min_requests=3, duration_min=3):
    """Return a `Config` for `ExternalDelayResponseAnalyzer` under test"""
    return Config(requirements=None, parameters={
        'min-test-duration/s': duration_min,
        'min-requests': min_requests,
    })


def row(timestamp, interface='delay_req'):
    """Return a `Row` for `timestamp`"""
    return Row(Decimal(timestamp), interface)


class TestExternalDelayResponseAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.delay_response.ExternalDelayResponseAnalyzer"""

    def test_no_data(self):
        """No Delay_Req observed produces 'no data'"""
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A test window shorter than the minimum duration fails"""
        reqs = tuple(row(t) for t in range(5))
        resps = tuple(row(t + 0.0001) for t in range(5))
        analyzer = ExternalDelayResponseAnalyzer(config(duration_min=100))
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_insufficient_samples(self):
        """Fewer requests than the configured minimum fails"""
        reqs = tuple(row(t) for t in range(2))
        resps = tuple(row(t + 0.0001) for t in range(2))
        analyzer = ExternalDelayResponseAnalyzer(config(min_requests=5, duration_min=1))
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "insufficient samples")

    def test_every_request_answered(self):
        """Every Delay_Req matched by a Delay_Resp in its window passes"""
        reqs = tuple(row(t) for t in range(5))
        resps = tuple(row(t + 0.0001) for t in range(5))
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis, {
            'requests': 5,
            'responses': 5,
            'unanswered': 0,
            'trailing-excluded': 0,
        })

    def test_unanswered_request_fails(self):
        """A Delay_Req with no Delay_Resp in its window fails"""
        reqs = tuple(row(t) for t in range(5))
        # no response in [3, 4)
        resps = tuple(row(t + 0.0001) for t in range(5) if t != 3)
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "1 of 5 Delay_Req unanswered")
        self.assertEqual(analyzer.analysis['unanswered'], 1)

    def test_response_outside_window_does_not_count(self):
        """A response arriving after the next request's window starts does not count"""
        reqs = tuple(row(t) for t in range(5))
        # response for t=3 arrives late, after the t=4 request already started
        resps = tuple(row(t + 0.0001) for t in range(3)) + (row(4.5),) + (row(4.9),)
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "1 of 5 Delay_Req unanswered")

    def test_trailing_requests_without_time_to_respond_are_not_unanswered(self):
        """Requests issued after the last captured response are excluded
        from the unanswered count: the capture window simply ended before
        their response could be captured, which is not a real failure"""
        reqs = tuple(row(t) for t in range(7))
        # no response captured past t=4: requests at t=5,6 are trailing
        resps = tuple(row(t + 0.0001) for t in range(5))
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(analyzer.analysis, {
            'requests': 7,
            'responses': 5,
            'unanswered': 0,
            'trailing-excluded': 2,
        })

    def test_trailing_requests_do_not_mask_a_real_unanswered_request(self):
        """A genuinely unanswered request before the capture window's end
        still fails, even alongside later trailing requests"""
        reqs = tuple(row(t) for t in range(7))
        # no response in [3, 4); t=5,6 are trailing
        resps = tuple(row(t + 0.0001) for t in range(5) if t != 3)
        analyzer = ExternalDelayResponseAnalyzer(config())
        analyzer.collect(reqs, resps)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "1 of 7 Delay_Req unanswered")
        self.assertEqual(analyzer.analysis['unanswered'], 1)
        self.assertEqual(analyzer.analysis['trailing-excluded'], 2)
