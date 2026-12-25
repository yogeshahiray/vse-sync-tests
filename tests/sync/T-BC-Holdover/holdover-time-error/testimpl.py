#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/holdover-time-error

The upstream-PTP-loss event tested here is intentionally induced by the
test harness (stopping the jumphost's GM), not observed passively like
other KPI tests, so its timestamp is supplied via a side-channel JSON file
(written by the harness at the moment it stops the jumphost's ptp4l-gm
service) rather than derived from the collected data.

This reuses T-GM's HoldoverTimeErrorAnalyzer unchanged: the DPLL's
self-reported holdover offset (a physics-based projection derived from its
characterized oscillator model) doesn't depend on the node's role as T-GM
or T-BC - it is the same hardware/model regardless of what feeds its
upstream reference.

This T-BC's HardwareConfig CR declares an offset-based holdover budget
(localHoldoverTimeout == 0, localMaxHoldoverOffset > 0), unlike a typical
T-GM's time-based one - see HoldoverTimeErrorAnalyzer. Only
`max-time-error/ns` is overridden from that CR (collected separately into a
JSON file - see common.config_with_overrides); `holdover-duration/s` is not
in this test's config.yaml at all, so this verifies whatever holdover data
was actually captured, with no minimum duration required first.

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
    'localMaxHoldoverOffset': 'max-time-error/ns',
}


def refimpl(dpll_input, event_input, hardware_config_input=None, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(dpll_input, encoding=encoding) as fid:
        rows = list(TimeErrorParser().canonical(fid))

    with open(event_input, encoding=encoding) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    config = config_with_overrides(CONFIG_PATH, hardware_config_input, HARDWARE_CONFIG_OVERRIDES)
    analyzer = HoldoverTimeErrorAnalyzer(config, fault_timestamp)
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
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    aparser.add_argument(
        'hardware_config_input', nargs='?', default=None,
        help="HardwareConfig holdoverParameters JSON file (optional)")
    args = aparser.parse_args()
    output = refimpl(args.dpll_input, args.event_input, args.hardware_config_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
