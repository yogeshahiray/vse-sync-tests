### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.dpllpin"""

from unittest import TestCase

from vse_sync_pp.dpllpin import parse_dpll_pin_sample


class TestParseDPLLPinSample(TestCase):
    """Test cases for vse_sync_pp.dpllpin.parse_dpll_pin_sample"""

    def test_parses_numeric_lock_status(self):
        self.assertEqual(
            parse_dpll_pin_sample({
                'timestamp': 1792510667,
                'eecstate': 3,
                'state': 2,
                'offset': -2,
            }),
            [1792510667, 3, 2, -2],
        )

    def test_parses_named_lock_status(self):
        self.assertEqual(
            parse_dpll_pin_sample({
                'timestamp': 1792510667,
                'eecstate': 'locked-ho-acq',
                'state': 'locked',
                'offset': -2,
            }),
            [1792510667, 3, 2, -2],
        )

    def test_mixed_numeric_and_named_lock_status(self):
        self.assertEqual(
            parse_dpll_pin_sample({
                'timestamp': 1792510667,
                'eecstate': 'holdover',
                'state': 0,
                'offset': 17.5,
            }),
            [1792510667, 4, 0, 17.5],
        )

    def test_rejects_unknown_lock_status_name(self):
        with self.assertRaises(ValueError):
            parse_dpll_pin_sample({
                'timestamp': 1792510667,
                'eecstate': 'bogus',
                'state': 2,
                'offset': -2,
            })

    def test_requires_all_fields(self):
        with self.assertRaises(KeyError):
            parse_dpll_pin_sample({
                'timestamp': 1792510667,
                'eecstate': 3,
                'state': 2,
            })
