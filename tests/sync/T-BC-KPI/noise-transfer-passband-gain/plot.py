#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""Plot data for test:

sync/T-BC-KPI/noise-transfer-passband-gain
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.transfer_bandwidth import NoiseTransferPassbandGainAnalyzer
from vse_sync_pp.plot import plot_transfer_bandwidth

from noise_transfer_inputs import load_inputs

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def main():
    """Plot test data and print files output as JSON to stdout.

    To generate an image file, supply the output image prefix (path and stem)
    followed by exactly the same command line args as supplied to the reference
    implementation.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument('prefix', help="output image prefix")
    aparser.add_argument('announce_input', help="jumphost-captured Announce tcpdump capture file")
    aparser.add_argument('monitor_input', help="jumphost downstream ptp4l monitor log file")
    aparser.add_argument('offset_input', help="jumphost wall-clock-to-monotonic offset JSON file")
    aparser.add_argument('sweep_input', help="noise sweep event log (JSON lines)")
    args = aparser.parse_args()

    with open(CONFIG_PATH, encoding='utf-8') as fid:
        parameters = yaml.safe_load(fid).get('parameters') or {}
    limit = parameters['max-passband-gain/db']

    announce_rows, monitor_rows, sweep_events = load_inputs(
        args.announce_input, args.monitor_input,
        args.offset_input, args.sweep_input)
    analyzer = NoiseTransferPassbandGainAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(announce_rows, monitor_rows, sweep_events)
    # Touch the verdict first: the tone fits are computed on demand.
    analyzer.result
    analysis = analyzer.analysis or {}
    # The verdict's limit is the Table VI.4 allowance-adjusted one; draw
    # the clean limit alongside it when they differ.
    adjusted = analysis.get('Adjusted max passband gain (dB)', limit)
    clean = analysis.get('Clean max passband gain (dB)', limit)

    output = f'{args.prefix}.png'
    plot_transfer_bandwidth(
        output,
        analysis.get('Tone fits') or [],
        analysis.get('Fitted DC gain (dB)'),
        analysis.get('Fitted bandwidth (Hz)'),
        None,
        None,
        title="T-BC noise transfer passband gain (externally measured)",
        passband_limit_db=adjusted,
        clean_passband_limit_db=clean,
    )
    item = {
        'path': output,
        'title': "Noise transfer characteristic with passband gain target",
    }
    # Python exits with error code 1 on EPIPE
    if not print_loj([item]):
        sys.exit(1)


if __name__ == '__main__':
    main()
