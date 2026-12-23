"""Keep update comparisons, package metadata, lock files, and release workflow aligned."""
import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest

from core.common import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bump_version  # noqa: E402


def _create_mock_repo(root: Path, version: str = '0.20.8') -> None:
    (root / 'core').mkdir(parents=True, exist_ok=True)
    (root / 'desktop' / 'src-tauri').mkdir(parents=True, exist_ok=True)
    (root / 'core' / 'common.py').write_text(
        f'"""mock"""\nAPP_VERSION = "{version}"\nDEFAULT_UPDATE_REPO = "juezei/KotoDeck"\n',
        encoding='utf-8',
    )
    (root / 'desktop' / 'package.json').write_text(
        json.dumps(
            {
                'name': 'kotodeck-desktop',
                'private': True,
                'version': version,
                'dependencies': {'vue': '^3.5.13'},
            },
            indent=2,
        ) + '\n',
        encoding='utf-8',
    )
    (root / 'desktop' / 'package-lock.json').write_text(
        json.dumps(
            {
                'name': 'kotodeck-desktop',
                'version': version,
                'lockfileVersion': 3,
                'packages': {
                    '': {'name': 'kotodeck-desktop', 'version': version},
                    'node_modules/vue': {'version': '3.5.13'},
                },
            },
            indent=2,
        ) + '\n',
        encoding='utf-8',
    )
    (root / 'desktop' / 'src-tauri' / 'tauri.conf.json').write_text(
        json.dumps({'productName': 'KotoDeck', 'version': version}, indent=2) + '\n',
        encoding='utf-8',
    )
    (root / 'desktop' / 'src-tauri' / 'Cargo.toml').write_text(
        f'[package]\nname = "kotodeck-desktop"\nversion = "{version}"\n\n[dependencies]\nserde = "1"\n',
        encoding='utf-8',
    )
    (root / 'desktop' / 'src-tauri' / 'Cargo.lock').write_text(
        '[[package]]\nname = "serde"\nversion = "1.0.210"\n\n'
        f'[[package]]\nname = "kotodeck-desktop"\nversion = "{version}"\ndependencies = ["serde"]\n',
        encoding='utf-8',
    )


class BuildVersionTests(unittest.TestCase):
    def test_release_versions(self):
        desktop = ROOT / 'desktop'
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

    def test_bump_version_updates_all_six_files_and_preserves_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _create_mock_repo(repo, '0.20.8')

            changes = bump_version.bump_version('v0.20.9-beta.1', root=repo)
            self.assertEqual(len(changes), 6)
            versions = bump_version.read_all_versions(repo)
            self.assertEqual(set(versions.values()), {'0.20.9-beta.1'})

            # Unrelated dependency versions must remain untouched
            lock_json = json.loads((repo / 'desktop' / 'package-lock.json').read_text(encoding='utf-8'))
            self.assertEqual(lock_json['packages']['node_modules/vue']['version'], '3.5.13')
            cargo_lock = tomllib.loads((repo / 'desktop' / 'src-tauri' / 'Cargo.lock').read_text(encoding='utf-8'))
            serde_versions = [p['version'] for p in cargo_lock['package'] if p['name'] == 'serde']
            self.assertEqual(serde_versions, ['1.0.210'])

            self.assertEqual(bump_version.main(['--check', '--root', str(repo)]), 0)

    def test_bump_version_dry_run_and_validation_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _create_mock_repo(repo, '0.20.8')

            rc = bump_version.main(['0.20.9', '--dry-run', '--root', str(repo)])
            self.assertEqual(rc, 0)
            self.assertEqual(set(bump_version.read_all_versions(repo).values()), {'0.20.8'})

            for bad in ('abc', '1.2', '0.20.9_rc1', '0.20.9-beta'):
                with self.assertRaises(ValueError):
                    bump_version.normalize_version(bad)

            self.assertEqual(bump_version.main(['bad-ver', '--root', str(repo)]), 2)

            # Introduce drift in Cargo.toml and ensure --check catches it
            cargo_toml = repo / 'desktop' / 'src-tauri' / 'Cargo.toml'
            cargo_toml.write_text(cargo_toml.read_text(encoding='utf-8').replace('0.20.8', '0.20.9'), encoding='utf-8')
            self.assertEqual(bump_version.main(['--check', '--root', str(repo)]), 1)

    def test_release_workflow_supports_preview_artifact_and_guards_tag_publish(self):
        wf = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')
        self.assertIn('workflow_dispatch:', wf)
        self.assertIn('fetch-depth: 0', wf)
        self.assertIn("if: github.event_name == 'workflow_dispatch'", wf)
        self.assertIn('actions/upload-artifact@v4', wf)
        self.assertIn('desktop/src-tauri/target/release/bundle/nsis/*.exe', wf)
        self.assertIn('desktop/src-tauri/target/release/bundle/nsis/*.sha256', wf)
        # Ensure Release publication and latest.json remain strictly gated on v* tags
        self.assertGreaterEqual(wf.count("if: startsWith(github.ref, 'refs/tags/v')"), 2)
