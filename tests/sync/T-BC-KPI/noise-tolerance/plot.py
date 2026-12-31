#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""Plot data for test:

sync/T-BC-KPI/noise-tolerance
"""

import os
import re
import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.noise_tolerance import NoiseToleranceAnalyzer
from vse_sync_pp.plot import (
    plot_noise_tolerance_output,
    plot_noise_tolerance_evidence,
    plot_noise_tolerance_clock_class,
)

from noise_transfer_inputs import load_tolerance_inputs

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def main():
    """Plot test data and print files output as JSON to stdout.

    To generate an image file, supply the output image prefix (path and stem)
    followed by exactly the same command line args as supplied to the reference
    implementation.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument('prefix', help="output image prefix")
    aparser.add_argument('daemon_log', help="the SUT's own linuxptp daemon log")
    aparser.add_argument(
        'downstream_input', nargs='?', default=None,
        help="optional externally captured downstream port log",
    )
    aparser.add_argument(
        'announce_input', nargs='?', default=None,
        help="optional jumphost-captured Announce tcpdump capture file",
    )
    aparser.add_argument(
        'cloud_input', nargs='?', default=None,
        help="optional demuxed cloud-event-proxy log",
    )
    aparser.add_argument(
        'sweep_input', nargs='?', default=None,
        help="optional noise sweep event log (JSON lines)",
    )
    aparser.add_argument(
        'offset_input', nargs='?', default=None,
        help="optional jumphost wall-clock-to-monotonic offset JSON file",
    )
    args = aparser.parse_args()

    (upstream_rows, master_events, downstream_rows, announce_rows,
     cloud_event_rows, sweep_events, _transition_rows) = load_tolerance_inputs(
        args.daemon_log, args.downstream_input, args.announce_input,
        args.cloud_input, args.sweep_input, args.offset_input)

    analyzer = NoiseToleranceAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(upstream_rows, master_events, downstream_rows=downstream_rows,
                     announce_rows=announce_rows, cloud_event_rows=cloud_event_rows,
                     sweep_events=sweep_events)
    # Touch the verdict first: the stimulus fits are computed on demand.
    analyzer.result
    analysis = analyzer.analysis or {}
    steps = analysis.get('Stimulus evidence per step') or []

    tones = sorted(
        (event for event in sweep_events if event.get('event') == 'tone'),
        key=lambda event: float(event['epoch']))
    sweep_start = float(tones[0]['epoch']) if tones else None

    # Merge the sweep's per-step schedule (wall-clock start epochs) with
    # the fitted amplitudes into one sweep-relative record list.
    merged = [
        {
            'start/s': float(tone['epoch']) - sweep_start,
            'Dwell (s)': step['Dwell (s)'],
            'Frequency (Hz)': step['Frequency (Hz)'],
            'Configured peak (ns)': step['Configured peak (ns)'],
            'Configured pk-pk (ns)': step['Configured pk-pk (ns)'],
            'Perceived TR pk-pk (ns)': step.get('Perceived TR pk-pk (ns)'),
            'Measured output pk-pk (ns)': step.get('Measured output pk-pk (ns)'),
        }
        for tone, step in zip(tones, steps)
    ]

    items = []
    # Per-port charts: the runner gives every per-port test case the same
    # prefix, so the port (from the monitor log's filename) keeps each
    # port's charts from overwriting the others'.
    iface = re.sub(r'\.log$', '', re.sub(r'^jumphost-ptp4l-', '',
                                         os.path.basename(args.downstream_input or '')))
    suffix = f'-{iface}' if iface else ''
    if downstream_rows:
        output = f'{args.prefix}{suffix}-output.png'
        if args.offset_input and sweep_start is not None:
            # The offset file puts the monitor's CLOCK_MONOTONIC series on
            # the sweep's wall-clock timeline: shade and label every step.
            times = [float(row.timestamp) - sweep_start for row in downstream_rows]
            offsets = [float(row.terror) for row in downstream_rows]
            plot_noise_tolerance_output(
                output, times, offsets, merged,
                title="Measured output time error through the tolerance sweep",
            )
        else:
            t0 = float(downstream_rows[0].timestamp)
            times = [float(row.timestamp) - t0 for row in downstream_rows]
            offsets = [float(row.terror) for row in downstream_rows]
            plot_noise_tolerance_output(
                output, times, offsets, [],
                title="Measured output time error (unaligned timebase: "
                      "no epoch offset supplied)",
            )
        items.append({'path': output, 'title': "Measured output time error"})

    if merged:
        output = f'{args.prefix}{suffix}-stimulus.png'
        plot_noise_tolerance_evidence(
            output, merged,
            title="Applied stimulus vs perceived and measured peak-to-peak per step",
        )
        items.append({'path': output, 'title': "Stimulus evidence per step"})

    # The clock class vs. time chart: the single most direct visual
    # evidence that the T-BC stayed locked through the sweep. A flat line
    # at class 6 means no holdovers; any dip to 135 or 248 is an alarm.
    if announce_rows and sweep_start is not None:
        output = f'{args.prefix}{suffix}-clock-class.png'
        times = [float(row.timestamp) - sweep_start for row in announce_rows]
        classes = [int(row.clock_class) for row in announce_rows]
        plot_noise_tolerance_clock_class(
            output, times, classes, merged,
            title="Relayed clockClass through the tolerance sweep "
                  "(flat at 6 = no holdovers)",
        )
        items.append({'path': output, 'title': "Relayed clockClass through the sweep"})

    # Python exits with error code 1 on EPIPE
    if not print_loj(items):
        sys.exit(1)


if __name__ == '__main__':
    main()
