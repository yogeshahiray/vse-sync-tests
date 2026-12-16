### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse phc2sys log messages"""

import re
from collections import namedtuple

from .parser import (Parser, parse_decimal)


class TimeErrorParser(Parser):
    """Parse time error from a phc2sys log message

    With linuxptp-daemon's `logReduce: enhanced` setting, phc2sys's
    per-sample 'CLOCK_REALTIME phc offset ...' lines are suppressed in
    favour of a periodic 'phc offset summary: ...' line which carries no
    state field of its own. The daemon separately logs its own state
    tracking as 'state updated for phc2sys =sN' lines interleaved with the
    (suppressed) per-sample output. This parser tracks the most recently
    seen such state and attaches it to each summary line, so that loss of
    lock is still detected: if no state has been seen yet, the summary is
    treated as not locked rather than silently assumed to be locked.

    A summary line also aggregates many real phc2sys clock updates (its
    `cnt=`) into the single reported row: `cnt` carries this count (1 for
    an ordinary per-sample line) so that analyzers can judge how much
    underlying data a row represents, rather than assuming one row is one
    sample.
    """
    id_ = 'phc2sys/time-error'
    elems = ('timestamp', 'terror', 'state', 'delay', 'cnt')
    y_name = 'terror'
    parsed = namedtuple('Parsed', elems)

    UNKNOWN_STATE = 'unknown'

    @staticmethod
    def build_regexp():
        """Return a regular expression string for parsing phc2sys log file lines"""
        return r'\s'.join((r'^phc2sys'
                          + r'\[([1-9][0-9]*\.[0-9]{3})\]:'  # timestamp
                          + r'(?:\s\[ptp4l\.\d\..*\])?',  # configuration file name
                            r'CLOCK_REALTIME phc offset\s*',
                            r'(-?[0-9]+)', # time error
                            r'(\S+)', # state
                            r'freq\s*',
                            r'([-+]?[0-9]+)', # frequency error
                            r'delay\s*',
                            r'(-?[0-9]+)' # delay
                          + r'\s*.*$'))

    @staticmethod
    def build_summary_regexp():
        """Return a regular expression string for parsing phc2sys summary log lines"""
        return r'\s'.join((r'^phc2sys'
                          + r'\[([1-9][0-9]*\.[0-9]{3})\]:'  # timestamp
                          + r'(?:\s\[ptp4l\.\d\..*\])?',  # configuration file name
                            r'phc offset summary:',
                            r'cnt=(\d+),', # samples aggregated into this summary
                            r'min=(-?[0-9]+),', # minimum time error in window
                            r'max=(-?[0-9]+),' # maximum time error in window
                          + r'.*$'))

    @staticmethod
    def build_state_regexp():
        """Return a regular expression string for the daemon's own phc2sys state log line"""
        return r'state updated for phc2sys\s*=\s*(\S+)'

    def __init__(self):
        super().__init__()
        self._regexp = re.compile(self.build_regexp())
        self._summary_regexp = re.compile(self.build_summary_regexp())
        self._state_regexp = re.compile(self.build_state_regexp())
        self._last_state = self.UNKNOWN_STATE

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_decimal(elems[0])
        terror = int(elems[1])
        state = str(elems[2])
        delay = int(elems[3])
        cnt = int(elems[4])
        return self.parsed(timestamp, terror, state, delay, cnt)

    def parse_line(self, line):
        matched = self._regexp.match(line)
        if matched:
            return self.make_parsed((
                matched.group(1),
                matched.group(2),
                matched.group(3),
                matched.group(5),
                1,
            ))
        matched = self._summary_regexp.match(line)
        if matched:
            (timestamp, cnt, min_, max_) = (
                matched.group(1), int(matched.group(2)),
                int(matched.group(3)), int(matched.group(4)),
            )
            # preserve the larger-magnitude extreme of the summarized window
            terror = min_ if abs(min_) >= abs(max_) else max_
            return self.make_parsed((timestamp, terror, self._last_state, 0, cnt))
        matched = self._state_regexp.search(line)
        if matched:
            self._last_state = matched.group(1)
        return None
