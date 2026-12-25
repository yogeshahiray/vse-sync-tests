### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.common"""

import json
import os
import tempfile
from decimal import Decimal

from unittest import TestCase

from vse_sync_pp.common import JsonEncoder, config_with_overrides


class TestConfigWithOverrides(TestCase):
    """Test cases for vse_sync_pp.common.config_with_overrides"""

    def setUp(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.config_path = os.path.join(tmpdir.name, 'config.yaml')
        self.overrides_path = os.path.join(tmpdir.name, 'overrides.json')
        with open(self.config_path, 'w', encoding='utf-8') as fid:
            fid.write('parameters:\n  max-time-error/ns: 1500\n  holdover-duration/s: 14400\n')

    def test_no_overrides_file_uses_yaml_values(self):
        """A None overrides path falls back to the YAML file's own values"""
        config = config_with_overrides(
            self.config_path, None, {'localMaxHoldoverOffset': 'max-time-error/ns'})
        self.assertEqual(config.parameter('max-time-error/ns'), 1500)
        self.assertEqual(config.parameter('holdover-duration/s'), 14400)

    def test_missing_overrides_file_uses_yaml_values(self):
        """A nonexistent overrides path falls back to the YAML file's own values"""
        config = config_with_overrides(
            self.config_path, '/nonexistent/overrides.json', {'localMaxHoldoverOffset': 'max-time-error/ns'})
        self.assertEqual(config.parameter('max-time-error/ns'), 1500)

    def test_truthy_override_replaces_value(self):
        """A truthy value in the overrides JSON replaces the YAML value"""
        with open(self.overrides_path, 'w', encoding='utf-8') as fid:
            json.dump({'localMaxHoldoverOffset': 500}, fid)
        config = config_with_overrides(
            self.config_path, self.overrides_path, {'localMaxHoldoverOffset': 'max-time-error/ns'})
        self.assertEqual(config.parameter('max-time-error/ns'), 500)

    def test_zero_override_falls_back_to_yaml_value(self):
        """A zero value (an offset-based SUT's localHoldoverTimeout) does
        not override - it is not a literal duration of zero"""
        with open(self.overrides_path, 'w', encoding='utf-8') as fid:
            json.dump({'localHoldoverTimeout': 0}, fid)
        config = config_with_overrides(
            self.config_path, self.overrides_path, {'localHoldoverTimeout': 'holdover-duration/s'})
        self.assertEqual(config.parameter('holdover-duration/s'), 14400)

    def test_unmapped_override_key_ignored(self):
        """An overrides JSON key absent from the mapping is ignored"""
        with open(self.overrides_path, 'w', encoding='utf-8') as fid:
            json.dump({'maxInSpecOffset': 100}, fid)
        config = config_with_overrides(
            self.config_path, self.overrides_path, {'localMaxHoldoverOffset': 'max-time-error/ns'})
        self.assertEqual(config.parameter('max-time-error/ns'), 1500)


class TestJsonEncoder(TestCase):
    """Test cases for vse_sync_pp.common.JsonEncoder"""
    def test_success(self):
        """Test vse_sync_pp.common.JsonEncoder encodes Decimal"""
        self.assertEqual(
            json.dumps(Decimal('123.456'), cls=JsonEncoder),
            '123.456',
        )

    def test_error(self):
        """Test vse_sync_pp.common.JsonEncoder rejects instance"""
        with self.assertRaises(TypeError):
            json.dumps(self, cls=JsonEncoder)
