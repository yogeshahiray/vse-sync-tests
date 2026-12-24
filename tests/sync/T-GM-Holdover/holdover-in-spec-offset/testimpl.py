#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-GM-Holdover/holdover-in-spec-offset

This test cross-references two independently-collected streams (the PMC
clockClass series and the DPLL's self-reported offset), so it does not fit
the single-input-file generic test runner.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.holdover import HoldoverInSpecOffsetAnalyzer
from vse_sync_pp.parsers.pmc import ClockClassParser
from vse_sync_pp.parsers.dpll import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(phc_input, dpll_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(phc_input, encoding=encoding) as fid:
        pmc_rows = list(ClockClassParser().canonical(fid))

    with open_input(dpll_input, encoding=encoding) as fid:
        dpll_rows = list(TimeErrorParser().canonical(fid))

    analyzer = HoldoverInSpecOffsetAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(pmc_rows, dpll_rows)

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
    aparser.add_argument('dpll_input', help="demuxed dpll/time-error data file")
    args = aparser.parse_args()
    output = refimpl(args.phc_input, args.dpll_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
