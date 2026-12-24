#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/holdover-mtie

The upstream-PTP-loss event tested here is intentionally induced by the
test harness (stopping the jumphost's GM), not observed passively like
other KPI tests, so its timestamp is supplied via a side-channel JSON file
(written by the harness at the moment it stops the jumphost's ptp4l-gm
service) rather than derived from the collected data.

This reports Maximum Time Interval Error (MTIE) of the externally-measured
time error (from a jumphost wired to one of the SUT's downstream ports)
during the holdover window, as a baseline only - see
HoldoverMTIEAnalyzer for why no pass/fail verdict is defined yet.

The jumphost's free-running `ptp4l` monitor logs its own timestamps as
CLOCK_MONOTONIC (seconds since the jumphost booted), not wall-clock time,
while the upstream-PTP-loss event timestamp is wall-clock time. These only
line up once converted onto the same timeline, so a jumphost
wall-clock-to-monotonic offset (captured by the test harness alongside the
capture itself) is added to every jumphost row's timestamp first.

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
from vse_sync_pp.analyzers.holdover import HoldoverMTIEAnalyzer
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(jumphost_input, offset_input, event_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(jumphost_input, encoding=encoding) as fid:
        measured_rows = list(TimeErrorParser().parse(fid))

    with open(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    measured_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in measured_rows]

    with open(event_input, encoding=encoding) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    analyzer = HoldoverMTIEAnalyzer(Config.from_yaml(CONFIG_PATH), fault_timestamp)
    analyzer.collect(measured_rows)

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
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    args = aparser.parse_args()
    output = refimpl(args.jumphost_input, args.offset_input, args.event_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
