#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-GM-Holdover/holdover-performance-metrics-external

This test cross-references three independently-collected inputs (the SUT's
self-reported PMC clockClass series, a jumphost-captured downstream ptp4l
monitor log, and the GNSS-loss event timestamp written by the test harness),
so it does not fit the single-input-file generic test runner.

The jumphost's free-running `ptp4l` monitor logs timestamps as
CLOCK_MONOTONIC (seconds since the jumphost booted), not wall-clock time,
but the clockClass series is timestamped in the SUT's absolute (epoch) time.
These two streams only line up once converted onto the same timeline, so a
jumphost wall-clock-to-monotonic offset (captured by the test harness
alongside the capture itself) is added to every jumphost row's timestamp
before the two streams are cross-referenced.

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
from vse_sync_pp.analyzers.holdover import ExternalHoldoverPerformanceAnalyzer
from vse_sync_pp.parsers.pmc import ClockClassParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(phc_input, jumphost_input, offset_input, event_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(phc_input, encoding=encoding) as fid:
        pmc_rows = list(ClockClassParser().canonical(fid))

    with open_input(jumphost_input, encoding=encoding) as fid:
        ptp4l_rows = list(TimeErrorParser().parse(fid))

    with open(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    ptp4l_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in ptp4l_rows]

    with open(event_input, encoding=encoding) as fid:
        gnss_loss_timestamp = Decimal(str(json.load(fid)['gnss_loss_timestamp']))

    analyzer = ExternalHoldoverPerformanceAnalyzer(Config.from_yaml(CONFIG_PATH), gnss_loss_timestamp)
    analyzer.collect(pmc_rows, ptp4l_rows)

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
    aparser.add_argument('phc_input', help="demuxed phc/gm-settings data file")
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="GNSS-loss event timestamp JSON file")
    args = aparser.parse_args()
    output = refimpl(args.phc_input, args.jumphost_input, args.offset_input, args.event_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
