### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.cloudevent"""

from unittest import TestCase
from decimal import Decimal
from io import StringIO

from vse_sync_pp.parsers.cloudevent import EventLatencyParser


class TestEventLatencyParser(TestCase):
    """Test cases for vse_sync_pp.parsers.cloudevent.EventLatencyParser

    This parser is only ever fed canonical data produced by
    vse_sync_pp.cloudeventlog, so (unlike CSV-line parsers) it has no
    parse_line behaviour to test - only make_parsed/canonical.
    """

    def test_id(self):
        self.assertEqual(EventLatencyParser.id_, 'cloudevent/publish-latency')

    def test_elems(self):
        elems = EventLatencyParser.elems
        self.assertEqual(elems, ('timestamp', 'event_type', 'latency_ns'))
        self.assertIn('timestamp', elems)
        self.assertIn(EventLatencyParser.y_name, elems)

    def test_make_parsed(self):
        parser = EventLatencyParser()
        parsed = parser.make_parsed(
            ['2026-12-21T20:43:53.457548325Z', 'event.sync.ptp-status.ptp-clock-class-change', 430675]
        )
        self.assertEqual(parsed.event_type, 'event.sync.ptp-status.ptp-clock-class-change')
        self.assertEqual(parsed.latency_ns, Decimal(430675))
        with self.assertRaises(ValueError):
            parser.make_parsed(['2026-12-21T20:43:53.457548325Z', 'event.sync.ptp-status.ptp-clock-class-change'])

    def test_canonical(self):
        parser = EventLatencyParser()
        fid = StringIO(
            '\n'.join((
                '["2026-12-21T20:43:53.457548325Z", "event.sync.ptp-status.ptp-clock-class-change", 430675]',
                '["2026-12-21T20:43:53.457567332Z", "event.sync.sync-status.synchronization-state-change", 500]',
            ))
        )
        parsed = list(parser.canonical(fid))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].event_type, 'event.sync.ptp-status.ptp-clock-class-change')
        self.assertEqual(parsed[0].latency_ns, Decimal(430675))
        self.assertEqual(parsed[1].latency_ns, Decimal(500))
