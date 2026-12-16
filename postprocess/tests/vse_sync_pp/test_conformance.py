### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.conformance"""

from unittest import TestCase

from vse_sync_pp.conformance import conformance_cases

BASEURL = 'https://example.com/tests/'


def case(name, result, interface=None):
    """Return a synthetic test result case dict for test purposes"""
    query = f'?name={interface}' if interface else ''
    return {
        'id': f'{BASEURL}sync/G.8272/some-leg/{name}/{query}',
        'result': result,
        'reason': None if result is True else 'reason',
        'pdf_display_name': f'Verify something PRTC-{name}',
    }


class TestConformanceCases(TestCase):
    """Test cases for vse_sync_pp.conformance.conformance_cases"""

    def test_no_matching_cases_yields_nothing(self):
        """A class with no matching cases is omitted entirely"""
        cases = [{'id': 'x', 'result': True, 'pdf_display_name': 'unrelated'}]
        self.assertEqual(list(conformance_cases(cases, BASEURL)), [])

    def test_all_passing_meets_class(self):
        """A class with all matching cases passing is met"""
        cases = [case('A', True), case('A', True)]
        [result] = conformance_cases(cases, BASEURL)
        self.assertIs(result['result'], True)
        self.assertIsNone(result['reason'])

    def test_one_failing_fails_class(self):
        """A class with any matching case failing is not met"""
        cases = [case('A', True), case('A', False, interface='eth0')]
        [result] = conformance_cases(cases, BASEURL)
        self.assertIs(result['result'], False)
        self.assertIn('eth0', result['reason'])

    def test_one_erroring_is_indeterminate(self):
        """A class with any matching case erroring is indeterminate"""
        cases = [case('A', True), case('A', 'error')]
        [result] = conformance_cases(cases, BASEURL)
        self.assertEqual(result['result'], 'error')
        self.assertIn('indeterminate', result['reason'])

    def test_classes_are_independent(self):
        """Each PRTC class's verdict only reflects its own matching cases"""
        cases = [case('A', True), case('B', False)]
        results = {r['pdf_display_name']: r for r in conformance_cases(cases, BASEURL)}
        self.assertIs(results['Overall conformance: system meets PRTC-A']['result'], True)
        self.assertIs(results['Overall conformance: system meets PRTC-B']['result'], False)

    def test_sub_tests_disambiguated_by_interface(self):
        """Sub-test names are disambiguated by interface when present"""
        cases = [case('A', True, interface='eth0'), case('A', True, interface='eth1')]
        [result] = conformance_cases(cases, BASEURL)
        names = [s['name'] for s in result['analysis']['sub_tests']]
        self.assertIn('Verify something PRTC-A [eth0]', names)
        self.assertIn('Verify something PRTC-A [eth1]', names)
