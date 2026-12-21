### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.parsers.ptp4l_cpu"""

from unittest import TestCase
from decimal import Decimal

from vse_sync_pp.parsers.ptp4l_cpu import (
    CpuUsageParser,
)

from .test_parser import ParserTestBuilder


class TestCpuUsageParser(TestCase, metaclass=ParserTestBuilder):
    """Test cases for vse_sync_pp.parsers.ptp4l_cpu.TestCpuUsageParser"""
    constructor = CpuUsageParser
    id_ = 'ptp4l/cpu-usage'
    elems = ('timestamp', 'pid', 'utime', 'stime')
    accept = (
        ('681011.839,12345,258,3289',
         (Decimal('681011.839'), 12345, 258, 3289),),
        ('2023-06-16T17:01:11.131Z,12345,500,6000',
         (Decimal('1686934871.131'), 12345, 500, 6000),),
        ('2023-06-16T17:01:11.131282-00:00,12345,0,0',
         (Decimal('1686934871.131282'), 12345, 0, 0),),
    )
    reject = (
        'foo bar baz quux',
        'quux,12345,258,3289',
        '681011.839,quux,258,3289',
        '681011.839,12345,quux,3289',
        '681011.839,12345,258,quux',
        '2023-06-16T17:01:00,123+00:00,12345,258,3289',
    )
    discard = ()
    file = (
        '\n'.join((
            '847914.839,12345,258,3289',
            '847915.839,12345,268,3309',
            '847916.839,12345,278,3329',
        )),
        (
            (Decimal('847914.839'), 12345, 258, 3289),
            (Decimal('847915.839'), 12345, 268, 3309),
            (Decimal('847916.839'), 12345, 278, 3329),
        ),
    )
