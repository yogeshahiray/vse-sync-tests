### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze T-GM holdover entry time"""

import copy

import allantools
import numpy as np
from pandas import DataFrame, merge_asof

from .analyzer import Analyzer, calculate_filter, TimeIntervalErrorAnalyzerBase
from .pmc import (
    STATE_LOCKED,
    STATE_FREERUN,
    STATE_HOLDOVER_IN_SPEC,
    STATE_HOLDOVER_OUT_OF_SPEC1,
    STATE_HOLDOVER_OUT_OF_SPEC2,
    STATE_HOLDOVER_OUT_OF_SPEC3,
    STATE_TRANSITION,
    BASE_CLOCK_CLASS_COUNT,
    is_illegal_transition,
    is_illegal_clock_accuracy,
    is_illegal_offset_scaled_log_variance,
    get_named_clock_class_result,
)

HOLDOVER_CLOCK_CLASSES = frozenset({
    STATE_HOLDOVER_IN_SPEC,
    STATE_HOLDOVER_OUT_OF_SPEC1,
    STATE_HOLDOVER_OUT_OF_SPEC2,
    STATE_HOLDOVER_OUT_OF_SPEC3,
})


def _dataframe(rows, columns):
    """Return a `DataFrame` of `columns` built from `rows`, sorted by timestamp"""
    frame = DataFrame.from_records(list(rows), columns=columns) if rows else DataFrame(columns=columns)
    if not frame.empty:
        frame['timestamp'] = frame['timestamp'].apply(float)
        frame.sort_values('timestamp', inplace=True)
    return frame


class HoldoverEntryTimeAnalyzer(Analyzer):
    """Analyze the time a T-GM takes to enter holdover after GNSS loss.

    The GNSS-loss event is induced by the test harness (not observable in
    the collected PTP data alone), so its timestamp is supplied out of band
    at construction time. This is cross-referenced against the clockClass
    series (as captured via PMC GET GRANDMASTER_SETTINGS_NP) to find when
    the clock left the locked state (6), and that gap is checked against a
    flat KPI target.
    """
    id_ = 'phc/holdover-entry-time'
    parser = 'phc/gm-settings'

    def __init__(self, config, gnss_loss_timestamp):
        super().__init__(config)
        self._gnss_loss_timestamp = gnss_loss_timestamp
        self._max_entry_time = config.parameter('max-entry-time/s')

    def _holdover_rows(self, data):
        """Return rows at or after the GNSS-loss event with clock_class != locked"""
        after = data[data.timestamp >= self._gnss_loss_timestamp]
        return after[after.clock_class != STATE_LOCKED]

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        before = data[data.timestamp < self._gnss_loss_timestamp]
        if len(before) == 0:
            return ("error", "no data before GNSS loss")
        if before.iloc[-1].clock_class != STATE_LOCKED:
            return ("error", "clock not locked before GNSS loss")
        holdover = self._holdover_rows(data)
        if len(holdover) == 0:
            return (False, "clock did not enter holdover after GNSS loss")
        entry_time = holdover.iloc[0].timestamp - self._gnss_loss_timestamp
        if entry_time >= self._max_entry_time:
            return (False, "holdover entry time exceeded target")
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        holdover = self._holdover_rows(data)
        entry_time = (
            float(holdover.iloc[0].timestamp - self._gnss_loss_timestamp)
            if len(holdover) else None
        )
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'fault_timestamp': self._timestamp_from_dec(self._gnss_loss_timestamp),
            'max-entry-time/s': self._max_entry_time,
            'holdover_entry_time/s': entry_time,
            'clock_class_after_entry': (
                int(holdover.iloc[0].clock_class) if len(holdover) else None
            ),
        }


