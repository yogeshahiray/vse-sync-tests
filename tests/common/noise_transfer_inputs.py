#!/usr/bin/env python3

### SPDX-License-Identifier: GPL-2.0-only

"""Shared input loading for the noise transfer tests.

Both PERF-TBC003 tests (noise-transfer-bandwidth, R1 and
noise-transfer-passband-gain, R2) consume the same four bc-noise
collection artefacts, and the PERF-TBC002 noise tolerance test
(noise-tolerance) consumes the bc-tolerance ones; this loads them
identically so the tests see exactly the same data. It lives in
tests/common because that directory is on the harness PYTHONPATH
(see cmd/e2e.sh TESTCOMMONPATH), letting each test's testimpl.py and
plot.py import it without path tricks.
"""

import json
from decimal import Decimal

from vse_sync_pp.common import open_input
from vse_sync_pp.parsers.cloudevent import EventLatencyParser
from vse_sync_pp.parsers.tcpdump_announce_clock_class import AnnounceClockClassParser
from vse_sync_pp.parsers.ptp4l import TimeErrorParser, SelectedMasterParser


def load_inputs(announce_input, monitor_input, offset_input, sweep_input,
                encoding='utf-8'):
    """Parse the four bc-noise input files into analyzer-ready rows/events.

    The Announce dump provides the clockClass stream (locked-state
    checks), the monitor log the measured time-error series (its
    CLOCK_MONOTONIC timestamps aligned onto the wall-clock timeline via
    the epoch offset), and the sweep log the stimulus script's JSONL
    event records (the authoritative per-tone schedule) - stderr
    diagnostics mixed into the same file are skipped.
    """
    with open_input(announce_input, encoding=encoding) as fid:
        announce_rows = list(AnnounceClockClassParser().parse(fid))

    with open_input(monitor_input, encoding=encoding) as fid:
        monitor_rows = list(TimeErrorParser().parse(fid))

    with open_input(offset_input, encoding=encoding) as fid:
        epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
    monitor_rows = [row._replace(timestamp=row.timestamp + epoch_offset) for row in monitor_rows]

    sweep_events = []
    with open_input(sweep_input, encoding=encoding) as fid:
        for line in fid:
            line = line.strip()
            if line.startswith('{'):
                sweep_events.append(json.loads(line))

    return announce_rows, monitor_rows, sweep_events


def load_tolerance_inputs(daemon_log, downstream_input=None, announce_input=None,
                          cloud_input=None, sweep_input=None, offset_input=None,
                          encoding='utf-8'):
    """Parse the bc-tolerance input files into analyzer-ready rows/events.

    The SUT's own daemon log is parsed twice, with two different parsers:
    once for its upstream-facing port's time-error/state series, and once
    for its BMCA best-master-clock selection events. The jumphost's
    downstream monitor log provides the externally captured output series
    (its CLOCK_MONOTONIC timestamps aligned onto the wall-clock timeline
    via the epoch offset, when the offset file is given); the Announce
    dump the clockClass stream; the demuxed cloud-event-proxy log the
    published CloudEvents; and the sweep log the stimulus script's JSONL
    event records (the authoritative per-step schedule) - stderr
    diagnostics mixed into the same file are skipped.
    """
    with open_input(daemon_log, encoding=encoding) as fid:
        upstream_rows = list(TimeErrorParser().parse(fid))
    with open_input(daemon_log, encoding=encoding) as fid:
        master_events = list(SelectedMasterParser().parse(fid))

    downstream_rows = ()
    if downstream_input:
        with open_input(downstream_input, encoding=encoding) as fid:
            downstream_rows = list(TimeErrorParser().parse(fid))
        if offset_input:
            with open_input(offset_input, encoding=encoding) as fid:
                epoch_offset = Decimal(str(json.load(fid)['epoch_offset']))
            downstream_rows = [row._replace(timestamp=row.timestamp + epoch_offset)
                               for row in downstream_rows]

    announce_rows = ()
    if announce_input:
        with open_input(announce_input, encoding=encoding) as fid:
            announce_rows = list(AnnounceClockClassParser().parse(fid))

    cloud_event_rows = ()
    if cloud_input:
        with open_input(cloud_input, encoding=encoding) as fid:
            # The demuxed cloud-event log is in canonical (JSON array per
            # line) form, not line-oriented text: parse() would discard
            # every line.
            cloud_event_rows = list(EventLatencyParser().canonical(fid))

    sweep_events = []
    if sweep_input:
        with open_input(sweep_input, encoding=encoding) as fid:
            for line in fid:
                line = line.strip()
                if line.startswith('{'):
                    sweep_events.append(json.loads(line))

    return (upstream_rows, master_events, downstream_rows, announce_rows,
            cloud_event_rows, sweep_events)
