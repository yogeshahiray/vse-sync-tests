### SPDX-License-Identifier: GPL-2.0-or-later

"""Common code for command line tools"""

import sys
from contextlib import nullcontext
import json
from decimal import Decimal
from os.path import exists as path_exists
import numpy
import yaml

from .analyzers.analyzer import Config


def config_with_overrides(filename, overrides_filename, mapping, encoding='utf-8'):
    """Build a :class:`Config` from the YAML file at `filename`, with
    specific parameters overridden from a JSON file at `overrides_filename`
    when available.

    `mapping` is {overrides_key: parameter_key}: for each entry present
    (and truthy) in the overrides JSON, the corresponding parameter value
    is replaced before the `Config` is built. This is used to let a
    holdover KPI test verify against a cluster's actual HardwareConfig CR
    (localHoldoverTimeout/localMaxHoldoverOffset) when available, rather
    than a static guess hardcoded in the test's own config.yaml -
    `overrides_filename` is collected separately (e2e.sh queries the CR at
    collection time, since analysis code has no live cluster access).

    `overrides_filename` may be None, or name a file that does not exist
    (the CR may not exist on this cluster, or querying it may have
    failed) - either falls back to `filename`'s own values unchanged, so
    the test still runs standalone or on a cluster without HardwareConfig.
    A zero/falsy value in the overrides JSON also falls back, since zero is
    used to mean "no time-based budget" (see HardwareConfig's
    localHoldoverTimeout) rather than a literal zero-valued parameter.
    """
    with open(filename, encoding=encoding) as fid:
        dct = dict(yaml.safe_load(fid.read()))
    parameters = dict(dct.get('parameters') or {})
    if overrides_filename and path_exists(overrides_filename):
        with open(overrides_filename, encoding=encoding) as fid:
            overrides = json.load(fid)
        for (overrides_key, parameter_key) in mapping.items():
            value = overrides.get(overrides_key)
            if value:
                parameters[parameter_key] = value
    return Config(filename, dct.get('requirements'), parameters)


def open_input(filename, encoding='utf-8', **kwargs):
    """Return a context manager for reading from `filename`.

    If `filename` is '-' then read from stdin instead of `filename`.
    """
    if filename == '-':
        return nullcontext(sys.stdin)
    return open(filename, encoding=encoding, **kwargs)


class JsonEncoder(json.JSONEncoder):
    """A JSON encoder accepting :class:`Decimal` values
    and arrays `numpy.ndarray` values
    """
    def default(self, o):
        """Return a commonly serializable value from `o`"""
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, numpy.ndarray):
            return o.tolist()
        return super().default(o)


def print_loj(val, encoder_cls=JsonEncoder, flush=True):
    """Print value `val` as a line of JSON and, optionally, `flush` stdout.

    If SIGPIPE is received then set `sys.stdout` to None and return False:
    otherwise return True.

    The Python recommendation suggests this clean up on SIGPIPE:
    https://docs.python.org/3/library/signal.html#note-on-sigpipe

    However this code uses setting `sys.stdout` to None as per:
    https://stackoverflow.com/questions/26692284/\
    how-to-prevent-brokenpipeerror-when-doing-a-flush-in-python
    """
    try:
        print(json.dumps(val, cls=encoder_cls), flush=flush)
        return True
    except BrokenPipeError:
        sys.stdout = None
        return False