class HoldoverClockClassAnalyzer(Analyzer):
    """Analyze the T-GM clock class progression through holdover to freerun.

    As with HoldoverEntryTimeAnalyzer, the GNSS-loss event is induced by the
    test harness and its timestamp supplied out of band. This verifies that,
    following GNSS loss, the clock class (as captured via PMC GET
    GRANDMASTER_SETTINGS_NP) only ever makes legal transitions (reusing the
    state machine from pmc.ClockStateAnalyzer) and that it eventually reaches
    FREERUN (248) - i.e. the holdover budget was correctly exhausted rather
    than the clock remaining falsely "in spec" indefinitely.
    """
    id_ = 'phc/holdover-clock-class'
    parser = 'phc/gm-settings'

    def __init__(self, config, gnss_loss_timestamp):
        super().__init__(config)
        self._gnss_loss_timestamp = gnss_loss_timestamp
        self.transition_count = 0
        self.freerun_entry_time = None
        self.clock_class_count = {
            state: copy.deepcopy(BASE_CLOCK_CLASS_COUNT) for state in STATE_TRANSITION
        }

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        before = data[data.timestamp < self._gnss_loss_timestamp]
        if len(before) == 0:
            return ("error", "no data before GNSS loss")
        if before.iloc[-1].clock_class != STATE_LOCKED:
            return ("error", "clock not locked before GNSS loss")
        after = data[data.timestamp >= self._gnss_loss_timestamp]
        if len(after) == 0:
            return (False, "no data after GNSS loss")

        state = STATE_LOCKED
        illegal_transition = False
        illegal_clock_accuracy = False
        illegal_offset_scaled_log_variance = False
        freerun_reached = False
        for _, row in after.iterrows():
            clock_class = row['clock_class']
            clock_accuracy = row['clockAccuracy']
            offset_scaled_log_variance = row['offsetScaledLogVariance']

            if clock_class not in STATE_TRANSITION:
                return (False, f"wrong clock class {clock_class}")

            if clock_class != state:
                self.transition_count += 1
            if is_illegal_transition(state, clock_class):
                illegal_transition = True
            self.clock_class_count[state]["transitions"][clock_class] += 1
            state = clock_class
            self.clock_class_count[clock_class]["count"] += 1

            if is_illegal_clock_accuracy(state, clock_accuracy):
                illegal_clock_accuracy = True
            if is_illegal_offset_scaled_log_variance(state, offset_scaled_log_variance):
                illegal_offset_scaled_log_variance = True

            if clock_class == STATE_FREERUN:
                freerun_reached = True
                if self.freerun_entry_time is None:
                    self.freerun_entry_time = float(row['timestamp'] - self._gnss_loss_timestamp)

        if illegal_transition:
            return (False, "illegal state transition")
        if illegal_clock_accuracy:
            return (False, "illegal clock accuracy")
        if illegal_offset_scaled_log_variance:
            return (False, "illegal offset scaled log variance")
        if not freerun_reached:
            return (False, "clock did not reach freerun")
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'fault_timestamp': self._timestamp_from_dec(self._gnss_loss_timestamp),
            'freerun_entry_time/s': self.freerun_entry_time,
            'clock_class_count': get_named_clock_class_result(self.clock_class_count),
            'total_transitions': self.transition_count,
        }


