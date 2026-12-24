### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse PTP Announce message arrivals captured via tcpdump"""

import re
from collections import namedtuple

from .parser import (Parser, parse_decimal)


class AnnounceCaptureParser(Parser):
    """Parse PTP Announce message arrivals captured by `tcpdump` on a jumphost.

    Each sample is one observed Announce message, captured directly off the
    wire on a jumphost interface wired to a SUT downstream port. The BPF
    filter used to invoke `tcpdump` (matching PTP messageType 0x0B) already
    narrows the capture to Announce messages only, so every surviving line
    is one Announce message - only its leading timestamp (from `tcpdump
    -tt`) is needed. There is only ever one monitored port per capture
    file, so no interface identification is parsed out of the line itself.
    """
    id_ = 'tcpdump/announce-rate'
    elems = ('timestamp', 'interface')
    y_name = 'interface'
    parsed = namedtuple('Parsed', elems)

    _regexp = re.compile(r'^(?P<timestamp>\d+\.\d+)\s')

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_decimal(elems[0])
        interface = str(elems[1])
        return self.parsed(timestamp, interface)

    def parse_line(self, line):
        matched = self._regexp.match(line)
        if matched:
            return self.make_parsed((matched.group('timestamp'), 'announce'))
        return None
