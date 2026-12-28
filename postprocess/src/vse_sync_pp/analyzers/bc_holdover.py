### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze T-BC holdover behaviour from externally-captured data"""

from pandas import (DataFrame, isna, merge_asof)

from .analyzer import Analyzer
from .holdover import _dataframe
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


class BCHoldoverEntryTimeAnalyzer():
    """Analyze the time a T-BC takes to enter holdover after upstream PTP loss.

    The upstream-PTP-loss event is induced by the test harness (stopping
    the jumphost's GM), so its timestamp is supplied out of band at
    construction time. The clockClass series is captured externally off
    the wire: the jumphost dumps the T-BC's downstream Announce messages
    via tcpdump (see cmd/e2e.sh capture_downstream_time_error and
    vse_sync_pp.parsers.tcpdump_announce_clock_class) - exactly what a
    downstream peer would see - rather than the SUT's own
    GRANDMASTER_SETTINGS_NP, which reflects local-GM settings, not what a
    boundary clock is actually relaying downstream.

    The entry time is the gap from the fault timestamp to the first
    downstream Announce carrying a clockClass other than locked (6),
    checked against a flat KPI target - the same verdict as T-GM's
    HoldoverEntryTimeAnalyzer, only with the externally-captured series.

    The externally-measured downstream time error stream, from the
    jumphost's free-running ptp4l monitor on the same port (measured
    against the jumphost's own clock, which stays GNSS-synchronized
    throughout the run - see testspec.adoc), is cross-referenced so the
    analysis also reports, for every clockClass transition, when it
    happened and what the real measured offset was at that moment: i.e. at
    which real offset and time the announced clockClass changes.

    Like other multi-stream analyzers (e.g. holdover.ExternalHoldover-
    PerformanceAnalyzer), this collects two separately-sampled row streams
    rather than one, so it does not subclass the single-stream `Analyzer`
    base class. Both streams must already be aligned onto a common
    timeline by the caller (see testspec.adoc).
    """
    id_ = 'phc/bc-holdover-entry-time'

    def __init__(self, config, fault_timestamp):
        self._fault_timestamp = fault_timestamp
        self._max_entry_time = config.parameter('max-entry-time/s')
        self._class_data = None
        self._offset_data = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, class_rows, ptp4l_rows):
        """Collect parsed rows from the Announce dump and jumphost ptp4l streams"""
        self._class_data = _dataframe(
            class_rows,
            ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'),
        )
        self._offset_data = _dataframe(
            ptp4l_rows,
            ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'),
        )

    def _holdover_rows(self):
        """Return rows at or after the fault event with clock_class != locked"""
        data = self._class_data
        after = data[data.timestamp >= self._fault_timestamp]
        return after[after.clock_class != STATE_LOCKED]

    def _test(self):
        if self._result is not None:
            return
        data = self._class_data
        if data is None or len(data) == 0:
            (self._result, self._reason) = ("error", "no data")
            return
        before = data[data.timestamp < self._fault_timestamp]
        if len(before) == 0:
            (self._result, self._reason) = ("error", "no data before upstream PTP loss")
            return
        if before.iloc[-1].clock_class != STATE_LOCKED:
            (self._result, self._reason) = ("error", "clock not locked before upstream PTP loss")
            return
        holdover = self._holdover_rows()
        if len(holdover) == 0:
            (self._result, self._reason) = (False, "clock did not enter holdover after upstream PTP loss")
            return
        entry_time = float(holdover.iloc[0].timestamp) - float(self._fault_timestamp)
        if entry_time >= self._max_entry_time:
            (self._result, self._reason) = (False, "holdover entry time exceeded target")
            return
        (self._result, self._reason) = (True, None)

    def _transitions(self):
        """Return the clockClass transitions at/after the fault, paired with
        the nearest-in-time externally-measured offset sample"""
        data = self._class_data
        if data is None or len(data) == 0:
            return DataFrame(columns=('timestamp', 'clock_class', 'terror'))
        changed = data.clock_class != data.clock_class.shift(1)
        after_fault = data.timestamp >= self._fault_timestamp
        transitions = data[changed & after_fault][['timestamp', 'clock_class']]
        offsets = self._offset_data
        if len(transitions) == 0 or offsets is None or len(offsets) == 0:
            return transitions.assign(terror=None)
        return merge_asof(
            transitions,
            offsets[['timestamp', 'terror']],
            on='timestamp', direction='nearest',
        )

    def _explain(self):
        if self._analysis is not None:
            return
        data = self._class_data
        if data is None or len(data) == 0:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        holdover = self._holdover_rows()
        entry_time = (
            float(holdover.iloc[0].timestamp) - float(self._fault_timestamp)
            if len(holdover) else None
        )
        analysis = {
            'fault_timestamp': Analyzer._timestamp_from_dec(self._fault_timestamp),
            'max-entry-time/s': self._max_entry_time,
            'holdover_entry_time/s': entry_time,
            'clock_class_after_entry': (
                int(holdover.iloc[0].clock_class) if len(holdover) else None
            ),
            'clock_class_transitions': [],
        }
        for _, row in self._transitions().iterrows():
            transition = {
                'timestamp': Analyzer._timestamp_from_dec(row.timestamp),
                'clock_class': int(row.clock_class),
            }
            if not isna(row.terror):
                transition['offset/ns'] = float(row.terror)
            analysis['clock_class_transitions'].append(transition)
        self._analysis = analysis

    @property
    def result(self):
        """The boolean result from this analyzer's test of the collected data"""
        self._test()
        return self._result

    @property
    def reason(self):
        """A string qualifying :attr:`result` (or None if unqualified)"""
        self._test()
        return self._reason

    @property
    def timestamp(self):
        """The ISO 8601 date-time timestamp, when the test started"""
        self._explain()
        return self._timestamp

    @property
    def duration(self):
        """The test duration in seconds"""
        self._explain()
        return self._duration

    @property
    def analysis(self):
        """A structured analysis of the collected data"""
        self._explain()
        return self._analysis


