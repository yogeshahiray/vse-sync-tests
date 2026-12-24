#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-GM-Holdover/holdover-clock-class

The GNSS-loss event tested here is intentionally induced by the test
harness, not observed passively like other KPI tests, so its timestamp is
supplied via a side-channel JSON file (written by the harness at the moment
it disables the GNSS antenna) rather than derived from the collected data.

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
from vse_sync_pp.analyzers.holdover import HoldoverClockClassAnalyzer
from vse_sync_pp.parsers.pmc import ClockClassParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(phc_input, event_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(phc_input, encoding=encoding) as fid:
        rows = list(ClockClassParser().canonical(fid))

    with open(event_input, encoding=encoding) as fid:
        gnss_loss_timestamp = Decimal(str(json.load(fid)['gnss_loss_timestamp']))

    analyzer = HoldoverClockClassAnalyzer(Config.from_yaml(CONFIG_PATH), gnss_loss_timestamp)
    analyzer.collect(*rows)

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
    aparser.add_argument('event_input', help="GNSS-loss event timestamp JSON file")
    args = aparser.parse_args()
    output = refimpl(args.phc_input, args.event_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
