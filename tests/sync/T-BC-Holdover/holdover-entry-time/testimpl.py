#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/holdover-entry-time

The upstream-PTP-loss event tested here is intentionally induced by the
test harness (stopping the jumphost's GM), not observed passively like
other KPI tests, so its timestamp is supplied via a side-channel JSON file
(written by the harness at the moment it stops the jumphost's ptp4l-gm
service) rather than derived from the collected data.

The clockClass series is captured externally off the wire: the jumphost
dumps the T-BC's downstream Announce messages via tcpdump (see cmd/e2e.sh
capture_downstream_time_error) - exactly what a downstream peer would see
- rather than the SUT's own GRANDMASTER_SETTINGS_NP, which reflects
local-GM settings, not what a boundary clock is actually relaying
downstream. The Announce dump's timestamps come from tcpdump itself (the
jumphost's own wall clock, which stays GNSS-synchronized throughout the
run), so they already share a timeline with the recorded fault timestamp.

The externally-measured downstream time error stream, from the jumphost's
free-running ptp4l monitor on the same port, is cross-referenced against
those transitions so the analysis reports the real measured offset at
which each clockClass change happens. That monitor logs its own
timestamps as CLOCK_MONOTONIC (seconds since the jumphost booted), so the
jumphost's wall-clock-to-monotonic offset (captured by the test harness
alongside the capture itself) is added to every sample's timestamp
first. plot.py renders both series on one line chart.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import json
import sys
from argparse import ArgumentParser
from decimal import Decimal
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.bc_holdover import BCHoldoverEntryTimeAnalyzer
from vse_sync_pp.parsers.tcpdump_announce_clock_class import AnnounceClockClassParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(announce_input, jumphost_input, offset_input, event_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(announce_input, encoding=encoding) as fid:
        class_rows = list(AnnounceClockClassParser().parse(fid))

    with open_input(jumphost_input, encoding=encoding) as fid:
        ptp4l_rows = list(TimeErrorParser().parse(fid))

    with open_input(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    ptp4l_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in ptp4l_rows]

    with open_input(event_input, encoding=encoding) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    analyzer = BCHoldoverEntryTimeAnalyzer(Config.from_yaml(CONFIG_PATH), fault_timestamp)
    analyzer.collect(class_rows, ptp4l_rows)

    with open(CONFIG_PATH, encoding='utf-8') as fid:
        display_name = yaml.safe_load(fid).get('display_name', '')

    return {
        'result': analyzer.result,
        'reason': analyzer.reason,
        'timestamp': analyzer.timestamp,
        'duration': analyzer.duration,
        'analysis': analyzer.analysis,
        'pdf_display_name': display_name,
    }


def main():
    """Run this test and print test output as JSON to stdout"""
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument('announce_input', help="jumphost-captured Announce tcpdump capture file")
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    args = aparser.parse_args()
    output = refimpl(args.announce_input, args.jumphost_input, args.offset_input, args.event_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
