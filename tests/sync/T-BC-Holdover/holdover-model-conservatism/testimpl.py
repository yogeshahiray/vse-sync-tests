#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/holdover-model-conservatism

The upstream-PTP-loss event tested here is intentionally induced by the
test harness (stopping the jumphost's GM), not observed passively like
other KPI tests, so its timestamp is supplied via a side-channel JSON file
(written by the harness at the moment it stops the jumphost's ptp4l-gm
service) rather than derived from the collected data.

This cross-references the SUT's own self-reported ('modelled') DPLL
holdover time error against an independent, externally-measured time error
from a jumphost wired to one of the SUT's downstream ports, pairing each
modelled sample with its nearest externally-measured sample. See
HoldoverModelConservatismAnalyzer for why this comparison - not a fixed
numeric target - is the assertable-today part of a holdover accuracy
requirement whose G.8273.2 Class C MTIE mask is otherwise still FFS.

The jumphost's free-running `ptp4l` monitor logs its own timestamps as
CLOCK_MONOTONIC (seconds since the jumphost booted), not wall-clock time,
but the DPLL time-error series is timestamped in the SUT's absolute
(epoch) time. These two streams only line up once converted onto the same
timeline, so a jumphost wall-clock-to-monotonic offset (captured by the
test harness alongside the capture itself) is added to every jumphost
row's timestamp before the two streams are cross-referenced.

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
from vse_sync_pp.analyzers.holdover import HoldoverModelConservatismAnalyzer
from vse_sync_pp.parsers.dpll import TimeErrorParser as DpllTimeErrorParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser as Ptp4lTimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(dpll_input, jumphost_input, offset_input, event_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(dpll_input, encoding=encoding) as fid:
        modelled_rows = list(DpllTimeErrorParser().canonical(fid))

    with open_input(jumphost_input, encoding=encoding) as fid:
        measured_rows = list(Ptp4lTimeErrorParser().parse(fid))

    with open(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    measured_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in measured_rows]

    with open(event_input, encoding=encoding) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    analyzer = HoldoverModelConservatismAnalyzer(Config.from_yaml(CONFIG_PATH), fault_timestamp)
    analyzer.collect(modelled_rows, measured_rows)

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
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    args = aparser.parse_args()
    output = refimpl(args.dpll_input, args.jumphost_input, args.offset_input, args.event_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
