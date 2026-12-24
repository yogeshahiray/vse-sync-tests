#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/downstream-master-port-relative-dynamic-time-error

Like downstream-master-port-relative-constant-time-error (cTER), this test
needs every PTP output port's capture at once, not one capture per test
instance: relative dTERL (MTIE) is a quantity between port pairs, measured
from simultaneous per-port jumphost captures that already share one time
base (see capture_downstream_time_error() in cmd/e2e.sh). Each positional
argument is an `iface=logfile` pair identifying which port a capture
belongs to.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.ptp4l import RelativeDynamicTimeErrorAnalyzer
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(ports, encoding='utf-8'):
    """Execute test and return results."""
    port_rows = {}
    for port_arg in ports:
        (iface, path) = port_arg.split('=', 1)
        with open_input(path, encoding=encoding) as fid:
            port_rows[iface] = list(TimeErrorParser().parse(fid))

    analyzer = RelativeDynamicTimeErrorAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(port_rows)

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
    aparser.add_argument(
        'ports', nargs='+',
        help="iface=logfile pairs, one per PTP output port under test",
    )
    args = aparser.parse_args()
    output = refimpl(args.ports)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
