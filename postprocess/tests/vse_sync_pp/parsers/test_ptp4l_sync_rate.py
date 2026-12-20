### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.ptp4l_sync_rate"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.ptp4l_sync_rate import (
    SyncRateParser,
)

from .test_parser import ParserTestBuilder


class TestSyncRateParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.ptp4l_sync_rate.SyncRateParser"""
    constructor = SyncRateParser
    id_ = 'ptp4l/sync-rate'
    elems = ('timestamp', 'interface', 'port', 'seq')
    accept = (
        ('[1700000000.515544, "enp108s0f0np0", 8, 48838]',
         (Decimal('1700000000.515544'), 'enp108s0f0np0', 8, 48838)),
        ('["1700000000.578058", "enp110s0f1np1", 17, 48835]',
         (Decimal('1700000000.578058'), 'enp110s0f1np1', 17, 48835)),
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
            '[1700000000.0625, "enp108s0f0np0", 8, 2]',
            '[1700000000.125, "enp108s0f0np0", 8, 3]',
        )),
        (
            (Decimal('1700000000.0'), 'enp108s0f0np0', 8, 1),
            (Decimal('1700000000.0625'), 'enp108s0f0np0', 8, 2),
            (Decimal('1700000000.125'), 'enp108s0f0np0', 8, 3),
        ),
    )
