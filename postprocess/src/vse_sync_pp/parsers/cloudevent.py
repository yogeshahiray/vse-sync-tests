### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse cloud-event-proxy publish-latency samples"""

from collections import namedtuple

from .parser import (Parser, parse_timestamp, parse_decimal)


class EventLatencyParser(Parser):
    """Parse cloud-event-proxy publish latency samples"""
    id_ = 'cloudevent/publish-latency'
    elems = ('timestamp', 'event_type', 'latency_ns')
    y_name = 'latency_ns'
    parsed = namedtuple('Parsed', elems)

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_timestamp(elems[0])
        event_type = str(elems[1])
        latency_ns = parse_decimal(elems[2])
        return self.parsed(timestamp, event_type, latency_ns)
