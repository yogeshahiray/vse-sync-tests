### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.ptp4l_announce_rate"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.ptp4l_announce_rate import (
    AnnounceRateParser,
)

from .test_parser import ParserTestBuilder


class TestAnnounceRateParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.ptp4l_announce_rate.AnnounceRateParser"""
    constructor = AnnounceRateParser
    id_ = 'ptp4l/announce-rate'
    elems = ('timestamp', 'interface', 'port', 'seq')
    accept = (
        ('[1700000000.515544, "enp108s0f0np0", 8, 4883]',
         (Decimal('1700000000.515544'), 'enp108s0f0np0', 8, 4883)),
        ('["1700000000.578058", "enp110s0f1np1", 17, 4884]',
         (Decimal('1700000000.578058'), 'enp110s0f1np1', 17, 4884)),
    )
    reject = (
        'foo bar baz',
        '[1700000000.5, "enp108s0f0np0"]',
        '[1700000000.5, "enp108s0f0np0", "notanint", 1]',
        '[1700000000.5, "enp108s0f0np0", 8, "notanint"]',
    )
    discard = ()
    file = (
        '\n'.join((
            '[1700000000.0, "enp108s0f0np0", 8, 1]',
            '[1700000000.125, "enp108s0f0np0", 8, 2]',
            '[1700000000.25, "enp108s0f0np0", 8, 3]',
        )),
        (
            (Decimal('1700000000.0'), 'enp108s0f0np0', 8, 1),
            (Decimal('1700000000.125'), 'enp108s0f0np0', 8, 2),
            (Decimal('1700000000.25'), 'enp108s0f0np0', 8, 3),
        ),
    )
