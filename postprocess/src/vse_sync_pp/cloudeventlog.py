### SPDX-License-Identifier: GPL-2.0-or-later

"""Convert cloud-event-proxy log messages to canonical publish-latency data."""

import json
import re
import sys
from argparse import ArgumentParser
from decimal import Decimal

from .common import (
    open_input,
    print_loj,
)
from .parsers.parser import parse_timestamp_abs


# cloud-event-proxy logs each published CloudEvent as a klog line followed by
# the event's pretty-printed JSON body, for example:
#
# I1221 20:43:53.457979   10544 pubsub.go:189] Publishing event <uuid>: '{
#   "id": "...",
#   "time": "2026-12-21T20:43:53.457548325Z",
#   ...
# }'
#
# klog's line-prefix timestamp omits the year, so the event's own JSON "time"
# field (which does carry a full date) is used to disambiguate it - both
# timestamps are assumed to fall on the same calendar day.
PUBLISH_LINE_REGEXP = re.compile(
    r"^I\d{4}\s(\d{2}:\d{2}:\d{2}\.\d+)\s+\d+\s+pubsub\.go:\d+\]\s"
    r"Publishing event\s[0-9a-fA-F-]+:\s'\{\s*$"
)
CLOSING_LINE = "}'"


def _published_timestamp(time_of_day, event_time):
    """Return the ISO 8601 timestamp for klog `time_of_day`, dated the same
    calendar day as `event_time` (an ISO 8601 event timestamp)."""
    date = event_time.split('T', 1)[0]
    return f'{date}T{time_of_day}Z'


def parse_cloud_event_proxy_log(fid):
    """Yield canonical (timestamp, event_type, latency_ns) for each event
    published in `fid`.

    `timestamp` is the event's own occurrence time (its JSON 'time' field).
    `latency_ns` is the delay between that occurrence time and the klog line
    reporting the event was published - i.e. how long cloud-event-proxy took
    to publish the event once the underlying change occurred.
    """
    lines = iter(fid)
    for line in lines:
        matched = PUBLISH_LINE_REGEXP.match(line)
        if matched is None:
            continue
        time_of_day = matched.group(1)

        body = ['{']
        for body_line in lines:
            if body_line.rstrip('\n') == CLOSING_LINE:
                body.append('}')
                break
            body.append(body_line)
        else:
            break # unterminated event body at end of file

        try:
            event = json.loads(''.join(body))
        except ValueError:
            continue

        event_time = event.get('time')
        event_type = event.get('type')
        if event_time is None or event_type is None:
            continue

        occurred = parse_timestamp_abs(event_time)
        published = parse_timestamp_abs(_published_timestamp(time_of_day, event_time))
        if occurred is None or published is None:
            continue

        latency_ns = int((published - occurred) * Decimal(1_000_000_000))
        yield [event_time, event_type, latency_ns]


def main():
    """Convert cloud-event-proxy log messages to canonical publish-latency data.

    Parse published-event messages from the cloud-event-proxy logs in input
    and for each print the canonical 'cloudevent/publish-latency' data as JSON.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument(
        'input',
        help="input file, or '-' to read from stdin",
    )
    args = aparser.parse_args()

    with open_input(args.input) as fid:
        for data in parse_cloud_event_proxy_log(fid):
            # Python exits with error code 1 on EPIPE
            if not print_loj(data):
                sys.exit(1)


if __name__ == '__main__':
    main()
