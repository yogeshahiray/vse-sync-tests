#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-GM-Holdover/holdover-time-error

The GNSS-loss event tested here is intentionally induced by the test
harness, not observed passively like other KPI tests, so its timestamp is
supplied via a side-channel JSON file (written by the harness at the moment
it disables the GNSS antenna) rather than derived from the collected data.

`holdover-duration/s` and `max-time-error/ns` are overridden from the
cluster's HardwareConfig CR (localHoldoverTimeout/localMaxHoldoverOffset),
collected separately into a JSON file, when available - see
common.config_with_overrides. This verifies against the SUT's actual
configured holdover budget rather than a static guess in this test's own
config.yaml.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import json
import sys
from argparse import ArgumentParser
from decimal import Decimal
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj, config_with_overrides
from vse_sync_pp.analyzers.holdover import HoldoverTimeErrorAnalyzer
from vse_sync_pp.parsers.dpll import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')

HARDWARE_CONFIG_OVERRIDES = {
    'localHoldoverTimeout': 'holdover-duration/s',
    'localMaxHoldoverOffset': 'max-time-error/ns',
}


def refimpl(dpll_input, event_input, hardware_config_input=None, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(dpll_input, encoding=encoding) as fid:
        rows = list(TimeErrorParser().canonical(fid))

    with open(event_input, encoding=encoding) as fid:
        gnss_loss_timestamp = Decimal(str(json.load(fid)['gnss_loss_timestamp']))

    config = config_with_overrides(CONFIG_PATH, hardware_config_input, HARDWARE_CONFIG_OVERRIDES)
    analyzer = HoldoverTimeErrorAnalyzer(config, gnss_loss_timestamp)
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
    aparser.add_argument('dpll_input', help="demuxed dpll/time-error data file")
    aparser.add_argument('event_input', help="GNSS-loss event timestamp JSON file")
    aparser.add_argument(
        'hardware_config_input', nargs='?', default=None,
        help="HardwareConfig holdoverParameters JSON file (optional)")
    args = aparser.parse_args()
    output = refimpl(args.dpll_input, args.event_input, args.hardware_config_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
