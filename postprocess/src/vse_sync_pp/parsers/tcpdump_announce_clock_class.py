### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse PTP clockClass samples captured via tcpdump"""

import re
from collections import namedtuple

from .parser import (Parser, parse_timestamp)


class AnnounceClockClassParser(Parser):
    """Parse clockClass samples from `tcpdump` Announce captures on a jumphost.

    Each sample is the grandmaster clockClass one downstream Announce
    message carries, captured directly off the wire on a jumphost interface
    wired to a SUT downstream port (see cmd/e2e.sh
    capture_downstream_time_error) - i.e. exactly what a downstream peer
    would see, rather than the SUT's own view of itself. The BPF filter
    used to invoke `tcpdump` (matching PTP messageType 0x0B) narrows the
    capture to Announce messages only; `tcpdump -vv` decodes the Announce
    body's grandmaster clockClass/clockAccuracy/offsetScaledLogVariance so
    they can be parsed out of each line, alongside its leading timestamp
    (from `tcpdump -tt`: the jumphost's own wall clock, which stays
    GNSS-synchronized throughout the run - unlike the free-running monitor
    instances' CLOCK_MONOTONIC timestamps, no epoch offset is needed).

    Rows are shaped identically to `pmc.ClockClassParser`'s - the
    clockAccuracy/offsetScaledLogVariance fields are normalized back to
    pmc's `0x`-prefixed hexadecimal form, since tcpdump prints them as
    decimal - so analyzers can consume either capture method's output
    unchanged.
    """
    id_ = 'tcpdump/announce-clock-class'
    elems = ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance')
    y_name = 'clock_class'
    parsed = namedtuple('Parsed', elems)

    _regexp = re.compile(
        r'^(?P<timestamp>\d+\.\d+)\s+PTPv2, .*'
        r'msg type : announce msg, .*'
        r'gm clock class : (?P<clock_class>\d+), '
        r'gm clock accuracy : (?P<clock_accuracy>\d+), '
        r'gm clock variance : (?P<oslv>\d+)'
    )

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_timestamp(elems[0])
        clock_class = int(elems[1])
        clock_accuracy = str(elems[2]).rstrip()
        offset_scaled_log_variance = str(elems[3]).rstrip()
        return self.parsed(timestamp, clock_class, clock_accuracy, offset_scaled_log_variance)

    def parse_line(self, line):
        matched = self._regexp.match(line)
        if matched:
            return self.make_parsed((
                matched.group('timestamp'),
                matched.group('clock_class'),
                '0x{:x}'.format(int(matched.group('clock_accuracy'))),
                '0x{:x}'.format(int(matched.group('oslv'))),
            ))
        return None
