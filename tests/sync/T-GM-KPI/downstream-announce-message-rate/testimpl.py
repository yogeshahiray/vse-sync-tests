#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

tests/sync/T-GM-KPI/downstream-announce-message-rate

Use a symbolic link to specify this file as the reference implementation for a test.
"""

from vse_sync_pp.parsers.tcpdump_announce import AnnounceCaptureParser
from vse_sync_pp.analyzers.ptp4l_announce_rate import ExternalAnnounceRateAnalyzer
from generic_test_runner import create_test_implementation

refimpl, main = create_test_implementation(
    __file__,
    parser_class=AnnounceCaptureParser,
    analyzer_class=ExternalAnnounceRateAnalyzer
)

if __name__ == '__main__':
    main()
