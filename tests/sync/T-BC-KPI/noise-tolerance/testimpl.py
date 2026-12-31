#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""A reference implementation for tests under:

sync/T-BC-KPI/noise-tolerance

Unlike most tests in this KPI family, this one reads the SUT's own daemon
log twice, with two different parsers: once for its upstream-facing port's
time-error/state series (the same series ptp4l-offset-to-grandmaster uses),
and once for its BMCA best-master-clock selection events.

In "bc" mode this is all it gets: the stimulus (if any) was applied by
external test equipment this harness cannot see, so this test only judges
the SUT's response. In "bc-tolerance" mode the harness itself applies the
G.8271.1-shaped stimulus via the jumphost grandmaster's NOISE_GEN_NP
management ID (see cmd/e2e.sh), and three further inputs enable the
stimulus-applied verdict criteria: the jumphost's downstream monitor log
(an externally captured output series, also used to evidence the applied
stimulus), the jumphost's Announce dump (the clockClass each downstream
Announce carries - a class change during the sweep is a holdover entry),
and the cloud-event-proxy log (any published event during the sweep is an
alarm/state change). The sweep script's own JSONL event log records the
authoritative per-step stimulus schedule, and the jumphost's
wall-clock-to-monotonic offset file puts the downstream capture on the
same timeline as that schedule.

Use a symbolic link to specify this file as the reference implementation for a test.
"""

import sys
from argparse import ArgumentParser
from os.path import join as joinpath, dirname

import yaml

from vse_sync_pp.common import print_loj
from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.noise_tolerance import NoiseToleranceAnalyzer

from noise_transfer_inputs import load_tolerance_inputs

CONFIG_PATH = joinpath(dirname(__file__), 'config.yaml')


def refimpl(daemon_log, downstream_input=None, announce_input=None,
            cloud_input=None, sweep_input=None, offset_input=None,
            encoding='utf-8'):
    """Execute test and return results."""
    (upstream_rows, master_events, downstream_rows, announce_rows,
     cloud_event_rows, sweep_events, transition_rows) = load_tolerance_inputs(
        daemon_log, downstream_input, announce_input, cloud_input,
        sweep_input, offset_input, encoding=encoding)

    analyzer = NoiseToleranceAnalyzer(Config.from_yaml(CONFIG_PATH))
    analyzer.collect(upstream_rows, master_events, downstream_rows=downstream_rows,
                     announce_rows=announce_rows, cloud_event_rows=cloud_event_rows,
                     sweep_events=sweep_events, transition_rows=transition_rows)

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
    output = refimpl(args.daemon_log, args.downstream_input, args.announce_input,
                     args.cloud_input, args.sweep_input, args.offset_input)
    if not print_loj(output):
        sys.exit(1)


if __name__ == '__main__':
    main()
