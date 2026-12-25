### SPDX-License-Identifier: GPL-2.0-or-later

"""Convert manually captured DPLL pin samples to canonical data.

This is the manual counterpart to `vse_sync_pp.dplllog`, for environments
where DPLL state cannot be read from the linuxptp-daemon's own logs - for
example a bare RHEL host with no PTP operator - and a user instead captures
pin state themselves with the `dpll` tool (from iproute2), for whichever pin
they already know they want (for example an SMA1 external reference): this
module does not select a pin on the user's behalf.
"""

from argparse import ArgumentParser
import json
import sys

from .common import (
    open_input,
    print_loj,
)


# DPLL netlink lock-status names, as reported by `dpll device show`/
# `dpll pin show`, mapped to the numeric DPLL netlink lock-status
# enumeration used throughout this test suite's canonical 'dpll/time-error'
# data (and by the analyzers that filter on it).
LOCK_STATUS = {
    'unknown': -1,
    'invalid': 0,
    'freerun': 1,
    'locked': 2,
    'locked-ho-acq': 3,
    'holdover': 4,
}


def _as_state(value):
    """Return the numeric DPLL lock-status for `value`.

    `value` may already be the numeric status, or one of the lock-status
    names reported by the `dpll` tool (for example 'locked-ho-acq').

    Raise :class:`ValueError` if `value` is a string but not a recognised
    lock-status name.
    """
    if isinstance(value, str):
        try:
            return LOCK_STATUS[value]
        except KeyError:
            raise ValueError(f'unknown DPLL lock status: {value}') from None
    return int(value)


def parse_dpll_pin_sample(obj):
    """Return canonical 'dpll/time-error' data parsed from `obj`.

    `obj` is a single manually captured DPLL pin sample, as a dict with:

    - 'timestamp': the sample's timestamp, as captured by the user alongside
      the `dpll` tool's output (the tool itself reports no timestamp)
    - 'offset': the pin's phase offset in nanoseconds (the `dpll` tool's
      'phase-offset' is reported in units of 1/1000 nanosecond)
    - 'state': the pin's own, or its parent PPS DPLL's, lock status
    - 'eecstate': the parent EEC DPLL's lock status

    'state' and 'eecstate' may each be given either as the numeric DPLL
    netlink lock-status, or as one of the `dpll` tool's lock-status names
    (for example 'locked-ho-acq').

    The returned array ordering matches the 'dpll/time-error' parser:
    (timestamp, eecstate, state, terror).
    """
    return [
        obj['timestamp'],
        _as_state(obj['eecstate']),
        _as_state(obj['state']),
        obj['offset'],
    ]


def main():
    """Convert manually captured DPLL pin samples to canonical data.

    Read one JSON object per line from input, each describing a single
    DPLL pin sample captured by hand (see `parse_dpll_pin_sample`), and for
    each print the canonical 'dpll/time-error' data as JSON.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument(
        'input',
        help="input file, or '-' to read from stdin",
    )
    args = aparser.parse_args()

    with open_input(args.input) as fid:
        for line in fid:
            line = line.strip()
            if not line:
                continue
            data = parse_dpll_pin_sample(json.loads(line))

            # Python exits with error code 1 on EPIPE
            if not print_loj(data):
                sys.exit(1)


if __name__ == '__main__':
    main()
