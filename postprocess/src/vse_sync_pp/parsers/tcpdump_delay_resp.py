### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse PTP Delay_Resp message arrivals captured via tcpdump"""

import re
from collections import namedtuple

from .parser import (Parser, parse_decimal)


class DelayRespCaptureParser(Parser):
    """Parse PTP Delay_Resp message arrivals captured by `tcpdump` on a
    jumphost.

    Each sample is one observed Delay_Resp message, captured directly off
    the wire on a jumphost interface wired to a SUT downstream port. The
    BPF filter used to invoke `tcpdump` (matching PTP messageType 0x09)
    already narrows the capture to Delay_Resp messages only, so every
    surviving line is one Delay_Resp message - only its leading timestamp
    (from `tcpdump -tt`) is needed. There is only ever one monitored port
    per capture file, so no interface identification is parsed out of the
    line itself.
    """
    id_ = 'tcpdump/delay-resp'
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
            return self.make_parsed((matched.group('timestamp'), 'delay_resp'))
        return None
