#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""Plot data for test:

sync/T-BC-KPI/noise-transfer-bandwidth
"""

import os
import re
import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.transfer_bandwidth import NoiseTransferBandwidthAnalyzer
from vse_sync_pp.plot import (
    plot_transfer_bandwidth,
    plot_noise_transfer_offsets,
    plot_noise_transfer_phase,
)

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
    window = (parameters['min-bandwidth-hz'], parameters['max-bandwidth-hz'])

    announce_rows, monitor_rows, sweep_events = load_inputs(
        args.announce_input, args.monitor_input,
        args.offset_input, args.sweep_input)
    analyzer = NoiseTransferBandwidthAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(announce_rows, monitor_rows, sweep_events)
    # Touch the verdict first: the tone fits are computed on demand.
    analyzer.result
    analysis = analyzer.analysis or {}
    series = analyzer.plot_series()
    tones = (series or {}).get('tones') or []

    items = []

    # Per-port charts: the runner gives every per-port test case the same
    # prefix, so the port (from the monitor log's filename) keeps each
    # port's charts from overwriting the others'.
    iface = re.sub(r'\.log$', '', re.sub(r'^jumphost-ptp4l-', '',
                                         os.path.basename(args.monitor_input or '')))
    prefix = f'{args.prefix}-{iface}' if iface else args.prefix

    # Chart 1: the transfer characteristic (the verdict's evidence).
    bandwidth = analysis.get('Fitted bandwidth (Hz)')
    output = f'{prefix}-transfer.png'
    if bandwidth is not None:
        plot_transfer_bandwidth(
            output,
            analysis.get('Tone fits') or [],
            analysis.get('Fitted DC gain (dB)', 0.0),
            bandwidth,
            analysis.get('Uncertainty (Hz)'),
            window,
            title="T-BC noise transfer bandwidth (externally measured)",
        )
    else:
        plot_transfer_bandwidth(
            output, [], None, None, None, window,
            title="T-BC noise transfer bandwidth (externally measured) - no fitted data",
        )
    items.append({'path': output, 'title': "Noise transfer characteristic"})

    # Charts 2 and 3: the raw-evidence series and per-tone phase response
    # (analogs of the reference analyze_noise_transfer.py plots).
    if series is not None and tones:
        output = f'{prefix}-offsets.png'
        plot_noise_transfer_offsets(
            output, series['times'], series['offsets'], tones,
            title="Measured downstream time error through the sweep",
        )
        items.append({'path': output, 'title': "Measured time error through the sweep"})

        fitted = [tone for tone in tones if 'amplitude/ns' in tone]
        if fitted:
            output = f'{prefix}-phase.png'
            plot_noise_transfer_phase(
                output, series['times'], series['offsets'], tones,
                title="Phase-averaged response per tone (5° bins)",
            )
            items.append({'path': output, 'title': "Phase-averaged response per tone"})

    # Python exits with error code 1 on EPIPE
    if not print_loj(items):
        sys.exit(1)


if __name__ == '__main__':
    main()
