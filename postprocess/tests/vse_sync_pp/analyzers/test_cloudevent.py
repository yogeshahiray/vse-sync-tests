### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.cloudevent"""

from unittest import TestCase
from collections import namedtuple
from decimal import Decimal

from vse_sync_pp.analyzers.cloudevent import EventLatencyAnalyzer

from .test_analyzer import AnalyzerTestBuilder

EVENT = namedtuple('Event', ('timestamp', 'event_type', 'latency_ns'))


class TestEventLatencyAnalyzer(TestCase, metaclass=AnalyzerTestBuilder):
    """Test cases for vse_sync_pp.analyzers.cloudevent.EventLatencyAnalyzer"""
    constructor = EventLatencyAnalyzer
    id_ = 'cloudevent/state-change-event-latency'
    parser = 'cloudevent/publish-latency'
    expect = (
        {
            'requirements': None,
            'parameters': {'max-latency/ns': 1000000000},
            'rows': (),
            'result': "error",
            'reason': "no data",
            'timestamp': None,
            'duration': None,
            'analysis': {},
        },
        {
            'requirements': None,
            'parameters': {'max-latency/ns': 1000000000},
            'rows': (
                EVENT(Decimal(0), 'event.sync.ptp-status.ptp-clock-class-change', 430675),
                EVENT(Decimal(1), 'event.sync.sync-status.synchronization-state-change', 500000),
            ),
            'result': True,
            'reason': None,
            'timestamp': Decimal(0),
            'duration': Decimal(1),
            'analysis': {
                'event_count': 2,
                'max-latency/ns': 1000000000,
                'latency': {
                    'units': 'ns',
                    'min': 430675.0,
                    'max': 500000.0,
                    'range': 69325.0,
                    'mean': 465337.5,
                    'stddev': 49020.178,
                    'variance': 2402977812.5,
                },
            },
        },
        {
            'requirements': None,
            'parameters': {'max-latency/ns': 1000},
            'rows': (
                EVENT(Decimal(0), 'event.sync.ptp-status.ptp-clock-class-change', 2000),
                EVENT(Decimal(1), 'event.sync.ptp-status.ptp-clock-class-change', 3000),
            ),
            'result': False,
            'reason': "event latency exceeded target",
            'timestamp': Decimal(0),
            'duration': Decimal(1),
            'analysis': {
                'event_count': 2,
                'max-latency/ns': 1000,
                'latency': {
                    'units': 'ns',
                    'min': 2000.0,
                    'max': 3000.0,
                    'range': 1000.0,
                    'mean': 2500.0,
                    'stddev': 707.107,
                    'variance': 500000.0,
                },
            },
        },
    )
