### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.ptp4l_delay_resp"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.ptp4l_delay_resp import (
    DelayRespParser,
)

from .test_parser import ParserTestBuilder


class TestDelayRespParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.ptp4l_delay_resp.DelayRespParser"""
    constructor = DelayRespParser
    id_ = 'ptp4l/delay-resp'
    elems = ('timestamp', 'interface', 'port', 'seq', 'requester')
    accept = (
        ('[1700000000.515644, "eno8403np1", 1, 48838, "7486e2fffff95b8a5-2"]',
         (Decimal('1700000000.515644'), 'eno8403np1', 1, 48838, '7486e2fffff95b8a5-2')),
        ('["1700000000.578158", "eno8403np1", 1, 48839, "7486e2fffff95b8a5-2"]',
         (Decimal('1700000000.578158'), 'eno8403np1', 1, 48839, '7486e2fffff95b8a5-2')),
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
            '[1700000000.0001, "eno8403np1", 1, 1, "abc-2"]',
            '[1700000000.0626, "eno8403np1", 1, 2, "abc-2"]',
            '[1700000000.1251, "eno8403np1", 1, 3, "abc-2"]',
        )),
        (
            (Decimal('1700000000.0001'), 'eno8403np1', 1, 1, 'abc-2'),
            (Decimal('1700000000.0626'), 'eno8403np1', 1, 2, 'abc-2'),
            (Decimal('1700000000.1251'), 'eno8403np1', 1, 3, 'abc-2'),
        ),
    )
