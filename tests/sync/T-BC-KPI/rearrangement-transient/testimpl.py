#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/rearrangement-transient

Reads the SUT's own daemon log twice - once for its BMCA best-master-clock
selection events (each one a rearrangement instant to baseline around),
once for its own upstream-facing servo-state timeline - and an externally
captured downstream port log (the same capture
downstream-master-port-time-error uses) for the PTP output excursion.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.rearrangement_transient import RearrangementTransientAnalyzer
from vse_sync_pp.parsers.ptp4l import TimeErrorParser, SelectedMasterParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(daemon_log, downstream_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(daemon_log, encoding=encoding) as fid:
        master_events = list(SelectedMasterParser().parse(fid))
    with open_input(daemon_log, encoding=encoding) as fid:
        upstream_rows = list(TimeErrorParser().parse(fid))
    with open_input(downstream_input, encoding=encoding) as fid:
        output_rows = list(TimeErrorParser().parse(fid))

    analyzer = RearrangementTransientAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(output_rows, master_events, upstream_rows=upstream_rows)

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
    aparser.add_argument('daemon_log', help="the SUT's own linuxptp daemon log")
    aparser.add_argument('downstream_input', help="externally captured downstream port log")
    args = aparser.parse_args()
    output = refimpl(args.daemon_log, args.downstream_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
