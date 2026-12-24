### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.tcpdump_delay_req"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.tcpdump_delay_req import DelayReqCaptureParser

from .test_parser import ParserTestBuilder


class TestDelayReqCaptureParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.tcpdump_delay_req.DelayReqCaptureParser"""
    constructor = DelayReqCaptureParser
    id_ = 'tcpdump/delay-req'
    elems = ('timestamp', 'interface')
    accept = (
        (
            "1798084701.934765 PTPv18",
            (Decimal('1798084701.934765'), 'delay_req'),
        ),
        (
            "1798084701.951658 length 44",
            (Decimal('1798084701.951658'), 'delay_req'),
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
            '1798084701.934765 PTPv18',
            '1798084702.070194 PTPv18',
            '1798084702.076522 PTPv18',
        )),
        (
            (Decimal('1798084701.934765'), 'delay_req'),
            (Decimal('1798084702.070194'), 'delay_req'),
            (Decimal('1798084702.076522'), 'delay_req'),
        ),
    )
