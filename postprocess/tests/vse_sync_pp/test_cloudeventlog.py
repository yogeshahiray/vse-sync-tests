### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.cloudeventlog"""

from unittest import TestCase

from vse_sync_pp.cloudeventlog import parse_cloud_event_proxy_log


def event_lines(
    publish_time_of_day, event_time,
    uuid='faa7a955-22b8-42d4-ac4a-8abad0bf3c0e',
    event_type='event.sync.ptp-status.ptp-clock-class-change',
):
    """Return lines reproducing a cloud-event-proxy 'Publishing event' log entry"""
    return (
        f"I1221 {publish_time_of_day}   10544 pubsub.go:189] Publishing event {uuid}: '{{\n"
        '  "specversion": "1.0",\n'
        f'  "id": "{uuid}",\n'
        '  "source": "/cluster/node/example/sync/ptp-status/clock-class",\n'
        f'  "type": "{event_type}",\n'
        f'  "time": "{event_time}",\n'
        '  "data": {"values": [{"value": "7"}]}\n'
        "}'\n"
    ).splitlines(keepends=True)


class TestParseCloudEventProxyLog(TestCase):
    """Test cases for vse_sync_pp.cloudeventlog.parse_cloud_event_proxy_log"""

    def test_parses_published_event(self):
        """A published event yields its occurrence time, type and publish latency"""
        lines = event_lines('20:43:53.457979', '2026-12-21T20:43:53.457548325Z')
        self.assertEqual(
            list(parse_cloud_event_proxy_log(lines)),
            [['2026-12-21T20:43:53.457548325Z', 'event.sync.ptp-status.ptp-clock-class-change', 430675]],
        )

    def test_ignores_unrelated_lines(self):
        """Lines that aren't a 'Publishing event' header are discarded"""
        lines = [
            'I1221 20:43:52.000000   10544 some_other.go:1] unrelated log line\n',
            '{"not": "an event header"}\n',
            '',
        ]
        self.assertEqual(list(parse_cloud_event_proxy_log(lines)), [])

    def test_handles_multiple_events(self):
        """Multiple published events are each parsed independently"""
        lines = (
            event_lines('20:43:53.457979', '2026-12-21T20:43:53.457548325Z', uuid='aaa')
            + event_lines(
                '20:43:53.458688', '2026-12-21T20:43:53.457567332Z', uuid='bbb',
                event_type='event.sync.sync-status.synchronization-state-change',
            )
        )
        results = list(parse_cloud_event_proxy_log(lines))
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0][1], 'event.sync.ptp-status.ptp-clock-class-change')
        self.assertEqual(results[1][1], 'event.sync.sync-status.synchronization-state-change')

    def test_unterminated_event_at_eof(self):
        """A truncated event body at end of file yields nothing, without error"""
        lines = event_lines('20:43:53.457979', '2026-12-21T20:43:53.457548325Z')[:-1]
        self.assertEqual(list(parse_cloud_event_proxy_log(lines)), [])

    def test_malformed_json_skipped(self):
        """An event body that isn't valid JSON is skipped"""
        lines = [
            "I1221 20:43:53.457979   10544 pubsub.go:189] Publishing event aaa: '{\n",
            '  not valid json\n',
            "}'\n",
        ]
        self.assertEqual(list(parse_cloud_event_proxy_log(lines)), [])
