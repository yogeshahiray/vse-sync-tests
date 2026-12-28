#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-Holdover/holdover-time-error-external

The upstream-PTP-loss event tested here is intentionally induced by the
test harness (stopping the jumphost's GM), not observed passively like
other KPI tests, so its timestamp is supplied via a side-channel JSON file
(written by the harness at the moment it stops the jumphost's ptp4l-gm
service) rather than derived from the collected data.

Unlike `holdover-time-error`, which uses the DPLL's own self-reported
holdover offset (a physics-based projection derived from the SUT's
characterized oscillator model), this asserts the T-BC's actual,
externally-measured output time error: the jumphost wired to a downstream
port keeps its clock GNSS-synchronized throughout the run (its GNSS
discipline is independent of the grandmaster service the harness stops),
so its free-running `ptp4l` monitor's offset measures the T-BC against
real time, not against another free-running clock. The same
HardwareConfig budget (localMaxHoldoverOffset) is asserted against - see
holdover-time-error.

The holdover window is identified from the clockClass the T-BC announces
in its downstream Announce messages (captured off the wire via tcpdump -
see cmd/e2e.sh capture_downstream_time_error): any of the configured
holdover classes other than freerun, mirroring holdover-time-error's use
of the DPLL's single HOLDOVER state.

The jumphost's free-running `ptp4l` monitor logs its own timestamps as
CLOCK_MONOTONIC (seconds since the jumphost booted), not wall-clock time,
while the Announce dump's tcpdump timestamps and the recorded fault
timestamp are wall-clock time. The test harness captures the jumphost's
wall-clock-to-monotonic offset once per run and this test adds it to
every monitor-log sample's timestamp before cross-referencing the
streams. plot.py renders both series on one line chart, with the budget
drawn in.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import json
import sys
from argparse import ArgumentParser
from decimal import Decimal
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import open_input, print_loj, config_with_overrides
from vse_sync_pp.analyzers.bc_holdover import BCHoldoverTimeErrorAnalyzer
from vse_sync_pp.parsers.tcpdump_announce_clock_class import AnnounceClockClassParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')

HARDWARE_CONFIG_OVERRIDES = {
    'localMaxHoldoverOffset': 'max-time-error/ns',
}


def refimpl(announce_input, jumphost_input, offset_input, event_input,
            hardware_config_input=None, encoding='utf-8'):
    """Execute test and return results."""
    with open_input(announce_input, encoding=encoding) as fid:
        class_rows = list(AnnounceClockClassParser().parse(fid))

    with open_input(jumphost_input, encoding=encoding) as fid:
        ptp4l_rows = list(TimeErrorParser().parse(fid))

    with open_input(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    ptp4l_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in ptp4l_rows]

    with open_input(event_input, encoding=encoding) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    config = config_with_overrides(CONFIG_PATH, hardware_config_input, HARDWARE_CONFIG_OVERRIDES)
    analyzer = BCHoldoverTimeErrorAnalyzer(config, fault_timestamp)
    analyzer.collect(class_rows, ptp4l_rows)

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
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    aparser.add_argument(
        'hardware_config_input', nargs='?', default=None,
        help="HardwareConfig holdoverParameters JSON file (optional)")
    args = aparser.parse_args()
    output = refimpl(
        args.announce_input, args.jumphost_input, args.offset_input, args.event_input,
        args.hardware_config_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
