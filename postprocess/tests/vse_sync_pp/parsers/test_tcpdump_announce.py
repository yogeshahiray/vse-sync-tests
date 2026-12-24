### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.tcpdump_announce"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.tcpdump_announce import AnnounceCaptureParser

from .test_parser import ParserTestBuilder


class TestAnnounceCaptureParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.tcpdump_announce.AnnounceCaptureParser"""
    constructor = AnnounceCaptureParser
    id_ = 'tcpdump/announce-rate'
    elems = ('timestamp', 'interface')
    accept = (
        (
            "1798083848.991875 PTPv2, v1 compat : no, msg type : announce msg, length : 64, "
            "domain : 24, ...",
            (Decimal('1798083848.991875'), 'announce'),
        ),
        (
            "1798083849.116916 PTPv2, v1 compat : no, msg type : announce msg",
            (Decimal('1798083849.116916'), 'announce'),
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
            '1798083848.991875 PTPv2, msg type : announce msg',
            '1798083849.116916 PTPv2, msg type : announce msg',
            '1798083849.241975 PTPv2, msg type : announce msg',
        )),
        (
            (Decimal('1798083848.991875'), 'announce'),
            (Decimal('1798083849.116916'), 'announce'),
            (Decimal('1798083849.241975'), 'announce'),
        ),
    )
