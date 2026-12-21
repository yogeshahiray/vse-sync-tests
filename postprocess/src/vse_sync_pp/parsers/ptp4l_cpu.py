### SPDX-License-Identifier: GPL-2.0-or-later

"""Parse ptp4l process CPU usage samples"""

from collections import namedtuple

from .parser import (Parser, parse_timestamp)


class CpuUsageParser(Parser):
    """Parse ptp4l CPU usage samples.

    Each sample is the ptp4l process's cumulative utime/stime, in clock
    ticks, as read from /proc/<pid>/stat. The analyzer computes CPU usage
    from the delta between samples, since a single sample only gives
    cumulative usage since process start.
    """
    id_ = 'ptp4l/cpu-usage'
    elems = ('timestamp', 'pid', 'utime', 'stime')
    y_name = 'utime'
    parsed = namedtuple('Parsed', elems)

    def make_parsed(self, elems):
        if len(elems) < len(self.elems):
            raise ValueError(elems)
        timestamp = parse_timestamp(elems[0])
        pid = int(elems[1])
        utime = int(elems[2])
        stime = int(elems[3])
        return self.parsed(timestamp, pid, utime, stime)

    def parse_line(self, line):
        # samples come from a CSV file
        return self.make_parsed(line.split(','))
