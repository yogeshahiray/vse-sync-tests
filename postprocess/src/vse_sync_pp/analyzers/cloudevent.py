### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze cloud-event-proxy event publish latency"""

from .analyzer import Analyzer


class EventLatencyAnalyzer(Analyzer):
    """Analyze the latency between a state change occurring and
    cloud-event-proxy publishing the corresponding CloudEvent.

    This is not specific to holdover: it applies to any CloudEvent
    cloud-event-proxy publishes (clock class, lock state, sync state, ...).
    It is exercised here using holdover testing's GNSS fault injection
    because that is the only reliable way in this test suite to induce the
    state changes needed to produce any events to measure.
    """
    id_ = 'cloudevent/state-change-event-latency'
    parser = 'cloudevent/publish-latency'

    def __init__(self, config):
        super().__init__(config)
        self._max_latency = config.parameter('max-latency/ns')

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        if self._max_latency <= data.latency_ns.max():
            return (False, "event latency exceeded target")
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'event_count': len(data),
            'max-latency/ns': self._max_latency,
            'latency': self._statistics(data.latency_ns.astype(float), 'ns'),
        }
