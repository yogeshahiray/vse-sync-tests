### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.tcpdump_delay_resp"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.tcpdump_delay_resp import DelayRespCaptureParser

from .test_parser import ParserTestBuilder


class TestDelayRespCaptureParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.tcpdump_delay_resp.DelayRespCaptureParser"""
    constructor = DelayRespCaptureParser
    id_ = 'tcpdump/delay-resp'
    elems = ('timestamp', 'interface')
    accept = (
        (
            "1798084701.940012 PTPv2, v1 compat : no, msg type : delay resp msg, "
            "seq id : 2, ...",
            (Decimal('1798084701.940012'), 'delay_resp'),
        ),
        (
            "1798084701.957103 PTPv2, msg type : delay resp msg",
            (Decimal('1798084701.957103'), 'delay_resp'),
        ),
    )
    reject = ()
    discard = (
        'foo bar baz',
        'tcpdump: verbose output suppressed, use -v[v]... for full protocol decode',
        'listening on eno2np1, link-type EN10MB (Ethernet), snapshot length 262144 bytes',
        '41 packets captured',
    )
    file = (
        '\n'.join((
            '1798084701.940012 PTPv2, msg type : delay resp msg',
            '1798084702.075194 PTPv2, msg type : delay resp msg',
            '1798084702.081522 PTPv2, msg type : delay resp msg',
        )),
        (
            (Decimal('1798084701.940012'), 'delay_resp'),
            (Decimal('1798084702.075194'), 'delay_resp'),
            (Decimal('1798084702.081522'), 'delay_resp'),
        ),
    )
