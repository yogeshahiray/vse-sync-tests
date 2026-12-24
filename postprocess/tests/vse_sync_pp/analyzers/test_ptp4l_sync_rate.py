### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.ptp4l_sync_rate"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.ptp4l_sync_rate import SyncRateAnalyzer, ExternalSyncRateAnalyzer

from .test_analyzer import AnalyzerTestBuilder

SYNC = namedtuple('SYNC', ('timestamp', 'interface', 'port', 'seq'))

DEFAULT_PARAMS = {
    'expected-interval/s': 0.0625,
    'tolerance/%': 10,
    'min-test-duration/s': 0.1,
    'max-outliers': 0,
}


class TestSyncRateAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l_sync_rate.SyncRateAnalyzer"""
    constructor = SyncRateAnalyzer
    id_ = 'ptp4l/sync-rate'
    parser = 'ptp4l/sync-rate'
    expect = (
        {
            'requirements': None,
            'parameters': DEFAULT_PARAMS,
            'rows': (),
            'result': 'error',
            'reason': 'no data',
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': DEFAULT_PARAMS,
            'rows': (
                SYNC(Decimal('0'), 'eth0', 1, 1),
                SYNC(Decimal('0.0625'), 'eth0', 1, 2),
                SYNC(Decimal('0.125'), 'eth0', 1, 3),
                SYNC(Decimal('0.1875'), 'eth0', 1, 4),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal('0'),
            'duration': 0.1875,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.062, 'max': 0.062,
                        'range': 0.0, 'mean': 0.062, 'stddev': 0.0, 'variance': 0.0,
                    },
                },
                'outliers': {'eth0': 0},
            },
        },
        {
            # a second interface with a Sync interval exceeding tolerance fails the test
            'requirements': None,
            'parameters': DEFAULT_PARAMS,
            'rows': (
                SYNC(Decimal('0'), 'eth0', 1, 1),
                SYNC(Decimal('0.0625'), 'eth0', 1, 2),
                SYNC(Decimal('0.125'), 'eth0', 1, 3),
                SYNC(Decimal('0'), 'eth1', 2, 1),
                SYNC(Decimal('0.0625'), 'eth1', 2, 2),
                SYNC(Decimal('0.3'), 'eth1', 2, 3),
            ),
            'result': False,
            'reason': 'Sync interval out of tolerance on: eth1',
            'timestamp': Decimal('0'),
            'duration': 0.3,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0', 'eth1'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.062, 'max': 0.062,
                        'range': 0.0, 'mean': 0.062, 'stddev': 0.0, 'variance': 0.0,
                    },
                    'eth1': {
                        'units': 's', 'min': 0.062, 'max': 0.237,
                        'range': 0.175, 'mean': 0.15, 'stddev': 0.124, 'variance': 0.015,
                    },
                },
                'outliers': {'eth0': 0, 'eth1': 1},
            },
        },
        {
            # overall test duration below min-test-duration fails, even with a good interval
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10,
                'min-test-duration/s': 1,
                'max-outliers': 0,
            },
            'rows': (
                SYNC(Decimal('0'), 'eth0', 1, 1),
                SYNC(Decimal('0.0625'), 'eth0', 1, 2),
                SYNC(Decimal('0.125'), 'eth0', 1, 3),
            ),
            'result': False,
            'reason': 'short test duration',
            'timestamp': Decimal('0'),
            'duration': 0.125,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.062, 'max': 0.062,
                        'range': 0.0, 'mean': 0.062, 'stddev': 0.0, 'variance': 0.0,
                    },
                },
                'outliers': {'eth0': 0},
            },
        },
        {
            # an interface with fewer than 2 samples cannot have its interval checked
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10,
                'min-test-duration/s': 0.01,
                'max-outliers': 0,
            },
            'rows': (
                SYNC(Decimal('0'), 'eth0', 1, 1),
                SYNC(Decimal('0.0625'), 'eth0', 1, 2),
                SYNC(Decimal('0.125'), 'eth0', 1, 3),
                SYNC(Decimal('0'), 'eth1', 2, 1),
            ),
            'result': False,
            'reason': 'Sync interval out of tolerance on: eth1 (insufficient samples)',
            'timestamp': Decimal('0'),
            'duration': 0.125,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0', 'eth1'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.062, 'max': 0.062,
                        'range': 0.0, 'mean': 0.062, 'stddev': 0.0, 'variance': 0.0,
                    },
                    'eth1': {},
                },
                'outliers': {'eth0': 0, 'eth1': 0},
            },
        },
        {
            # a lone out-of-tolerance interval within max-outliers is tolerated
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10,
                'min-test-duration/s': 0.1,
                'max-outliers': 1,
            },
            'rows': (
                SYNC(Decimal('0'), 'eth1', 2, 1),
                SYNC(Decimal('0.0625'), 'eth1', 2, 2),
                SYNC(Decimal('0.3'), 'eth1', 2, 3),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal('0'),
            'duration': 0.3,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 1,
                'interfaces': ['eth1'],
                'interval': {
                    'eth1': {
                        'units': 's', 'min': 0.062, 'max': 0.237,
                        'range': 0.175, 'mean': 0.15, 'stddev': 0.124, 'variance': 0.015,
                    },
                },
                'outliers': {'eth1': 1},
            },
        },
        {
            # a second out-of-tolerance interval beyond max-outliers still fails
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10,
                'min-test-duration/s': 0.1,
                'max-outliers': 1,
            },
            'rows': (
                SYNC(Decimal('0'), 'eth1', 2, 1),
                SYNC(Decimal('0.0625'), 'eth1', 2, 2),
                SYNC(Decimal('0.3'), 'eth1', 2, 3),
                SYNC(Decimal('0.3625'), 'eth1', 2, 4),
                SYNC(Decimal('0.6'), 'eth1', 2, 5),
            ),
            'result': False,
            'reason': 'Sync interval out of tolerance on: eth1',
            'timestamp': Decimal('0'),
            'duration': 0.6,
            'analysis': {
                'expected-interval/s': 0.0625,
                'tolerance/%': 10.0,
                'max-outliers': 1,
                'interfaces': ['eth1'],
                'interval': {
                    'eth1': {
                        'units': 's', 'min': 0.062, 'max': 0.237,
                        'range': 0.175, 'mean': 0.15, 'stddev': 0.101, 'variance': 0.01,
                    },
                },
                'outliers': {'eth1': 2},
            },
        },
    )


class TestExternalSyncRateAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l_sync_rate.ExternalSyncRateAnalyzer

    Identical logic to SyncRateAnalyzer - it only ever reads 'timestamp' and
    'interface' off the collected rows - so the same expectations apply
    regardless of which stream's rows are fed in.
    """
    constructor = ExternalSyncRateAnalyzer
    id_ = 'ptp4l/external-sync-rate'
    parser = 'ptp4l/time-error'
    expect = TestSyncRateAnalyzer.expect
