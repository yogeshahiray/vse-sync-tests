#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/noise-tolerance

Unlike most tests in this KPI family, this one reads the SUT's own daemon
log twice, with two different parsers: once for its upstream-facing port's
time-error/state series (the same series ptp4l-offset-to-grandmaster uses),
and once for its BMCA best-master-clock selection events. An optional
second file - an externally captured downstream port, as used by
downstream-master-port-time-error - is reported for context only and does
not affect the verdict.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.noise_tolerance import NoiseToleranceAnalyzer
from vse_sync_pp.parsers.ptp4l import TimeErrorParser, SelectedMasterParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(daemon_log, downstream_input=None, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(daemon_log, encoding=encoding) as fid:
        upstream_rows = list(TimeErrorParser().parse(fid))
    with open_input(daemon_log, encoding=encoding) as fid:
        master_events = list(SelectedMasterParser().parse(fid))

    downstream_rows = ()
    if downstream_input:
        with open_input(downstream_input, encoding=encoding) as fid:
            downstream_rows = list(TimeErrorParser().parse(fid))

    analyzer = NoiseToleranceAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(upstream_rows, master_events, downstream_rows=downstream_rows)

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
    aparser.add_argument(
        'downstream_input', nargs='?', default=None,
        help="optional externally captured downstream port log, for context only",
    )
    args = aparser.parse_args()
    output = refimpl(args.daemon_log, args.downstream_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
