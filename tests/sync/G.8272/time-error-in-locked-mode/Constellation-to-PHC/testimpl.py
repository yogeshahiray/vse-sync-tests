#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/G.8272/time-error-in-locked-mode/Constellation-to-PHC

Combines GNSS receiver, DPLL and PHC stage time error into the end-to-end
time error of the T-GM's PHC output relative to the GNSS-disciplined UTC
reference, i.e. the full observation chain from the GNSS constellation to
the PHC.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.chain import ChainedTimeErrorAnalyzer
from vse_sync_pp.parsers.gnss import TimeErrorParser as GnssParser
from vse_sync_pp.parsers.dpll import TimeErrorParser as DpllParser
from vse_sync_pp.parsers.ts2phc import TimeErrorParser as PhcParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(gnss_input, dpll_input, phc_input, interface, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(gnss_input, encoding=encoding) as fid:
        gnss_rows = list(GnssParser().canonical(fid))
    with open_input(dpll_input, encoding=encoding) as fid:
        dpll_rows = list(DpllParser().canonical(fid))
    with open_input(phc_input, encoding=encoding) as fid:
        phc_rows = list(PhcParser(interface).parse(fid))

    analyzer = ChainedTimeErrorAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(gnss_rows, dpll_rows, phc_rows)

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
    aparser.add_argument('gnss_input', help="GNSS receiver demuxed data file")
    aparser.add_argument('dpll_input', help="DPLL demuxed data file")
    aparser.add_argument('phc_input', help="linuxptp-daemon log file")
    aparser.add_argument('interface', nargs='+', help="interface identifier(s) to capture")
    args = aparser.parse_args()
    output = refimpl(args.gnss_input, args.dpll_input, args.phc_input, args.interface)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
