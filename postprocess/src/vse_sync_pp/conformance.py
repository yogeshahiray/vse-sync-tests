### SPDX-License-Identifier: GPL-2.0-or-later

"""Derive an overall PRTC class conformance verdict from G.8272 test results.

ITU-T G.8272 defines two PRTC accuracy classes, A and B: which class(es) a
given hardware platform meets depends on its actual measured performance,
not on a fixed declaration. PRTC-B's limits are a strict subset of PRTC-A's
(tighter at every observation point), so a platform passing all of a class's
G.8272 tests meets that class; the test suite already runs the tests for
both classes unconditionally, so this derives the overall verdict for each
from those existing per-leg results rather than needing a separate run.
"""

from argparse import ArgumentParser
import json
import sys
from urllib.parse import urlsplit, parse_qs

from .common import open_input, print_loj

PRTC_CLASSES = ('PRTC-A', 'PRTC-B')


def select_cases(cases, prtc_class):
    """Return the `cases` whose display name identifies them as testing `prtc_class`"""
    return [
        case for case in cases
        if prtc_class in (case.get('pdf_display_name') or '')
    ]


def case_name(case):
    """Return a human-readable name for `case`, disambiguated by interface
    (from its id's 'name' query parameter) where more than one device ran
    the same named test.
    """
    name = case.get('pdf_display_name', case.get('id', '?'))
    query = urlsplit(case.get('id', '')).query
    interface = parse_qs(query).get('name', [None])[0]
    return f'{name} [{interface}]' if interface else name


def verdict(cases):
    """Return (result, reason) derived from `cases`.

    `result` is True if every case passed, False if any case failed, or
    "error" if any case produced no result (so conformance is indeterminate).
    `reason` names the case(s) responsible for a False or "error" result, or
    is None when `result` is True.
    """
    errored = [c for c in cases if c['result'] == 'error']
    if errored:
        names = ', '.join(case_name(c) for c in errored)
        return ('error', f'indeterminate: no result for: {names}')
    failed = [c for c in cases if c['result'] is False]
    if failed:
        names = ', '.join(case_name(c) for c in failed)
        return (False, f'failed sub-test(s): {names}')
    return (True, None)


def conformance_cases(cases, baseurl):
    """Yield a synthesized overall-conformance case dict for each PRTC class
    with at least one matching case in `cases`.
    """
    for prtc_class in PRTC_CLASSES:
        matching = select_cases(cases, prtc_class)
        if not matching:
            continue
        (result, reason) = verdict(matching)
        yield {
            'id': f'{baseurl.rstrip("/")}/sync/G.8272/conformance/{prtc_class}/',
            'result': result,
            'reason': reason,
            'pdf_display_name': f'Overall conformance: system meets {prtc_class}',
            'analysis': {
                'sub_tests': [
                    {'name': case_name(c), 'result': c['result']}
                    for c in matching
                ],
            },
        }


def main():
    """Print an overall PRTC class conformance verdict for each class tested.

    Read G.8272 test result cases (JSON-per-line) from input and print a
    synthesized conformance verdict case (JSON-per-line) to stdout for each
    PRTC class with matching cases in input.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument('input', help="input file, or '-' to read from stdin")
    aparser.add_argument(
        '--baseurl', required=True,
        help="base URL which synthesized conformance test ids are relative to",
    )
    args = aparser.parse_args()
    with open_input(args.input) as fid:
        cases = [json.loads(line) for line in fid]
    for case in conformance_cases(cases, args.baseurl):
        if not print_loj(case):
            sys.exit(1)


if __name__ == '__main__':
    main()
