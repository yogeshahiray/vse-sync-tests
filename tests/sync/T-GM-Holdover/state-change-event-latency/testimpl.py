#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-GM-Holdover/state-change-event-latency

Use a symbolic link to specify this file as the reference implementation for a test.
"""

from vse_sync_pp.parsers.cloudevent import EventLatencyParser
from vse_sync_pp.analyzers.cloudevent import EventLatencyAnalyzer
from generic_test_runner import create_test_implementation

refimpl, main = create_test_implementation(
    __file__,
    parser_class=EventLatencyParser,
    analyzer_class=EventLatencyAnalyzer
)

if __name__ == '__main__':
    main()
