#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/noise-transfer-passband-gain

PERF-TBC003-R2. The passband gain is the gain the T-BC applies to input
time errors it fully tracks: the DC gain of the same first-order
transfer characteristic the bandwidth test (noise-transfer-bandwidth,
PERF-TBC003-R1) fits to locate the -3 dB point. A compliant T-BC
reproduces tracked errors without amplifying them - G.8273.2 Table VI.4
caps the low-tone gain at 0.1 dB (~1.1%).

This consumes the identical inputs as the bandwidth test - one bc-noise
collection run feeds both - and shares its preconditions (complete
sweep, T-BC locked before it, per-tone lock gating, minimum fitted
tones) plus one of its own: the grid must provide passband coverage,
tones below half the fitted corner frequency, since G0 is otherwise
unconstrained by the data. The verdict is inconclusive when the fitted
gain's bootstrap uncertainty straddles the target; otherwise it passes
below the target and fails at or above it.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.transfer_bandwidth import NoiseTransferPassbandGainAnalyzer

from noise_transfer_inputs import load_inputs

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(announce_input, monitor_input, offset_input, sweep_input, encoding='utf-8'):
    """Execute test and return results."""
    announce_rows, monitor_rows, sweep_events = load_inputs(
        announce_input, monitor_input, offset_input, sweep_input, encoding=encoding)

    analyzer = NoiseTransferPassbandGainAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(announce_rows, monitor_rows, sweep_events)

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
    aparser.add_argument('announce_input', help="jumphost-captured Announce tcpdump capture file")
    aparser.add_argument('monitor_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('sweep_input', help="noise sweep event log (JSON lines)")
    args = aparser.parse_args()
    output = refimpl(args.announce_input, args.monitor_input,
                     args.offset_input, args.sweep_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
