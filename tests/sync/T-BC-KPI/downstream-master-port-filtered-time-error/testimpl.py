#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/downstream-master-port-filtered-time-error

From the same externally-captured sequence as
downstream-master-port-time-error (R1), this applies a first-order 0.1Hz
low-pass filter and checks the peak absolute filtered time error (max|TEL|)
against the G.8273.2 Table 7-2 limit - a limit that only applies to Class D.
The compliance class the T-BC is declared to meet is supplied via a side-
channel JSON file (read from the applied PtpConfig's ptpSettings, or a
campaign-setup fallback, by the test harness), not derived from the
captured data itself. See FilteredDownstreamTimeErrorAnalyzer for the
per-class verdict rule.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import json
import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.ptp4l import FilteredDownstreamTimeErrorAnalyzer
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(jumphost_input, compliance_class_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(jumphost_input, encoding=encoding) as fid:
        rows = list(TimeErrorParser().parse(fid))

    with open(compliance_class_input, encoding=encoding) as fid:
        declared_class = json.load(fid).get('compliance_class')

    analyzer = FilteredDownstreamTimeErrorAnalyzer(Config.from_yaml(CONFIG_PATH), declared_class)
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
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('compliance_class_input', help="declared T-BC compliance class JSON file")
    args = aparser.parse_args()
    output = refimpl(args.jumphost_input, args.compliance_class_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