class HoldoverTimeErrorAnalyzer(Analyzer):
    """Analyze projected time error during holdover.

    No independent time reference is available once the upstream reference
    is lost, so this cannot measure time error directly. Instead it uses
    the DPLL's own self-reported holdover offset - a physics-based
    projection derived from its characterized oscillator model, not a
    measurement against a live reference - captured via the
    linuxptp-daemon's DPLL monitoring log ('dpll/time-error'). As with the
    other holdover tests, the reference-loss timestamp is supplied out of
    band by the test harness.

    Whether a verdict requires a minimum amount of holdover data depends on
    the SUT's configured exit criterion (HardwareConfig's
    holdoverParameters): a `holdover-duration/s` parameter asserts a
    time-based budget (localHoldoverTimeout > 0) - this demands the full
    target duration elapse within the captured data, exactly like the
    requirement it is verifying. Omitting that parameter instead asserts
    an offset-based budget (localHoldoverTimeout == 0, so the SUT only
    ever exits holdover once accumulated offset exceeds
    localMaxHoldoverOffset) - a verdict is available from however much
    holdover data was actually captured, with no minimum first.
    """
    id_ = 'dpll/holdover-time-error'
    parser = 'dpll/time-error'
    # 'state' values are the DPLL netlink lock status enumeration (see
    # parsers.dpll / ppsdpll.TimeErrorAnalyzer comments). 4 = DPLL_HOLDOVER:
    # unlocked but operational - i.e. disciplined from the DPLL's own
    # oscillator model rather than from GNSS.
    HOLDOVER_STATE = 4

    def __init__(self, config, gnss_loss_timestamp):
        super().__init__(config)
        self._gnss_loss_timestamp = gnss_loss_timestamp
        self._max_time_error = config.parameter('max-time-error/ns')
        try:
            self._target_duration = config.parameter('holdover-duration/s')
        except KeyError:
            self._target_duration = None

    def _target_end(self, data):
        """Return the latest timestamp this test's window may extend to,
        or None if this is an offset-based (no fixed duration) budget"""
        if self._target_duration is None:
            return None
        return self._gnss_loss_timestamp + self._target_duration

    def _window(self, data):
        """Return holdover rows within the target duration of the
        reference-loss event (or all of them, for an offset-based budget)"""
        after = data[data.timestamp >= self._gnss_loss_timestamp]
        target_end = self._target_end(data)
        if target_end is not None:
            after = after[after.timestamp <= target_end]
        return after[after.state == self.HOLDOVER_STATE]

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        target_end = self._target_end(data)
        if target_end is not None and data.iloc[-1].timestamp < target_end:
            return ("error", "test duration shorter than target holdover duration")
        window = self._window(data)
        if len(window) == 0:
            return ("error", "no holdover data within target duration")
        terror_bound = max(abs(window.terror.min()), abs(window.terror.max()))
        if self._max_time_error <= terror_bound:
            return (False, "holdover time error exceeded target")
        return (True, None)

    def explain(self, data):
        if len(data) == 0:
            return {}
        window = self._window(data)
        terror_bound = (
            float(max(abs(window.terror.min()), abs(window.terror.max())))
            if len(window) else None
        )
        return {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'fault_timestamp': self._timestamp_from_dec(self._gnss_loss_timestamp),
            'holdover-duration/s': self._target_duration,
            'max-time-error/ns': self._max_time_error,
            'holdover_time_error/ns': terror_bound,
        }


class HoldoverPerformanceAnalyzer(Analyzer):
    """Report observed T-GM holdover performance metrics.

    Actual holdover performance (the slope of time error drift during
    holdover) depends on the SUT's own hardware oscillator quality, so there
    is no single pass/fail KPI target that applies across hardware. This
    test is informational: it does not grade performance against a target,
    it exposes the offset and holdover duration the system reports so
    operators can check them against their own deployment's requirements.
    As with the other holdover tests, the GNSS-loss timestamp is supplied
    out of band by the test harness, and the DPLL's self-reported offset
    ('dpll/time-error') stands in for a live reference (unavailable once
    GNSS is lost).
    """
    id_ = 'dpll/holdover-performance'
    parser = 'dpll/time-error'
    # See HoldoverTimeErrorAnalyzer: 4 = DPLL_HOLDOVER (unlocked but
    # operational, disciplined from the DPLL's own oscillator model).
    HOLDOVER_STATE = 4

    def __init__(self, config, gnss_loss_timestamp):
        super().__init__(config)
        self._gnss_loss_timestamp = gnss_loss_timestamp

    def _holdover_rows(self, data):
        """Return rows at or after the GNSS-loss event in the DPLL holdover state"""
        after = data[data.timestamp >= self._gnss_loss_timestamp]
        return after[after.state == self.HOLDOVER_STATE]

    def test(self, data):
        if len(data) == 0:
            return ("error", "no data")
        holdover = self._holdover_rows(data)
        if len(holdover) == 0:
            return ("error", "no holdover data to report")
        return (True, None)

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

    def explain(self, data):
        if len(data) == 0:
            return {}
        holdover = self._holdover_rows(data)
        analysis = {
            'timestamp': self._timestamp_from_dec(data.iloc[0].timestamp),
            'duration': float(data.iloc[-1].timestamp - data.iloc[0].timestamp),
            'fault_timestamp': self._timestamp_from_dec(self._gnss_loss_timestamp),
        }
        if len(holdover) == 0:
            return analysis
        analysis.update({
            'holdover_duration/s': float(holdover.iloc[-1].timestamp - holdover.iloc[0].timestamp),
            'holdover_recovered': bool(holdover.iloc[-1].timestamp < data.iloc[-1].timestamp),
            'offset': self._statistics(holdover.terror.astype(float), 'ns'),
            'drift_rate/ns per s': self._drift_rate(holdover),
        })
        return analysis


