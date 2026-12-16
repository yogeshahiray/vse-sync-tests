### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.phc2sys"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.phc2sys import (
    TimeErrorParser,
)

from .test_parser import ParserTestBuilder


class TestTimeErrorParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.phc2sys.TimeErrorParser"""
    constructor = TimeErrorParser
    id_ = 'phc2sys/time-error'
    elems = ('timestamp', 'terror', 'state', 'delay', 'cnt')
    accept = (
        ('phc2sys[681011.839]: [ptp4l.0.config] '
         'CLOCK_REALTIME phc offset         8 s2 freq   +6339 delay    502',
         (Decimal('681011.839'), 8, 's2', 502, 1),),
        ('phc2sys[847916.839]: '
         'CLOCK_REALTIME phc offset          4 s2 freq      +639 delay    102',
         (Decimal('847916.839'), 4, 's2', 102, 1),),
        ('phc2sys[681011.839]: [ptp4l.0.config] '
         'CLOCK_REALTIME phc offset         8 s2 freq   -6339 delay    502',
         (Decimal('681011.839'), 8, 's2', 502, 1),),
        ('phc2sys[681012.839]: [ptp4l.1.config] '
         'CLOCK_REALTIME phc offset         8 s2 freq   -6339 delay    502',
         (Decimal('681012.839'), 8, 's2', 502, 1),),
        ('phc2sys[847916.839]: '
         'CLOCK_REALTIME phc offset          4 s2 freq      -639 delay    102',
         (Decimal('847916.839'), 4, 's2', 102, 1),),
        # 'logReduce: enhanced' summary lines carry no state of their own:
        # with no preceding state line seen, state is unknown (fail-safe).
        # 'cnt' carries the number of real samples aggregated into the summary.
        ('phc2sys[1797374528.168]: [ptp4l.0.config:6] '
         'phc offset summary: cnt=480, min=-156462, max=101266, avg=-11.02, SD=24511.10',
         (Decimal('1797374528.168'), -156462, 'unknown', 0, 480),),
        ('phc2sys[1797377514.326]: [ptp4l.0.config:6] '
         'phc offset summary: cnt=480, min=-9, max=13, avg=0.00, SD=4.15',
         (Decimal('1797377514.326'), 13, 'unknown', 0, 480),),
    )
    reject = ()
    discard = (
        'foo bar baz',
        'I1215 23:31:25.036390   23809 stats.go:76] state updated for phc2sys =s2',
    )
    file = (
        '\n'.join((
            'foo',
            'phc2sys[847914.839]: [ptp4l.0.config] '
            'CLOCK_REALTIME phc offset          1 s2 freq      +639 delay    102',
            'bar',
            'phc2sys[847915.839]: [ptp4l.0.config] '
            'CLOCK_REALTIME phc offset          0 s2 freq      +639 delay    102',
            'baz',
            'phc2sys[847916.839]: '
            'CLOCK_REALTIME phc offset          4 s2 freq      -639 delay    102',
        )),
        (
            (Decimal('847914.839'), 1, 's2', 102, 1),
            (Decimal('847915.839'), 0, 's2', 102, 1),
            (Decimal('847916.839'), 4, 's2', 102, 1),
        ),
    )


class TestTimeErrorParserSummaryState(TestCase):
    """Test cases for state tracking across 'logReduce: enhanced' summary lines"""

    def test_summary_state_from_preceding_state_line(self):
        """A summary line inherits the most recently seen daemon state line"""
        parser = TimeErrorParser()
        lines = iter((
            'I1215 23:31:25.036390   23809 stats.go:76] state updated for phc2sys =s2',
            'phc2sys[1797377514.326]: [ptp4l.0.config:6] '
            'phc offset summary: cnt=480, min=-9, max=13, avg=0.00, SD=4.15',
        ))
        parsed = list(parser.parse(lines))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].state, 's2')

    def test_summary_state_updates_across_lines(self):
        """A later state line changes the state attached to subsequent summaries"""
        parser = TimeErrorParser()
        lines = iter((
            'I1215 23:31:25.036390   23809 stats.go:76] state updated for phc2sys =s2',
            'phc2sys[1797377514.326]: [ptp4l.0.config:6] '
            'phc offset summary: cnt=480, min=-9, max=13, avg=0.00, SD=4.15',
            'I1215 23:32:00.000000   23809 stats.go:76] state updated for phc2sys =s0',
            'phc2sys[1797377544.367]: [ptp4l.0.config:6] '
            'phc offset summary: cnt=480, min=-13, max=15, avg=0.01, SD=4.91',
        ))
        parsed = list(parser.parse(lines))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].state, 's2')
        self.assertEqual(parsed[1].state, 's0')
