"""Keep update comparisons, package metadata, lock files, and release workflow aligned."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from core.common import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bump_version  # noqa: E402
import release_manifest  # noqa: E402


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


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ['git', *args],
        cwd=str(repo),
        check=True,
        stdout=subprocess.DEVNULL,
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

    def test_select_previous_published_tag_skips_orphans_drafts_and_respects_channels(self):
        releases = [
            {'tagName': 'v0.20.10', 'isPrerelease': False, 'isDraft': False},
            {'tagName': 'v0.20.10-beta.1', 'isPrerelease': True, 'isDraft': False},
            {'tagName': 'v0.20.9-draft', 'isPrerelease': False, 'isDraft': True},
            {'tagName': 'v0.20.8', 'isPrerelease': False, 'isDraft': False},
            {'tagName': 'v0.20.7', 'isPrerelease': False, 'isDraft': False},
            {'tagName': 'v0.20.8-missing', 'isPrerelease': False, 'isDraft': False},
        ]
        # Note: v0.20.9 exists in git as an orphan failed tag, NOT in `releases`.
        local_tags = {'v0.20.7', 'v0.20.8', 'v0.20.9', 'v0.20.10-beta.1', 'v0.20.10'}

        # Stable release v0.20.10 skips orphan v0.20.9 and beta v0.20.10-beta.1 -> anchors to v0.20.8
        self.assertEqual(
            release_manifest.select_previous_published_tag('v0.20.10', releases, existing_tags=local_tags),
            'v0.20.8',
        )
        # Beta release v0.20.10-beta.2 anchors to latest published prerelease v0.20.10-beta.1
        self.assertEqual(
            release_manifest.select_previous_published_tag('v0.20.10-beta.2', releases, existing_tags=local_tags),
            'v0.20.10-beta.1',
        )
        # First stable release with only published prereleases falls back to highest prerelease
        only_betas = [
            {'tagName': 'v0.10.0-beta.6', 'isPrerelease': True, 'isDraft': False},
            {'tagName': 'v0.10.0-beta.7', 'isPrerelease': True, 'isDraft': False},
        ]
        self.assertEqual(
            release_manifest.select_previous_published_tag(
                'v0.10.0', only_betas, existing_tags={'v0.10.0-beta.6', 'v0.10.0-beta.7', 'v0.10.0'}
            ),
            'v0.10.0-beta.7',
        )
        # Published tag missing from local git tags is skipped in favor of next valid published tag
        self.assertEqual(
            release_manifest.select_previous_published_tag('v0.20.10', releases, existing_tags={'v0.20.7', 'v0.20.10'}),
            'v0.20.7',
        )

    def test_release_manifest_anchors_to_published_release_skipping_orphan_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / 'repo'
            nsis_dir = root / 'nsis'
            repo.mkdir()
            nsis_dir.mkdir()
            isolated_config = root / 'gitconfig-empty'
            isolated_config.touch()
            git_config = {
                'GIT_CONFIG_NOSYSTEM': '1',
                'GIT_CONFIG_GLOBAL': str(isolated_config),
                'GIT_CONFIG_COUNT': '0',
            }
            self.enterContext(mock.patch.dict(os.environ, git_config))

            _git(repo, 'init')
            _git(repo, 'config', 'user.email', 'ci@kotodeck.local')
            _git(repo, 'config', 'user.name', 'KotoDeck CI')

            def commit_file(name: str, content: str, msg: str) -> None:
                (repo / name).write_text(content, encoding='utf-8')
                _git(repo, 'add', name)
                _git(repo, 'commit', '-m', msg)

            commit_file('a.txt', '1', 'chore(release): bump v0.20.8')
            _git(repo, 'tag', 'v0.20.8')
            commit_file('ocr.txt', '2', 'feat(ocr): Rust WinRT OCR bridge (ADR-012)')
            commit_file('v9.txt', '3', 'chore(release): bump v0.20.9')
            _git(repo, 'tag', 'v0.20.9')  # Orphan failed release tag (never published)
            commit_file('nsis.txt', '4', 'fix(installer): purge stale _internal on upgrade')
            commit_file('v10.txt', '5', 'chore(release): bump v0.20.10')
            _git(repo, 'tag', 'v0.20.10')

            installer = nsis_dir / 'KotoDeck_0.20.10_x64-setup.exe'
            payload = b'fake-nsis-binary-v0.20.10'
            installer.write_bytes(payload)

            published = [{'tagName': 'v0.20.8', 'isPrerelease': False, 'isDraft': False}]
            manifest, prev_tag, source = release_manifest.build_latest_manifest(
                tag='v0.20.10',
                repo='juezei/KotoDeck',
                server_url='https://github.com',
                nsis_dir=nsis_dir,
                repo_dir=repo,
                published_releases=published,
            )

            self.assertEqual(prev_tag, 'v0.20.8')
            self.assertEqual(source, 'github_release')
            self.assertEqual(manifest['version'], '0.20.10')
            self.assertEqual(manifest['channel'], 'stable')
            self.assertFalse(manifest['prerelease'])
            self.assertEqual(manifest['sha256'], hashlib.sha256(payload).hexdigest())
            self.assertIn('feat(ocr): Rust WinRT OCR bridge (ADR-012)', manifest['notes'])
            self.assertIn('fix(installer): purge stale _internal on upgrade', manifest['notes'])
            self.assertNotIn('chore(release): bump v0.20.9', manifest['notes'])
            self.assertNotIn('chore(release): bump v0.20.10', manifest['notes'])

            # When gh CLI fails / returns empty, falls back gracefully to git describe
            with mock.patch.object(release_manifest, 'fetch_published_releases', return_value=[]):
                fb_tag, fb_source = release_manifest.resolve_previous_tag('v0.20.10', repo_dir=repo)
            self.assertEqual(fb_tag, 'v0.20.9')
            self.assertEqual(fb_source, 'git_describe')

    def test_release_workflow_supports_preview_artifact_and_guards_tag_publish(self):
        wf = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')
        self.assertIn('workflow_dispatch:', wf)
        self.assertIn('fetch-depth: 0', wf)
        self.assertIn("if: github.event_name == 'workflow_dispatch'", wf)
        self.assertIn('actions/upload-artifact@v4', wf)
        self.assertIn('desktop/src-tauri/target/release/bundle/nsis/*.exe', wf)
        self.assertIn('desktop/src-tauri/target/release/bundle/nsis/*.sha256', wf)
        self.assertIn('python scripts/release_manifest.py', wf)
        # Ensure both acceptance gate and latest.json generation receive GH_TOKEN
        self.assertGreaterEqual(wf.count('GH_TOKEN: ${{ github.token }}'), 2)
        # Ensure Release publication and latest.json remain strictly gated on v* tags
        self.assertGreaterEqual(wf.count("if: startsWith(github.ref, 'refs/tags/v')"), 2)
