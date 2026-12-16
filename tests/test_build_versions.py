"""Keep update comparisons, package metadata and lock files on one release."""
import json
from pathlib import Path
import tomllib
import unittest

from core.common import APP_VERSION


class BuildVersionTests(unittest.TestCase):
    def test_release_versions(self):
        desktop = Path(__file__).resolve().parents[1] / 'desktop'
        for file in ('package.json', 'package-lock.json', 'src-tauri/tauri.conf.json'):
            data = json.loads((desktop / file).read_text(encoding='utf-8'))
            self.assertEqual(APP_VERSION, data['version'], file)
            if file == 'package-lock.json':
                self.assertEqual(APP_VERSION, data['packages']['']['version'])
        rust = desktop / 'src-tauri'
        pkg = tomllib.loads((rust / 'Cargo.toml').read_text(encoding='utf-8'))['package']
        self.assertEqual(APP_VERSION, pkg['version'], 'Cargo.toml')
        locked = tomllib.loads((rust / 'Cargo.lock').read_text(encoding='utf-8'))['package']
        self.assertEqual([APP_VERSION], [p['version'] for p in locked if p['name'] == pkg['name']])
