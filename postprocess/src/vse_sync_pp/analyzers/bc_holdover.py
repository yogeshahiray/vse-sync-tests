### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze T-BC holdover clock class"""

from .analyzer import Analyzer
from .pmc import STATE_LOCKED


class BCHoldoverClockClassAnalyzer(Analyzer):
    """Analyze a T-BC's downstream clockClass progression through holdover.

    Unlike a T-GM, a boundary clock normally relays its upstream
    grandmaster's clockClass unchanged (LOCKED, 6) in its downstream Announce
    messages: it only advertises something else once it loses its upstream
    PTP reference and self-declares as grandmaster, drawing a clockClass
    from the IEEE 1588 / ITU-T G.8275.1 telecom profile's boundary-clock
    holdover range. That range (and which value marks "freerun", i.e. the
    holdover budget exhausted) varies by deployment/profile, so unlike
    T-GM's HoldoverClockClassAnalyzer (a fixed GNSS-loss state machine) it is
    taken from config rather than hardcoded.

    The clockClass series this consumes is captured externally, via PMC GET
    PARENT_DATA_SET against an independent monitor wired to one of the SUT's
    downstream ports (see cmd/e2e.sh capture_downstream_time_error) - the
    SUT's own GRANDMASTER_SETTINGS_NP reflects local-GM settings, not what
    it is actually relaying downstream, which is architecturally the wrong
    query for a boundary clock.

    As with T-GM's holdover tests, the upstream-loss event is induced by the
    test harness (stopping the jumphost's GM), so its timestamp is supplied
    out of band at construction time.
    """
    id_ = 'phc/bc-holdover-clock-class'
    parser = 'phc/gm-settings'

    def __init__(self, config, fault_timestamp):
        super().__init__(config)
        self._fault_timestamp = fault_timestamp
        self._holdover_classes = config.parameter('holdover-clock-classes')
        self._freerun_class = config.parameter('freerun-clock-class')
        self._legal_classes = frozenset(self._holdover_classes) | {STATE_LOCKED}
        self.transition_count = 0
        self.freerun_entry_time = None
        self.clock_class_count = {state: 0 for state in self._legal_classes}

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        before = data[data.timestamp < self._fault_timestamp]
        if len(before) == 0:
            return ("error", "no data before upstream PTP loss")
        if before.iloc[-1].clock_class != STATE_LOCKED:
            return ("error", "clock not locked before upstream PTP loss")
        after = data[data.timestamp >= self._fault_timestamp]
        if len(after) == 0:
            return (False, "no data after upstream PTP loss")

        state = STATE_LOCKED
        freerun_reached = False
        for _, row in after.iterrows():
            clock_class = row['clock_class']
            if clock_class not in self._legal_classes:
                return (False, f"wrong clock class {clock_class}")
            if clock_class != state:
                self.transition_count += 1
            state = clock_class
            self.clock_class_count[clock_class] = self.clock_class_count.get(clock_class, 0) + 1
            if clock_class == self._freerun_class:
                freerun_reached = True
                if self.freerun_entry_time is None:
                    self.freerun_entry_time = float(row['timestamp'] - self._fault_timestamp)

        if not freerun_reached:
            return (False, "clock did not reach freerun")
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'fault_timestamp': self._timestamp_from_dec(self._fault_timestamp),
            'holdover-clock-classes': sorted(self._holdover_classes),
            'freerun-clock-class': self._freerun_class,
            'freerun_entry_time/s': self.freerun_entry_time,
            'total_transitions': self.transition_count,
            'clock_class_count': {str(k): v for k, v in self.clock_class_count.items()},
        }