class BCHoldoverTimeErrorAnalyzer():
    """Analyze externally-measured T-BC holdover time error.

    Unlike `holdover-time-error` (and T-GM's HoldoverTimeErrorAnalyzer),
    which use the DPLL's own self-reported holdover offset - a
    physics-based projection derived from the SUT's characterized
    oscillator model - this asserts the T-BC's actual, externally-measured
    output time error: the jumphost wired to a downstream port keeps its
    clock GNSS-synchronized even while the fault is active (its GM service
    is stopped, not its GNSS discipline), so its free-running ptp4l
    monitor's offset measures the T-BC against real time, not against
    another free-running clock.

    The holdover window is identified from the clockClass the T-BC
    announces in its downstream Announce messages (any of the configured
    holdover classes other than freerun), pairing each measured time-error
    sample with the most recently announced class at or before it. This
    matches HoldoverTimeErrorAnalyzer's use of the DPLL's single HOLDOVER
    state, which similarly excludes freerun (the budget is exhausted once
    it is reached) and does not distinguish in-spec/out-of-spec tiers.

    Whether a verdict requires a minimum amount of holdover data depends
    on the SUT's configured exit criterion (HardwareConfig's
    holdoverParameters), exactly as for HoldoverTimeErrorAnalyzer: a
    `holdover-duration/s` parameter asserts a time-based budget
    (localHoldoverTimeout > 0), demanding the full target duration elapse
    within the captured data; omitting it asserts an offset-based budget
    (localHoldoverTimeout == 0), with a verdict from however much holdover
    data was actually captured.

    Like other multi-stream analyzers, this collects two separately-sampled
    row streams rather than one, so it does not subclass the single-stream
    `Analyzer` base class. Both streams must already be aligned onto a
    common timeline by the caller (see testspec.adoc).
    """
    id_ = 'holdover/bc-external-time-error'

    def __init__(self, config, fault_timestamp):
        self._fault_timestamp = fault_timestamp
        self._max_time_error = config.parameter('max-time-error/ns')
        try:
            self._target_duration = config.parameter('holdover-duration/s')
        except KeyError:
            self._target_duration = None
        self._holdover_classes = (
            set(config.parameter('holdover-clock-classes'))
            - {config.parameter('freerun-clock-class')}
        )
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, class_rows, ptp4l_rows):
        """Collect parsed rows from the Announce dump and jumphost ptp4l streams"""
        classes = _dataframe(
            class_rows,
            ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'),
        )
        offsets = _dataframe(
            ptp4l_rows,
            ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'),
        )
        if classes.empty or offsets.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'clock_class'))
            return
        offsets = offsets.assign(terror=offsets['terror'].astype(float))
        self._combined = merge_asof(
            offsets[['timestamp', 'terror']],
            classes[['timestamp', 'clock_class']],
            on='timestamp', direction='backward',
        )

    def _window(self):
        """Return measured samples within the holdover window: at or after
        the fault event, within the target duration (when there is one),
        while a holdover clockClass other than freerun is announced"""
        data = self._combined
        window = data[data.timestamp >= self._fault_timestamp]
        if self._target_duration is not None:
            window = window[window.timestamp <= self._fault_timestamp + self._target_duration]
        return window[window.clock_class.isin(self._holdover_classes)]

    def _test(self):
        if self._result is not None:
            return
        data = self._combined
        if data is None or len(data) == 0:
            (self._result, self._reason) = ("error", "no data")
            return
        if self._target_duration is not None:
            target_end = self._fault_timestamp + self._target_duration
            if data.iloc[-1].timestamp < target_end:
                (self._result, self._reason) = ("error", "test duration shorter than target holdover duration")
                return
        window = self._window()
        if len(window) == 0:
            (self._result, self._reason) = ("error", "no holdover data within target duration")
            return
        terror_bound = max(abs(window.terror.min()), abs(window.terror.max()))
        if self._max_time_error <= terror_bound:
            (self._result, self._reason) = (False, "holdover time error exceeded target")
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        data = self._combined
        if data is None or len(data) == 0:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        window = self._window()
        terror_bound = (
            float(max(abs(window.terror.min()), abs(window.terror.max())))
            if len(window) else None
        )
        self._analysis = {
            'fault_timestamp': Analyzer._timestamp_from_dec(self._fault_timestamp),
            'holdover-duration/s': self._target_duration,
            'max-time-error/ns': self._max_time_error,
            'holdover_time_error/ns': terror_bound,
            'holdover_window_duration/s': (
                float(window.iloc[-1].timestamp - window.iloc[0].timestamp)
                if len(window) else None
            ),
        }

    @property
    def result(self):
        """The boolean result from this analyzer's test of the collected data"""
        self._test()
        return self._result

    @property
    def reason(self):
        """A string qualifying :attr:`result` (or None if unqualified)"""
        self._test()
        return self._reason

    @property
    def timestamp(self):
        """The ISO 8601 date-time timestamp, when the test started"""
        self._explain()
        return self._timestamp

    @property
    def duration(self):
        """The test duration in seconds"""
        self._explain()
        return self._duration

    @property
    def analysis(self):
        """A structured analysis of the collected data"""
        self._explain()
        return self._analysis


