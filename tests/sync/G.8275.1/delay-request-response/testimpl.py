#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

tests/sync/G.8275.1/delay-request-response

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.delay_response import DelayResponseAnalyzer
from vse_sync_pp.parsers.ptp4l_delay_req import DelayReqParser
from vse_sync_pp.parsers.ptp4l_delay_resp import DelayRespParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(delay_req_input, delay_resp_input, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(delay_req_input, encoding=encoding) as fid:
        delay_req_rows = list(DelayReqParser().canonical(fid))
    with open_input(delay_resp_input, encoding=encoding) as fid:
        delay_resp_rows = list(DelayRespParser().canonical(fid))

    analyzer = DelayResponseAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(delay_req_rows, delay_resp_rows)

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
    aparser.add_argument('delay_req_input', help="Delay_Req demuxed data file")
    aparser.add_argument('delay_resp_input', help="Delay_Resp demuxed data file")
    args = aparser.parse_args()
    output = refimpl(args.delay_req_input, args.delay_resp_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
