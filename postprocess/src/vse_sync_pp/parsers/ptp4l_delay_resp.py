### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse PTP Delay_Resp message capture data"""

import json
from collections import namedtuple
from decimal import Decimal

from .parser import (Parser, parse_decimal)


class DelayRespParser(Parser):
    """Parse PTP Delay_Resp messages captured from the wire.

    Each sample is one observed Delay_Resp message, as captured on a PTP
    master port by the SyncRate collector (collection_tools), identifying
    the interface and port the message was sent from, the PTP sequence ID
    of the message, the requesting client's PortIdentity ("requester", read
    from the message's requestingPortIdentity field, which echoes the
    originating Delay_Req's sourcePortIdentity), alongside the capture
    timestamp.
    """
    id_ = 'ptp4l/delay-resp'
    elems = ('timestamp', 'interface', 'port', 'seq', 'requester')
    y_name = 'seq'
    parsed = namedtuple('Parsed', elems)

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_decimal(elems[0])
        interface = str(elems[1])
        port = int(elems[2])
        seq = int(elems[3])
        requester = str(elems[4])
        return self.parsed(timestamp, interface, port, seq, requester)

    def parse_line(self, line):
        return self.make_parsed(json.loads(line, parse_float=Decimal))