class HoldoverInSpecOffsetAnalyzer():
    """Analyze DPLL time error while the clock is classified holdover in-spec.

    Cross-references the clockClass series ('phc/gm-settings', via PMC GET
    GRANDMASTER_SETTINGS_NP) against the DPLL's self-reported offset
    ('dpll/time-error') to verify that, whenever the clock is classified
    HOLDOVER_IN_SPEC (7), its time error stays within the tighter in-spec
    budget (maxInSpecOffset) - unlike holdover-time-error, which checks the
    looser freerun threshold (localMaxHoldoverOffset) over the whole
    holdover duration. No GNSS-loss timestamp is needed: the in-spec window
    is self-evident from the clockClass series alone.

    Unlike other analyzers, this one collects two separately-sampled row
    streams rather than one, so it does not subclass the single-stream
    `Analyzer` base class (it follows the same pattern as
    `chain.ChainedTimeErrorAnalyzer`).
    """
    id_ = 'holdover/in-spec-offset'

    def __init__(self, config):
        self._max_in_spec_offset = config.parameter('max-in-spec-offset/ns')
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, pmc_rows, dpll_rows):
        """Collect parsed rows from the PMC and DPLL streams"""
        pmc = _dataframe(pmc_rows, ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'))
        dpll = _dataframe(dpll_rows, ('timestamp', 'eecstate', 'state', 'terror'))

        if pmc.empty or dpll.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'clock_class'))
            return

        dpll = dpll.assign(terror=dpll['terror'].astype(float))
        self._combined = merge_asof(
            dpll[['timestamp', 'terror']],
            pmc[['timestamp', 'clock_class']],
            on='timestamp', direction='backward',
        )

    def _test(self):
        if self._result is None:
            data = self._combined
            if data is None or len(data) == 0:
                (self._result, self._reason) = ("error", "no data")
                return
            in_spec = data[data.clock_class == STATE_HOLDOVER_IN_SPEC]
            if len(in_spec) == 0:
                (self._result, self._reason) = ("error", "no in-spec holdover data")
            elif self._max_in_spec_offset <= in_spec['terror'].abs().max():
                (self._result, self._reason) = (False, "in-spec holdover offset exceeded target")
            else:
                (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is None:
            data = self._combined
            if data is None or len(data) == 0:
                self._analysis = {}
                return
            in_spec = data[data.clock_class == STATE_HOLDOVER_IN_SPEC]
            self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
            self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
            self._analysis = {
                'max-in-spec-offset/ns': self._max_in_spec_offset,
                'in_spec_sample_count': len(in_spec),
                'in_spec_offset': Analyzer._statistics(in_spec['terror'], 'ns') if len(in_spec) else None,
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


class ExternalInSpecOffsetAnalyzer():
    """Analyze externally-measured downstream time error while the clock is
    classified holdover in-spec.

    Identical in logic to `HoldoverInSpecOffsetAnalyzer`, but cross-references
    the clockClass series against a jumphost-captured, free-running `ptp4l`
    monitor's time error ('ptp4l/time-error') instead of the SUT's
    self-reported DPLL offset ('dpll/time-error') - so the in-spec holdover
    offset is checked against an independent external reference rather than
    the SUT's own number, the one data source hardest to trust during an
    active GNSS outage. The in-spec window itself is still identified from
    the SUT's self-reported clockClass: that classification depends on the
    SUT's own internal error-growth model and isn't otherwise observable.
    """
    id_ = 'holdover/external-in-spec-offset'

    def __init__(self, config):
        self._max_in_spec_offset = config.parameter('max-in-spec-offset/ns')
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, pmc_rows, ptp4l_rows):
        """Collect parsed rows from the PMC and jumphost ptp4l streams"""
        pmc = _dataframe(pmc_rows, ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'))
        ptp4l = _dataframe(ptp4l_rows, ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))

        if pmc.empty or ptp4l.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'clock_class'))
            return

        ptp4l = ptp4l.assign(terror=ptp4l['terror'].astype(float))
        self._combined = merge_asof(
            ptp4l[['timestamp', 'terror']],
            pmc[['timestamp', 'clock_class']],
            on='timestamp', direction='backward',
        )

    def _test(self):
        if self._result is None:
            data = self._combined
            if data is None or len(data) == 0:
                (self._result, self._reason) = ("error", "no data")
                return
            in_spec = data[data.clock_class == STATE_HOLDOVER_IN_SPEC]
            if len(in_spec) == 0:
                (self._result, self._reason) = ("error", "no in-spec holdover data")
            elif self._max_in_spec_offset <= in_spec['terror'].abs().max():
                (self._result, self._reason) = (False, "in-spec holdover offset exceeded target")
            else:
                (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is None:
            data = self._combined
            if data is None or len(data) == 0:
                self._analysis = {}
                return
            in_spec = data[data.clock_class == STATE_HOLDOVER_IN_SPEC]
            self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
            self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
            self._analysis = {
                'max-in-spec-offset/ns': self._max_in_spec_offset,
                'in_spec_sample_count': len(in_spec),
                'in_spec_offset': Analyzer._statistics(in_spec['terror'], 'ns') if len(in_spec) else None,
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


class ExternalHoldoverPerformanceAnalyzer():
    """Report observed T-GM holdover performance metrics, externally measured.

    Identical in intent to `HoldoverPerformanceAnalyzer` - there is no single
    pass/fail KPI target across hardware, so this is informational only,
    exposing offset statistics, holdover duration and drift rate for
    operators to judge against their own deployment's requirements. The
    difference is the source of the offset: instead of the DPLL's own
    physics-model-projected offset ('dpll/time-error'), it uses a
    jumphost-captured, free-running `ptp4l` monitor's time error
    ('ptp4l/time-error') - an independent measurement, not a self-reported
    projection.

    The DPLL's own 'state' field (used by HoldoverPerformanceAnalyzer to
    identify the holdover window) has no equivalent in the external ptp4l
    stream, so the holdover window here is identified from the SUT's
    self-reported clockClass ('phc/gm-settings') instead: any of the four
    holdover tiers (in-spec or out-of-spec) counts, matching the scope of the
    DPLL's single HOLDOVER state, which does not itself distinguish tiers.
    As with the other holdover tests, the GNSS-loss timestamp is supplied
    out of band by the test harness.
    """
    id_ = 'holdover/external-performance'

    def __init__(self, config, gnss_loss_timestamp):
        self._gnss_loss_timestamp = gnss_loss_timestamp
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, pmc_rows, ptp4l_rows):
        """Collect parsed rows from the PMC and jumphost ptp4l streams"""
        pmc = _dataframe(pmc_rows, ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'))
        ptp4l = _dataframe(ptp4l_rows, ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))

        if pmc.empty or ptp4l.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror', 'clock_class'))
            return

        ptp4l = ptp4l.assign(terror=ptp4l['terror'].astype(float))
        self._combined = merge_asof(
            ptp4l[['timestamp', 'terror']],
            pmc[['timestamp', 'clock_class']],
            on='timestamp', direction='backward',
        )

    def _holdover_rows(self, data):
        """Return rows at or after the GNSS-loss event classified as holdover (any tier)"""
        after = data[data.timestamp >= self._gnss_loss_timestamp]
        return after[after.clock_class.isin(HOLDOVER_CLOCK_CLASSES)]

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
        if self._result is None:
            data = self._combined
            if data is None or len(data) == 0:
                (self._result, self._reason) = ("error", "no data")
                return
            holdover = self._holdover_rows(data)
            if len(holdover) == 0:
                (self._result, self._reason) = ("error", "no holdover data to report")
            else:
                (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is None:
            data = self._combined
            if data is None or len(data) == 0:
                self._analysis = {}
                return
            self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
            self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
            analysis = {
                'fault_timestamp': Analyzer._timestamp_from_dec(self._gnss_loss_timestamp),
            }
            holdover = self._holdover_rows(data)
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


class HoldoverModelConservatismAnalyzer():
    """Assert that the DPLL's self-reported holdover time-error model is
    conservative relative to an independent, externally-measured time
    error, throughout the target holdover duration.

    Per G.8273.2 section 7.4.2.1, the holdover MTIE mask for Class C is
    FFS, so no absolute compliance verdict is defined there yet - but
    whether the self-reported model itself is conservative is assertable
    today: if, at any point, the externally-measured time error exceeds
    the model's own projection (beyond the stated measurement
    uncertainty), the T-BC would report Holdover-In-Spec while actually
    out of spec, and its MaxInSpecOffset/LocalMaxHoldoverOffSet boundaries
    would fire late - a functional defect, not only a performance
    shortfall.

    Each sample of the modelled (self-reported DPLL) time error is paired
    with the nearest-in-time externally-measured sample, and the model is
    asserted conservative if, for every pair,

        |measured time error| <= |modelled time error| + U

    where U is the configured measurement uncertainty of the external
    measurement setup. The worst-case margin (and when it occurs) is
    reported regardless of pass/fail.

    An optional `holdover-duration/s` parameter asserts conservatism over a
    fixed target duration (a time-based holdover budget - HardwareConfig's
    localHoldoverTimeout > 0), requiring that much holdover data be
    captured before a verdict is available. Omitting it instead asserts
    conservatism over whatever holdover data was actually captured, with
    no minimum first - appropriate for an offset-based budget
    (localHoldoverTimeout == 0), which has no fixed target duration.
    """
    id_ = 'holdover/model-conservatism'

    def __init__(self, config, fault_timestamp):
        self._fault_timestamp = fault_timestamp
        self._uncertainty = config.parameter('measurement-uncertainty/ns')
        try:
            self._target_duration = config.parameter('holdover-duration/s')
        except KeyError:
            self._target_duration = None
        self._combined = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, modelled_rows, measured_rows):
        """Collect modelled ('dpll/time-error' rows) and externally-measured
        ('ptp4l/time-error' rows) time-error rows"""
        modelled = _dataframe(modelled_rows, ('timestamp', 'eecstate', 'state', 'terror'))
        measured = _dataframe(measured_rows, ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))
        if not modelled.empty:
            modelled = modelled[modelled.timestamp >= self._fault_timestamp].reset_index(drop=True)
        if not measured.empty:
            measured = measured[measured.timestamp >= self._fault_timestamp].reset_index(drop=True)
        if modelled.empty or measured.empty:
            self._combined = DataFrame(columns=('timestamp', 'terror_modelled', 'terror_measured'))
            return
        modelled = modelled[['timestamp', 'terror']].assign(terror=modelled['terror'].astype(float))
        measured = measured[['timestamp', 'terror']].assign(terror=measured['terror'].astype(float))
        self._combined = merge_asof(
            modelled, measured, on='timestamp', direction='nearest',
            suffixes=('_modelled', '_measured'),
        )

    def _margins(self):
        """Return the conservatism margin for every paired sample: a
        non-negative margin means the model (plus uncertainty) bounds the
        measured error; the model is conservative throughout iff every
        margin is non-negative"""
        data = self._combined
        return (data.terror_modelled.abs() + float(self._uncertainty)) - data.terror_measured.abs()

    def _test(self):
        if self._result is not None:
            return
        data = self._combined
        if data is None or len(data) == 0:
            (self._result, self._reason) = ('error', 'no data')
            return
        if self._target_duration is not None:
            target_end = self._fault_timestamp + self._target_duration
            if data.iloc[-1].timestamp < target_end:
                (self._result, self._reason) = ('error', 'test duration shorter than target holdover duration')
                return
        if (self._margins() < 0).any():
            (self._result, self._reason) = (False, 'model not conservative: measured time error exceeded model')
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
        margins = self._margins()
        worst_idx = margins.idxmin()
        self._analysis = {
            'fault_timestamp': Analyzer._timestamp_from_dec(self._fault_timestamp),
            'uncertainty/ns': float(self._uncertainty),
            'samples': len(data),
            'worst_case_margin/ns': round(float(margins.loc[worst_idx]), 3),
            'worst_case_margin_timestamp': Analyzer._timestamp_from_dec(data.loc[worst_idx].timestamp),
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


def _mtie_taus():
    """Return the tau (observation window) list used for MTIE, matching
    `TimeIntervalErrorAnalyzerBase`'s locked-mode wander analyzers"""
    below_10k = np.array([
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 30, 40, 50, 60, 70, 80, 90,
        100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 2000, 3000,
        4000, 5000, 6000, 7000, 8000, 9000, 10000,
    ])
    above_10k = np.arange(15000, 100000, 5000)
    return np.concatenate((below_10k, above_10k))


class HoldoverMTIEAnalyzer():
    """Report observed Maximum Time Interval Error (MTIE) of the
    externally-measured PTP time error during holdover, as a baseline
    rather than a verdict.

    Per G.8273.2 section 7.4.2.1, the holdover MTIE mask for Class C is
    still for further study (FFS), so there is no compliance threshold to
    assert against yet. This applies the same MTIE methodology the
    locked-mode wander tests use (`ppsdpll.MaxTimeIntervalErrorAnalyzer`:
    a low-pass filter followed by `allantools.mtie`) to the holdover
    window of an externally-measured time error stream instead, and
    reports the resulting curve's statistics for future specification
    compliance once a mask for Class C is defined. See
    `HoldoverModelConservatismAnalyzer` for the related holdover-accuracy
    check that is assertable today.
    """
    id_ = 'holdover/mtie'

    def __init__(self, config, fault_timestamp):
        self._fault_timestamp = fault_timestamp
        self._transient = config.parameter('transient-period/s')
        self._min_test_duration = config.parameter('min-test-duration/s')
        self._data = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, measured_rows):
        """Collect externally-measured ('ptp4l/time-error') time-error rows"""
        data = _dataframe(measured_rows, ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))
        if not data.empty:
            data = data[data.timestamp >= self._fault_timestamp].reset_index(drop=True)
            data = data[['timestamp', 'terror']].assign(terror=data['terror'].astype(float))
        self._data = data

    def _mtie(self):
        data = self._data
        rate = TimeIntervalErrorAnalyzerBase.calculate_rate(data)
        lpf_signal = calculate_filter(data, self._transient, rate)
        (_taus, samples, _errors, _ns) = allantools.mtie(
            lpf_signal, rate=rate, data_type="phase", taus=_mtie_taus(),
        )
        return samples

    def _test(self):
        if self._result is not None:
            return
        data = self._data
        if data is None or len(data) == 0:
            (self._result, self._reason) = ('error', 'no data')
            return
        if data.iloc[-1].timestamp - data.iloc[0].timestamp < self._min_test_duration:
            (self._result, self._reason) = ('error', 'short test duration')
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        data = self._data
        if data is None or len(data) == 0:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        analysis = {'fault_timestamp': Analyzer._timestamp_from_dec(self._fault_timestamp)}
        self._test()
        if self._result is True:
            analysis['mtie'] = Analyzer._statistics(self._mtie(), 'ns')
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