class BCHoldoverPerformanceAnalyzer():
    """Report observed T-BC holdover performance metrics, externally measured.

    Identical in intent to `holdover-performance-metrics` - there is no
    single pass/fail KPI target across hardware, so this is informational
    only, exposing offset statistics, holdover duration and drift rate for
    operators to judge against their own deployment's requirements. The
    offset comes from the jumphost's free-running `ptp4l` monitor (an
    independent, GNSS-traceable measurement - see BCHoldoverTimeError-
    Analyzer), and the holdover window is identified from the clockClass
    the T-BC announces in its downstream Announce messages.

    Unlike T-GM's ExternalHoldoverPerformanceAnalyzer (whose shape this
    otherwise mirrors, and which this suite previously reused), the
    holdover window is the deployment's configured T-BC holdover ladder
    (`holdover-clock-classes` minus `freerun-clock-class`) rather than
    T-GM's fixed GNSS-loss states: a T-BC self-declares a telecom-profile
    clockClass (e.g. 135/165/248), not the G.8273.2 GNSS-loss tiers
    (7/140/150/160), so a window hardcoded to those states would never
    match this lab's announced classes.

    Like other multi-stream analyzers, this collects two separately-sampled
    row streams rather than one, so it does not subclass the single-stream
    `Analyzer` base class. Both streams must already be aligned onto a
    common timeline by the caller (see testspec.adoc).
    """
    id_ = 'holdover/bc-external-performance'

    def __init__(self, config, fault_timestamp):
        self._fault_timestamp = fault_timestamp
        self._holdover_classes = (
            set(config.parameter('holdover-clock-classes'))
            - {config.parameter('freerun-clock-class')}
        )
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, class_rows, ptp4l_rows):
        """Collect parsed rows from the Announce dump and jumphost ptp4l streams"""
        classes = _dataframe(
            class_rows,
            ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'),
        )
        offsets = _dataframe(
            ptp4l_rows,
            ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'),
        )
        if classes.empty or offsets.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'clock_class'))
            return
        offsets = offsets.assign(terror=offsets['terror'].astype(float))
        self._combined = merge_asof(
            offsets[['timestamp', 'terror']],
            classes[['timestamp', 'clock_class']],
            on='timestamp', direction='backward',
        )

    def _holdover_rows(self):
        """Return measured samples at or after the fault event while a
        holdover clockClass other than freerun is announced"""
        data = self._combined
        after = data[data.timestamp >= self._fault_timestamp]
        return after[after.clock_class.isin(self._holdover_classes)]

    @staticmethod
    def _drift_rate(holdover):
        """Return the least-squares slope of terror against elapsed time, in ns/s"""
        if len(holdover) < 2:
            return None
        elapsed = holdover.timestamp.astype(float) - float(holdover.iloc[0].timestamp)
        terror = holdover.terror.astype(float)
        denominator = ((elapsed - elapsed.mean()) ** 2).sum()
        if denominator == 0:
            return None
        slope = ((elapsed - elapsed.mean()) * (terror - terror.mean())).sum() / denominator
        return round(float(slope), 3)

    def _test(self):
        if self._result is not None:
            return
        data = self._combined
        if data is None or len(data) == 0:
            (self._result, self._reason) = ("error", "no data")
            return
        holdover = self._holdover_rows()
        if len(holdover) == 0:
            (self._result, self._reason) = ("error", "no holdover data to report")
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        data = self._combined
        if data is None or len(data) == 0:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        analysis = {
            'fault_timestamp': Analyzer._timestamp_from_dec(self._fault_timestamp),
        }
        holdover = self._holdover_rows()
        if len(holdover):
            analysis.update({
                'holdover_duration/s': float(holdover.iloc[-1].timestamp - holdover.iloc[0].timestamp),
                'holdover_recovered': bool(holdover.iloc[-1].timestamp < data.iloc[-1].timestamp),
                'offset': Analyzer._statistics(holdover['terror'], 'ns'),
                'drift_rate/ns per s': self._drift_rate(holdover),
            })
        self._analysis = analysis

    @property
    def result(self):
        """The boolean result from this analyzer's test of the collected data"""
        self._test()
        return self._result

    @property
    def reason(self):
        """A string qualifying :attr:`result` (or None if unqualified)"""
        self._test()
        return self._reason

    @property
    def timestamp(self):
        """The ISO 8601 date-time timestamp, when the test started"""
        self._explain()
        return self._timestamp

    @property
    def duration(self):
        """The test duration in seconds"""
        self._explain()
        return self._duration

    @property
    def analysis(self):
        """A structured analysis of the collected data"""
        self._explain()
        return self._analysis
