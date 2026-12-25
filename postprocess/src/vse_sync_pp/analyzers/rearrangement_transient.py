### SPDX-License-Identifier: GPL-2.0-or-later

"""Report T-BC/T-TSC PTP network rearrangement transient response
(PERF-TBC004-R1)"""

from pandas import DataFrame

from .analyzer import Analyzer
from .ptp4l import _port_dataframe
from .noise_tolerance import _master_dataframe


class RearrangementTransientAnalyzer():
    """Report baseline PTP network rearrangement transient response.

    G.8273.2 section 7.4.1.2 leaves this requirement for further study
    (FFS): there is no mask to assert against, so this never evaluates the
    reported values against a limit - it only establishes a baseline, for
    future specification compliance. As with `HoldoverMTIEAnalyzer`, a
    `True` result means a baseline was successfully collected, not that a
    requirement was met.

    The rearrangement stimulus (e.g. an upstream GM switchover, or the
    relock following a holdover/port-failover event this harness's other
    tests already exercise) is identified from the SUT's own BMCA
    best-master-clock selection events ('ptp4l/selected-master') - the
    same evidence `ptp4l/noise-tolerance` uses to detect a reference
    switch, except here every such event is a baseline instant to report
    on, not a failure condition.

    For each event, this reports the externally-measured downstream port's
    time-error excursion and the time to settle back within, and remain
    within, PERF-TBC001-R1's own steady-state max|TE| limit (not asserted
    here as pass/fail - reported as context, per the requirement's own
    text), plus the SUT's own upstream-facing servo-state timeline
    observed after the event.

    Measuring the 1PPS output's excursion, and independently calibrating
    the PTP output excursion measurement against a traceable time
    reference, both need hardware this harness does not have - see
    testspec.adoc.
    """
    id_ = 'ptp4l/rearrangement-transient'

    def __init__(self, config):
        self._settle_limit = float(config.parameter('max-time-error/ns'))
        self._output = None
        self._upstream = None
        self._events = None
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None

    def collect(self, output_rows, master_events, upstream_rows=()):
        """Collect the externally-measured downstream port's time-error
        rows, the SUT's own BMCA best-master-clock selection events, and
        (optionally) the SUT's own upstream-facing time-error rows"""
        self._output = _port_dataframe(output_rows)
        self._upstream = _port_dataframe(upstream_rows) if upstream_rows else DataFrame()
        self._events = _master_dataframe(master_events)

    def _excursion_and_settling(self, event_ts):
        """Return (excursion_ns, settling_time_s) for the output series
        from `event_ts` onward: the peak |terror| observed, and the time
        from the event until |terror| re-enters and remains within the
        configured limit for the rest of the capture (None if it never
        does, within the capture)"""
        data = self._output[self._output.timestamp >= event_ts]
        if data.empty:
            return (None, None)
        excursion = float(data.terror.abs().max())
        within = (data.terror.abs() <= self._settle_limit).reset_index(drop=True)
        settled_from = None
        for idx in range(len(within) - 1, -1, -1):
            if not within.iloc[idx]:
                break
            settled_from = idx
        if settled_from is None:
            return (excursion, None)
        settle_ts = data.iloc[settled_from].timestamp
        return (excursion, float(settle_ts - event_ts))

    def _state_timeline(self, event_ts):
        """Return the distinct servo states observed in the SUT's own
        upstream-facing series from `event_ts` onward, in order of first
        occurrence, each with its first timestamp"""
        if self._upstream.empty:
            return []
        data = self._upstream[self._upstream.timestamp >= event_ts]
        timeline = []
        seen = set()
        for _, row in data.iterrows():
            if row.state not in seen:
                seen.add(row.state)
                timeline.append({
                    'state': row.state,
                    'timestamp': Analyzer._timestamp_from_dec(row.timestamp),
                })
        return timeline

    def _test(self):
        if self._result is not None:
            return
        if self._output is None or self._output.empty:
            (self._result, self._reason) = ('error', 'no data')
            return
        if self._events is None or self._events.empty:
            (self._result, self._reason) = ('error', 'no rearrangement event observed')
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        self._test()
        data = self._output
        if data is None or data.empty:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(data.iloc[0].timestamp)
        self._duration = float(data.iloc[-1].timestamp - data.iloc[0].timestamp)
        if self._events is None or self._events.empty:
            self._analysis = {'events': []}
            return
        events = []
        for _, row in self._events.iterrows():
            (excursion, settling_time) = self._excursion_and_settling(row.timestamp)
            events.append({
                'timestamp': Analyzer._timestamp_from_dec(row.timestamp),
                'clock_id': row.clock_id,
                'excursion/ns': excursion,
                'settling_time/s': settling_time,
                'settling_limit/ns': self._settle_limit,
                'state_timeline': self._state_timeline(row.timestamp),
            })
        self._analysis = {'events': events}

    @property
    def result(self):
        """The result from this analyzer's test of the collected data"""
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
