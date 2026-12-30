#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/noise-transfer-bandwidth

The stimulus is a sequence of sinusoidal time-error tones that the test
harness injects into the PTP input via the jumphost grandmaster's
NOISE_GEN_NP management ID (see cmd/e2e.sh run_noise_transfer_sweep),
at frequencies bracketing the 0.05-0.1 Hz target window with points on
both sides. The generator adds each tone to the Sync/Follow_Up
correction field and subtracts it from Delay_Resp, so the T-BC's servo
sees pure time error while its path delay measurement stays clean, and
the harness verifies every SET response and guarantees injection-off.

The T-BC's response is measured externally: the jumphost's free-running
monitor, hardware-timestamped against the same GNSS-disciplined PHC the
transmitter references, logs the downstream port's time error at 16 Hz.
Each tone's output amplitude is recovered by a least-squares fit over
its measurement window, the per-tone gain is the ratio to the injected
amplitude, and a first-order low-pass transfer characteristic is fitted
to locate the -3 dB bandwidth by interpolation across the grid rather
than assertion at a single frequency.

Inputs: the jumphost's Announce tcpdump dump (for the locked-state
checks around the sweep), the monitor log, the jumphost
wall-clock-to-monotonic offset (the monitor logs CLOCK_MONOTONIC while
the sweep events are wall-clock), and the sweep script's JSONL event
log (the authoritative per-tone schedule: start epoch, frequency,
amplitude, recovery and dwell).

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.transfer_bandwidth import NoiseTransferBandwidthAnalyzer

from noise_transfer_inputs import load_inputs

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(announce_input, monitor_input, offset_input, sweep_input, encoding='utf-8'):
    """Execute test and return results."""
    announce_rows, monitor_rows, sweep_events = load_inputs(
        announce_input, monitor_input, offset_input, sweep_input, encoding=encoding)

    analyzer = NoiseTransferBandwidthAnalyzer(Config.from_yaml(CONFIG_PATH))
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
