### SPDX-License-Identifier: GPL-2.0-or-later

"""Analyze whether PTP Delay_Req messages are answered with Delay_Resp"""

from .analyzer import Analyzer


class DelayResponseAnalyzer():
    """Analyze whether the PTP engine answers Delay_Req messages from
    downstream clients, per the end-to-end delay mechanism mandated by
    G.8275.1.

    Every Delay_Req observed from a downstream client must be answered by a
    matching Delay_Resp, correlated by the requester's PortIdentity and the
    message's sequence ID (rather than sequence ID alone, since multiple
    downstream clients could in principle share the sequence ID space).

    Only the presence of a matching response is checked: neither response
    latency nor the correctness of the delay value a response reports is in
    scope.
    """
    id_ = 'ptp4l/delay-response'

    def __init__(self, config):
        self._min_test_duration = config.parameter('min-test-duration/s')
        self._min_requests = config.parameter('min-requests')
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None
        self._requests = []
        self._responses = []

    def collect(self, delay_req_rows, delay_resp_rows):
        """Collect parsed Delay_Req and Delay_Resp rows"""
        self._requests = sorted(delay_req_rows, key=lambda row: row.timestamp)
        self._responses = sorted(delay_resp_rows, key=lambda row: row.timestamp)

    def _candidates(self):
        """Return requests that had time left in the capture window for a
        response to arrive and be captured.

        Requests issued after the last captured response are excluded: the
        window simply ended before their response could be captured, so
        there is no way to fairly judge them as answered or not -- without
        this, every capture's last handful of in-flight requests would be
        misreported as unanswered.
        """
        if not self._responses:
            return list(self._requests)
        cutoff = self._responses[-1].timestamp
        return [row for row in self._requests if row.timestamp <= cutoff]

    def _unanswered(self):
        responded = {(row.requester, row.seq) for row in self._responses}
        return [row for row in self._candidates() if (row.requester, row.seq) not in responded]

    def _test(self):
        if self._result is not None:
            return
        if not self._requests:
            (self._result, self._reason) = ('error', 'no data')
            return
        duration = float(self._requests[-1].timestamp - self._requests[0].timestamp)
        if duration < self._min_test_duration:
            (self._result, self._reason) = (False, 'short test duration')
            return
        if len(self._requests) < self._min_requests:
            (self._result, self._reason) = (False, 'insufficient samples')
            return
        unanswered = self._unanswered()
        if unanswered:
            requesters = sorted({row.requester for row in unanswered})
            self._result = False
            self._reason = (
                f'{len(unanswered)} of {len(self._requests)} Delay_Req unanswered '
                f'(from: {", ".join(requesters)})'
            )
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        if not self._requests:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(self._requests[0].timestamp)
        self._duration = float(self._requests[-1].timestamp - self._requests[0].timestamp)
        self._analysis = {
            'requesters': sorted({row.requester for row in self._requests}),
            'requests': len(self._requests),
            'responses': len(self._responses),
            'unanswered': len(self._unanswered()),
            'trailing-excluded': len(self._requests) - len(self._candidates()),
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


class ExternalDelayResponseAnalyzer():
    """Analyze whether the PTP engine answers Delay_Req messages from
    downstream clients, externally measured.

    Equivalent intent to `DelayResponseAnalyzer`, but measured from a
    jumphost's own Delay_Req/Delay_Resp captures rather than the SUT's
    PortIdentity/sequence-ID-tagged event logs.

    The jumphost is the sole requester on the physical link it captures, so
    each Delay_Req is checked for a following Delay_Resp arriving before
    the next outgoing Delay_Req, rather than matched by PortIdentity and
    sequence ID: `tcpdump`'s text decode does not expose Delay_Req's
    sequence ID field in this environment, and matching by PortIdentity or
    sequence ID would add no value on a link with a single requester
    anyway, since at most one request can be outstanding at a time.

    Only the presence of a matching response is checked: neither response
    latency nor the correctness of the delay value a response reports is
    in scope.
    """
    id_ = 'ptp4l/external-delay-response'

    def __init__(self, config):
        self._min_test_duration = config.parameter('min-test-duration/s')
        self._min_requests = config.parameter('min-requests')
        self._result = None
        self._reason = None
        self._timestamp = None
        self._duration = None
        self._analysis = None
        self._requests = []
        self._responses = []

    def collect(self, delay_req_rows, delay_resp_rows):
        """Collect parsed Delay_Req and Delay_Resp rows"""
        self._requests = sorted(delay_req_rows, key=lambda row: row.timestamp)
        self._responses = sorted(delay_resp_rows, key=lambda row: row.timestamp)

    def _candidates(self):
        """Return requests that had time left in the capture window for a
        response to arrive and be captured.

        Requests issued after the last captured response are excluded: the
        window simply ended before their response could be captured, so
        there is no way to fairly judge them as answered or not -- without
        this, every capture's last handful of in-flight requests would be
        misreported as unanswered.
        """
        if not self._responses:
            return list(self._requests)
        cutoff = self._responses[-1].timestamp
        return [row for row in self._requests if row.timestamp <= cutoff]

    def _answered(self, index):
        """Return whether the request at `index` has a Delay_Resp
        timestamped between it and the next outgoing request (or the end
        of the capture, for the last request)."""
        start = self._requests[index].timestamp
        end = (
            self._requests[index + 1].timestamp
            if index + 1 < len(self._requests)
            else None
        )
        for resp in self._responses:
            if resp.timestamp < start:
                continue
            if end is not None and resp.timestamp >= end:
                break
            return True
        return False

    def _unanswered(self):
        if not self._responses:
            return list(self._requests)
        cutoff = self._responses[-1].timestamp
        return [
            row for (index, row) in enumerate(self._requests)
            if row.timestamp <= cutoff and not self._answered(index)
        ]

    def _test(self):
        if self._result is not None:
            return
        if not self._requests:
            (self._result, self._reason) = ('error', 'no data')
            return
        duration = float(self._requests[-1].timestamp - self._requests[0].timestamp)
        if duration < self._min_test_duration:
            (self._result, self._reason) = (False, 'short test duration')
            return
        if len(self._requests) < self._min_requests:
            (self._result, self._reason) = (False, 'insufficient samples')
            return
        unanswered = self._unanswered()
        if unanswered:
            self._result = False
            self._reason = f'{len(unanswered)} of {len(self._requests)} Delay_Req unanswered'
            return
        (self._result, self._reason) = (True, None)

    def _explain(self):
        if self._analysis is not None:
            return
        if not self._requests:
            self._analysis = {}
            return
        self._timestamp = Analyzer._timestamp_from_dec(self._requests[0].timestamp)
        self._duration = float(self._requests[-1].timestamp - self._requests[0].timestamp)
        self._analysis = {
            'requests': len(self._requests),
            'responses': len(self._responses),
            'unanswered': len(self._unanswered()),
            'trailing-excluded': len(self._requests) - len(self._candidates()),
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
