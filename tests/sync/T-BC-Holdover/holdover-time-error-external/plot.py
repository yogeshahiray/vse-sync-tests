#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""Plot data for test:

sync/T-BC-Holdover/holdover-time-error-external
"""

import json
import sys
from argparse import ArgumentParser
from decimal import Decimal
from os.path import join as joinpath, dirname

from vse_sync_pp.common import open_input, print_loj, config_with_overrides
from vse_sync_pp.parsers.tcpdump_announce_clock_class import AnnounceClockClassParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser
from vse_sync_pp.plot import plot_holdover_time_error

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')

HARDWARE_CONFIG_OVERRIDES = {
    'localMaxHoldoverOffset': 'max-time-error/ns',
}


def main():
    """Plot test data and print files output as JSON to stdout.

    To generate an image file, supply the output image prefix (path and stem)
    followed by exactly the same command line args as supplied to the reference
    implementation.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument('prefix', help="output image prefix")
    aparser.add_argument('announce_input', help="jumphost-captured Announce tcpdump capture file")
    aparser.add_argument('jumphost_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('event_input', help="jumphost PTP-loss event timestamp JSON file")
    aparser.add_argument(
        'hardware_config_input', nargs='?', default=None,
        help="HardwareConfig holdoverParameters JSON file (optional)")
    args = aparser.parse_args()

    with open_input(args.announce_input) as fid:
        classes = [(row.timestamp, row.clock_class) for row in AnnounceClockClassParser().parse(fid)]

    with open_input(args.jumphost_input) as fid:
        offsets = [(row.timestamp, row.terror) for row in TimeErrorParser().parse(fid)]

    with open_input(args.offset_input) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    offsets = [(timestamp + epoch_offset, terror) for (timestamp, terror) in offsets]

    with open_input(args.event_input) as fid:
        fault_timestamp = Decimal(str(json.load(fid)['jumphost_ptp_loss_timestamp']))

    config = config_with_overrides(CONFIG_PATH, args.hardware_config_input, HARDWARE_CONFIG_OVERRIDES)

    output = f'{args.prefix}.png'
    plot_holdover_time_error(
        output, offsets, classes, fault_timestamp,
        title="T-BC holdover time error (externally measured) vs budget",
        budget=config.parameter('max-time-error/ns'),
    )
    item = {
        'path': output,
        'title': "T-BC holdover time error (externally measured)",
    }
    # Python exits with error code 1 on EPIPE
    if not print_loj([item]):
        sys.exit(1)


if __name__ == '__main__':
    main()
