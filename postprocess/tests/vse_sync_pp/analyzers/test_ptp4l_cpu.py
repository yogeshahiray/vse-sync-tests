### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.ptp4l_cpu"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.ptp4l_cpu import CpuUsageAnalyzer

from .test_analyzer import AnalyzerTestBuilder

CPU_SAMPLE = namedtuple('CPU_SAMPLE', ('timestamp', 'pid', 'utime', 'stime'))

BASE_PARAMETERS = {
    'max-cpu/millicpu': 20,
    'min-interval/s': 1,
    'transient-period/s': 0,
    'min-test-duration/s': 1,
}


class TestCpuUsageAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.ptp4l_cpu.CpuUsageAnalyzer"""
    constructor = CpuUsageAnalyzer
    id_ = 'ptp4l/cpu-usage'
    parser = 'ptp4l/cpu-usage'
    expect = (
        {
            'requirements': None,
            'parameters': BASE_PARAMETERS,
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            # a single sample cannot yield a CPU usage interval
            'requirements': None,
            'parameters': BASE_PARAMETERS,
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 100, 200),
            ),
            'result': False,
            'reason': "short test duration",
            'timestamp': Decimal(0),
            'duration': 0.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {},
            },
        },
        {
            # 1 tick/s of CPU usage == 10 millicpu, under the 20 millicpu target
            'requirements': None,
            'parameters': BASE_PARAMETERS,
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 100, 200),
                CPU_SAMPLE(Decimal(1), 1, 101, 200),
                CPU_SAMPLE(Decimal(2), 1, 102, 200),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(0),
            'duration': 2.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {
                    'units': 'millicpu',
                    'min': 10.0,
                    'max': 10.0,
                    'range': 0.0,
                    'mean': 10.0,
                    'stddev': 0.0,
                    'variance': 0.0,
                },
            },
        },
        {
            # second interval spikes to 3 ticks/s == 30 millicpu, over target
            'requirements': None,
            'parameters': BASE_PARAMETERS,
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 100, 200),
                CPU_SAMPLE(Decimal(1), 1, 101, 200),
                CPU_SAMPLE(Decimal(2), 1, 104, 200),
            ),
            'result': False,
            'reason': "unacceptable CPU usage",
            'timestamp': Decimal(0),
            'duration': 2.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {
                    'units': 'millicpu',
                    'min': 10.0,
                    'max': 30.0,
                    'range': 20.0,
                    'mean': 20.0,
                    'stddev': 14.142,
                    'variance': 200.0,
                },
            },
        },
        {
            # a pid change (ptp4l restart) makes the only interval unusable
            'requirements': None,
            'parameters': BASE_PARAMETERS,
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 100, 200),
                CPU_SAMPLE(Decimal(1), 2, 50, 60),
            ),
            'result': "error",
            'reason': "no data",
            'timestamp': Decimal(0),
            'duration': 1.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {},
            },
        },
        {
            # samples within the transient period are ignored - the leading
            # spike interval would otherwise fail the test
            'requirements': None,
            'parameters': {
                'max-cpu/millicpu': 20,
                'min-interval/s': 1,
                'transient-period/s': 1,
                'min-test-duration/s': 1,
            },
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 100, 200),
                CPU_SAMPLE(Decimal(1), 1, 150, 200),
                CPU_SAMPLE(Decimal(2), 1, 151, 200),
                CPU_SAMPLE(Decimal(3), 1, 152, 200),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(1),
            'duration': 2.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {
                    'units': 'millicpu',
                    'min': 10.0,
                    'max': 10.0,
                    'range': 0.0,
                    'mean': 10.0,
                    'stddev': 0.0,
                    'variance': 0.0,
                },
            },
        },
        {
            # a lone 3-tick second among steady 1-tick seconds looks like a
            # 30 millicpu spike at a 1s window, over the 20 millicpu target
            'requirements': None,
            'parameters': {
                'max-cpu/millicpu': 20,
                'min-interval/s': 1,
                'transient-period/s': 0,
                'min-test-duration/s': 1,
            },
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 1000, 0),
                CPU_SAMPLE(Decimal(1), 1, 1003, 0),
                CPU_SAMPLE(Decimal(2), 1, 1004, 0),
                CPU_SAMPLE(Decimal(3), 1, 1005, 0),
                CPU_SAMPLE(Decimal(4), 1, 1006, 0),
                CPU_SAMPLE(Decimal(5), 1, 1007, 0),
                CPU_SAMPLE(Decimal(6), 1, 1008, 0),
            ),
            'result': False,
            'reason': "unacceptable CPU usage",
            'timestamp': Decimal(0),
            'duration': 6.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {
                    'units': 'millicpu',
                    'min': 10.0,
                    'max': 30.0,
                    'range': 20.0,
                    'mean': 13.333,
                    'stddev': 8.165,
                    'variance': 66.667,
                },
            },
        },
        {
            # the same raw samples as above, but aggregated over a 3s window
            # average out the single tick's rounding noise, passing cleanly
            'requirements': None,
            'parameters': {
                'max-cpu/millicpu': 20,
                'min-interval/s': 3,
                'transient-period/s': 0,
                'min-test-duration/s': 1,
            },
            'rows': (
                CPU_SAMPLE(Decimal(0), 1, 1000, 0),
                CPU_SAMPLE(Decimal(1), 1, 1003, 0),
                CPU_SAMPLE(Decimal(2), 1, 1004, 0),
                CPU_SAMPLE(Decimal(3), 1, 1005, 0),
                CPU_SAMPLE(Decimal(4), 1, 1006, 0),
                CPU_SAMPLE(Decimal(5), 1, 1007, 0),
                CPU_SAMPLE(Decimal(6), 1, 1008, 0),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(0),
            'duration': 6.0,
            'analysis': {
                'max-cpu/millicpu': 20,
                'millicpu': {
                    'units': 'millicpu',
                    'min': 10.0,
                    'max': 16.667,
                    'range': 6.667,
                    'mean': 13.333,
                    'stddev': 4.714,
                    'variance': 22.222,
                },
            },
        },
    )
