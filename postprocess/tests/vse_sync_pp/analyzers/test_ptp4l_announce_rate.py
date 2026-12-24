### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.ptp4l_announce_rate"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.ptp4l_announce_rate import AnnounceRateAnalyzer, ExternalAnnounceRateAnalyzer

from .test_analyzer import AnalyzerTestBuilder

ANNOUNCE = namedtuple('ANNOUNCE', ('timestamp', 'interface', 'port', 'seq'))

DEFAULT_PARAMS = {
    'expected-interval/s': 0.125,
    'tolerance/%': 10,
    'min-test-duration/s': 0.1,
    'max-outliers': 0,
}


class TestAnnounceRateAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l_announce_rate.AnnounceRateAnalyzer"""
    constructor = AnnounceRateAnalyzer
    id_ = 'ptp4l/announce-rate'
    parser = 'ptp4l/announce-rate'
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
                ANNOUNCE(Decimal('0'), 'eth0', 1, 1),
                ANNOUNCE(Decimal('0.125'), 'eth0', 1, 2),
                ANNOUNCE(Decimal('0.25'), 'eth0', 1, 3),
                ANNOUNCE(Decimal('0.375'), 'eth0', 1, 4),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal('0'),
            'duration': 0.375,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.125, 'max': 0.125,
                        'range': 0.0, 'mean': 0.125, 'stddev': 0.0, 'variance': 0.0,
                    },
                },
                'outliers': {'eth0': 0},
            },
        },
        {
            # a second interface with an Announce interval exceeding tolerance fails the test
            'requirements': None,
            'parameters': DEFAULT_PARAMS,
            'rows': (
                ANNOUNCE(Decimal('0'), 'eth0', 1, 1),
                ANNOUNCE(Decimal('0.125'), 'eth0', 1, 2),
                ANNOUNCE(Decimal('0.25'), 'eth0', 1, 3),
                ANNOUNCE(Decimal('0'), 'eth1', 2, 1),
                ANNOUNCE(Decimal('0.125'), 'eth1', 2, 2),
                ANNOUNCE(Decimal('0.6'), 'eth1', 2, 3),
            ),
            'result': False,
            'reason': 'Announce interval out of tolerance on: eth1',
            'timestamp': Decimal('0'),
            'duration': 0.6,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0', 'eth1'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.125, 'max': 0.125,
                        'range': 0.0, 'mean': 0.125, 'stddev': 0.0, 'variance': 0.0,
                    },
                    'eth1': {
                        'units': 's', 'min': 0.125, 'max': 0.475,
                        'range': 0.35, 'mean': 0.3, 'stddev': 0.247, 'variance': 0.061,
                    },
                },
                'outliers': {'eth0': 0, 'eth1': 1},
            },
        },
        {
            # overall test duration below min-test-duration fails, even with a good interval
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10,
                'min-test-duration/s': 1,
                'max-outliers': 0,
            },
            'rows': (
                ANNOUNCE(Decimal('0'), 'eth0', 1, 1),
                ANNOUNCE(Decimal('0.125'), 'eth0', 1, 2),
                ANNOUNCE(Decimal('0.25'), 'eth0', 1, 3),
            ),
            'result': False,
            'reason': 'short test duration',
            'timestamp': Decimal('0'),
            'duration': 0.25,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.125, 'max': 0.125,
                        'range': 0.0, 'mean': 0.125, 'stddev': 0.0, 'variance': 0.0,
                    },
                },
                'outliers': {'eth0': 0},
            },
        },
        {
            # an interface with fewer than 2 samples cannot have its interval checked
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10,
                'min-test-duration/s': 0.01,
                'max-outliers': 0,
            },
            'rows': (
                ANNOUNCE(Decimal('0'), 'eth0', 1, 1),
                ANNOUNCE(Decimal('0.125'), 'eth0', 1, 2),
                ANNOUNCE(Decimal('0.25'), 'eth0', 1, 3),
                ANNOUNCE(Decimal('0'), 'eth1', 2, 1),
            ),
            'result': False,
            'reason': 'Announce interval out of tolerance on: eth1 (insufficient samples)',
            'timestamp': Decimal('0'),
            'duration': 0.25,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 0,
                'interfaces': ['eth0', 'eth1'],
                'interval': {
                    'eth0': {
                        'units': 's', 'min': 0.125, 'max': 0.125,
                        'range': 0.0, 'mean': 0.125, 'stddev': 0.0, 'variance': 0.0,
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
                'expected-interval/s': 0.125,
                'tolerance/%': 10,
                'min-test-duration/s': 0.1,
                'max-outliers': 1,
            },
            'rows': (
                ANNOUNCE(Decimal('0'), 'eth1', 2, 1),
                ANNOUNCE(Decimal('0.125'), 'eth1', 2, 2),
                ANNOUNCE(Decimal('0.6'), 'eth1', 2, 3),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal('0'),
            'duration': 0.6,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 1,
                'interfaces': ['eth1'],
                'interval': {
                    'eth1': {
                        'units': 's', 'min': 0.125, 'max': 0.475,
                        'range': 0.35, 'mean': 0.3, 'stddev': 0.247, 'variance': 0.061,
                    },
                },
                'outliers': {'eth1': 1},
            },
        },
        {
            # a second out-of-tolerance interval beyond max-outliers still fails
            'requirements': None,
            'parameters': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10,
                'min-test-duration/s': 0.1,
                'max-outliers': 1,
            },
            'rows': (
                ANNOUNCE(Decimal('0'), 'eth1', 2, 1),
                ANNOUNCE(Decimal('0.125'), 'eth1', 2, 2),
                ANNOUNCE(Decimal('0.6'), 'eth1', 2, 3),
                ANNOUNCE(Decimal('0.725'), 'eth1', 2, 4),
                ANNOUNCE(Decimal('1.2'), 'eth1', 2, 5),
            ),
            'result': False,
            'reason': 'Announce interval out of tolerance on: eth1',
            'timestamp': Decimal('0'),
            'duration': 1.2,
            'analysis': {
                'expected-interval/s': 0.125,
                'tolerance/%': 10.0,
                'max-outliers': 1,
                'interfaces': ['eth1'],
                'interval': {
                    'eth1': {
                        'units': 's', 'min': 0.125, 'max': 0.475,
                        'range': 0.35, 'mean': 0.3, 'stddev': 0.202, 'variance': 0.041,
                    },
                },
                'outliers': {'eth1': 2},
            },
        },
    )


class TestExternalAnnounceRateAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l_announce_rate.ExternalAnnounceRateAnalyzer

    Identical logic to AnnounceRateAnalyzer - it only ever reads 'timestamp'
    and 'interface' off the collected rows - so the same expectations apply
    regardless of which stream's rows are fed in.
    """
    constructor = ExternalAnnounceRateAnalyzer
    id_ = 'ptp4l/external-announce-rate'
    parser = 'tcpdump/announce-rate'
    expect = TestAnnounceRateAnalyzer.expect
