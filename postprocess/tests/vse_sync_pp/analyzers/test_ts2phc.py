### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.ts2phc"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal
import math

from vse_sync_pp.analyzers.ts2phc import (
    TimeErrorAnalyzer,
    OffsetToGnssAnalyzer,
    TimeDeviationAnalyzer,
    MaxTimeIntervalErrorAnalyzer,
    UpdateRateAnalyzer,
)

from .test_analyzer import AnalyzerTestBuilder

TERR = namedtuple('TERR', ('timestamp', 'terror', 'state'))


class TestTimeErrorAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ts2phc.TimeErrorAnalyzer"""
    constructor = TimeErrorAnalyzer
    id_ = 'ts2phc/time-error'
    parser = 'ts2phc/time-error'
    expect = (
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 6,
                'min-test-duration/s': 1,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                # state s1 causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 10,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                # terror of 10 is unacceptable
                TERR(Decimal(3), 10, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "unacceptable time error",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 10,
                    'range': 10,
                    'mean': 2,
                    'stddev': round(math.sqrt(20), 3),
                    'variance': 20.0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                # oops, window too short
            ),
            'result': False,
            'reason': "short test duration",
            'timestamp': Decimal(1),
            'duration': Decimal(3),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                # oops, missing sample
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "short test samples",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                # oops, missing sample
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
            ),
            'result': False,
            'reason': "missing test samples",
            'timestamp': Decimal(1),
            'duration': Decimal(5),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
    )


class TestOffsetToGnssAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ts2phc.OffsetToGnssAnalyzer"""
    constructor = OffsetToGnssAnalyzer
    id_ = 'ts2phc/offset-to-gnss'
    parser = 'ts2phc/time-error'
    expect = (
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                # state s1 causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                # terror of 100 is unacceptable (exclusive upper bound)
                TERR(Decimal(3), 100, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': False,
            'reason': "unacceptable time error",
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': 0,
                    'max': 100,
                    'range': 100,
                    'mean': 20,
                    'stddev': round(math.sqrt(2000), 3),
                    'variance': 2000.0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-time-error/ns': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 99, 's2'),
                TERR(Decimal(2), -99, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(4),
            'analysis': {
                'terror': {
                    'units': 'ns',
                    'min': -99,
                    'max': 99,
                    'range': 198,
                    'mean': 0,
                    'stddev': round(math.sqrt(99**2 * 2 / 4), 3),
                    'variance': round(99**2 * 2 / 4, 3),
                },
            },
        },
    )


class TestMaxTimeIntervalErrorAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ts2phc.MaxTimeIntervalErrorAnalyzer"""
    constructor = MaxTimeIntervalErrorAnalyzer
    id_ = 'ts2phc/mtie'
    parser = 'ts2phc/time-error'
    expect = (
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 6,
                'min-test-duration/s': 1,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 11,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                # state s1 causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(11),
            'analysis': {
                'mtie': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 15,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                # oops, window too short
            ),
            'result': False,
            'reason': "short test duration",
            'timestamp': Decimal(1),
            'duration': Decimal(11),
            'analysis': {
                'mtie': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 12,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                # oops, missing sample
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                TERR(Decimal(13), 0, 's2'),
            ),
            'result': False,
            'reason': "short test samples",
            'timestamp': Decimal(1),
            'duration': Decimal(12),
            'analysis': {
                'mtie': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'maximum-time-interval-error-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 11,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            # minimum to compute valid MTIE
            'duration': Decimal(11),
            'analysis': {
                'mtie': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
    )


class TestUpdateRateAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ts2phc.UpdateRateAnalyzer"""
    constructor = UpdateRateAnalyzer
    id_ = 'ts2phc/update-rate'
    parser = 'ts2phc/time-error'
    expect = (
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'min-test-duration/s': 4,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
            ),
            'result': False,
            'reason': "insufficient samples",
            'timestamp': Decimal(0),
            'duration': Decimal(0),
            'analysis': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'interval': {},
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                # oops, window too short
            ),
            'result': False,
            'reason': "short test duration",
            'timestamp': Decimal(0),
            'duration': Decimal(2),
            'analysis': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'interval': {
                    'units': 's',
                    'min': 1,
                    'max': 1,
                    'range': 0,
                    'mean': 1,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                # oops, gap exceeds the configured maximum
                TERR(Decimal('2.5'), 0, 's2'),
                TERR(Decimal('3.5'), 0, 's2'),
                TERR(Decimal('4.5'), 0, 's2'),
            ),
            'result': False,
            'reason': "offset update interval exceeded 1.0s",
            'timestamp': Decimal(0),
            'duration': Decimal('4.5'),
            'analysis': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'interval': {
                    'units': 's',
                    'min': 1.0,
                    'max': 1.5,
                    'range': 0.5,
                    'mean': 1.125,
                    'stddev': 0.25,
                    'variance': 0.062,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(0),
            'duration': Decimal(4),
            'analysis': {
                'max-update-interval/s': 1,
                'tolerance/%': 0,
                'interval': {
                    'units': 's',
                    'min': 1,
                    'max': 1,
                    'range': 0,
                    'mean': 1,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {
                'max-update-interval/s': 1,
                'tolerance/%': 10,
                'min-test-duration/s': 4,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                # small jitter beyond 1s, absorbed by the 10% tolerance
                TERR(Decimal('2.05'), 0, 's2'),
                TERR(Decimal('3.05'), 0, 's2'),
                TERR(Decimal('4.05'), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(0),
            'duration': 4.05,
            'analysis': {
                'max-update-interval/s': 1,
                'tolerance/%': 10,
                'interval': {
                    'units': 's',
                    'min': 1.0,
                    'max': 1.05,
                    'range': 0.05,
                    'mean': 1.012,
                    'stddev': 0.025,
                    'variance': 0.001,
                },
            },
        },
    )


class TestTimeDeviationAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ts2phc.TimeDeviationAnalyzer"""
    constructor = TimeDeviationAnalyzer
    id_ = 'ts2phc/time-deviation'
    parser = 'ts2phc/time-error'
    expect = (
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 6,
                'min-test-duration/s': 1,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
            ),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 19,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                # state s1 causes failure
                TERR(Decimal(1), 0, 's1'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                TERR(Decimal(13), 0, 's2'),
                TERR(Decimal(14), 0, 's2'),
                TERR(Decimal(15), 0, 's2'),
                TERR(Decimal(16), 0, 's2'),
                TERR(Decimal(17), 0, 's2'),
                TERR(Decimal(18), 0, 's2'),
                TERR(Decimal(19), 0, 's2'),
                TERR(Decimal(20), 0, 's2'),
            ),
            'result': False,
            'reason': "loss of lock",
            'timestamp': Decimal(1),
            'duration': Decimal(19),
            'analysis': {
                'tdev': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 25,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                TERR(Decimal(13), 0, 's2'),
                TERR(Decimal(14), 0, 's2'),
                TERR(Decimal(15), 0, 's2'),
                TERR(Decimal(16), 0, 's2'),
                TERR(Decimal(17), 0, 's2'),
                TERR(Decimal(18), 0, 's2'),
                TERR(Decimal(19), 0, 's2'),
                TERR(Decimal(20), 0, 's2'),
                # oops, window too short
            ),
            'result': False,
            'reason': "short test duration",
            'timestamp': Decimal(1),
            'duration': Decimal(19),
            'analysis': {
                'tdev': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 1,
                'min-test-duration/s': 20,
            },
            'rows': (
                TERR(Decimal(0), 0, 's2'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                # oops, missing sample
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                TERR(Decimal(13), 0, 's2'),
                TERR(Decimal(14), 0, 's2'),
                TERR(Decimal(15), 0, 's2'),
                TERR(Decimal(16), 0, 's2'),
                TERR(Decimal(17), 0, 's2'),
                TERR(Decimal(18), 0, 's2'),
                TERR(Decimal(19), 0, 's2'),
                TERR(Decimal(20), 0, 's2'),
                TERR(Decimal(21), 0, 's2'),
            ),
            'result': False,
            'reason': "short test samples",
            'timestamp': Decimal(1),
            'duration': Decimal(20),
            'analysis': {
                'tdev': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
        {
            'requirements': 'G.8272/PRTC-A',
            'parameters': {
                'time-deviation-limit/%': 100,
                'transient-period/s': 1,
                # minimum to compute valid TDEV
                'min-test-duration/s': 19,
            },
            'rows': (
                TERR(Decimal(0), 0, 's1'),
                TERR(Decimal(1), 0, 's2'),
                TERR(Decimal(2), 0, 's2'),
                TERR(Decimal(3), 0, 's2'),
                TERR(Decimal(4), 0, 's2'),
                TERR(Decimal(5), 0, 's2'),
                TERR(Decimal(6), 0, 's2'),
                TERR(Decimal(7), 0, 's2'),
                TERR(Decimal(8), 0, 's2'),
                TERR(Decimal(9), 0, 's2'),
                TERR(Decimal(10), 0, 's2'),
                TERR(Decimal(11), 0, 's2'),
                TERR(Decimal(12), 0, 's2'),
                TERR(Decimal(13), 0, 's2'),
                TERR(Decimal(14), 0, 's2'),
                TERR(Decimal(15), 0, 's2'),
                TERR(Decimal(16), 0, 's2'),
                TERR(Decimal(17), 0, 's2'),
                TERR(Decimal(18), 0, 's2'),
                TERR(Decimal(19), 0, 's2'),
                TERR(Decimal(20), 0, 's2'),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': Decimal(19),
            'analysis': {
                'tdev': {
                    'units': 'ns',
                    'min': 0,
                    'max': 0,
                    'range': 0,
                    'mean': 0,
                    'stddev': 0,
                    'variance': 0,
                },
            },
        },
    )
