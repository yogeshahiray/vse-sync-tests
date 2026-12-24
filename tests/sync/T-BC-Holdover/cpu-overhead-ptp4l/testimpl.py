#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/cpu-overhead-ptp4l

Use a symbolic link to specify this file as the reference implementation for a test.
"""

from vse_sync_pp.parsers.ptp4l_cpu import CpuUsageParser
from vse_sync_pp.analyzers.ptp4l_cpu import CpuUsageAnalyzer
from generic_test_runner import create_test_implementation

refimpl, main = create_test_implementation(
    __file__,
    parser_class=CpuUsageParser,
    analyzer_class=CpuUsageAnalyzer
)

if __name__ == '__main__':
    main()
