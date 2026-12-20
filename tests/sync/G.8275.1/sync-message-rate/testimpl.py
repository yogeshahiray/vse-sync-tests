#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

tests/sync/G.8275.1/sync-message-rate

Use a symbolic link to specify this file as the reference implementation for a test.
"""

from vse_sync_pp.parsers.ptp4l_sync_rate import SyncRateParser
from vse_sync_pp.analyzers.ptp4l_sync_rate import SyncRateAnalyzer
from generic_test_runner import create_test_implementation

refimpl, main = create_test_implementation(
    __file__,
    parser_class=SyncRateParser,
    analyzer_class=SyncRateAnalyzer
)

if __name__ == '__main__':
    main()
