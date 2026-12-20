### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.ptp4l_delay_req"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.ptp4l_delay_req import (
    DelayReqParser,
)

from .test_parser import ParserTestBuilder


class TestDelayReqParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.ptp4l_delay_req.DelayReqParser"""
    constructor = DelayReqParser
    id_ = 'ptp4l/delay-req'
    elems = ('timestamp', 'interface', 'port', 'seq', 'requester')
    accept = (
        ('[1700000000.515544, "eno8403np1", 1, 48838, "7486e2fffff95b8a5-2"]',
         (Decimal('1700000000.515544'), 'eno8403np1', 1, 48838, '7486e2fffff95b8a5-2')),
        ('["1700000000.578058", "eno8403np1", 1, 48839, "7486e2fffff95b8a5-2"]',
         (Decimal('1700000000.578058'), 'eno8403np1', 1, 48839, '7486e2fffff95b8a5-2')),
    )
    reject = (
        'foo bar baz',
        '[1700000000.5, "eno8403np1"]',
        '[1700000000.5, "eno8403np1", "notanint", 1, "abc-1"]',
        '[1700000000.5, "eno8403np1", 1, "notanint", "abc-1"]',
    )
    discard = ()
    file = (
        '\n'.join((
            '[1700000000.0, "eno8403np1", 1, 1, "abc-2"]',
            '[1700000000.0625, "eno8403np1", 1, 2, "abc-2"]',
            '[1700000000.125, "eno8403np1", 1, 3, "abc-2"]',
        )),
        (
            (Decimal('1700000000.0'), 'eno8403np1', 1, 1, 'abc-2'),
            (Decimal('1700000000.0625'), 'eno8403np1', 1, 2, 'abc-2'),
            (Decimal('1700000000.125'), 'eno8403np1', 1, 3, 'abc-2'),
        ),
    )
