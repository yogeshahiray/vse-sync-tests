### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse PTP Announce message capture data"""

import json
from collections import namedtuple
from decimal import Decimal

from .parser import (Parser, parse_decimal)


class AnnounceRateParser(Parser):
    """Parse PTP Announce message transmissions captured from the wire.

    Each sample is one observed Announce message, as captured on a PTP
    master port by the SyncRate collector (collection_tools), identifying
    the interface and port the message was sent from and the PTP sequence
    ID of the message, alongside the capture timestamp.
    """
    id_ = 'ptp4l/announce-rate'
    elems = ('timestamp', 'interface', 'port', 'seq')
    y_name = 'seq'
    parsed = namedtuple('Parsed', elems)

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_decimal(elems[0])
        interface = str(elems[1])
        port = int(elems[2])
        seq = int(elems[3])
        return self.parsed(timestamp, interface, port, seq)

    def parse_line(self, line):
        return self.make_parsed(json.loads(line, parse_float=Decimal))
