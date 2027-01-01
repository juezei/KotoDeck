"""Repository inventory must preserve sources and isolate its own output."""
from __future__ import annotations

import csv
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from scripts.audit_repository import build_report, scan_tree, validate_output, workspace_analysis


class RepositoryAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp).resolve()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_inventory_excludes_its_own_output_and_preserves_untracked_data(self):
        isolated_config = self.write("cache/gitconfig-empty", "")
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(isolated_config),
            "GIT_CONFIG_COUNT": "0",
        }))
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.write(".gitignore", "/cache/\n")
        self.write("core/first.py", "VALUE = 1\n")
        self.write("core/second.py", "VALUE = 1\n")
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=Audit Test",
             "-c", "user.email=audit@example.invalid", "commit", "-qm", "fixture"],
            check=True, capture_output=True,
        )
        data = self.write("cache/catalog/测试.db", "keep this local data")
        output = self.root / "cache/repository-audit/test"
        self.write("cache/repository-audit/test/old.json", "{}")
        report = build_report(self.root, output)
        self.assertEqual(report["tracked_count"], 3)
        self.assertEqual(report["scan_errors"], [])
        self.assertEqual(report["analysis"]["identical_files"][0]["paths"], ["core/first.py", "core/second.py"])
        with (output / "files.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = {row["path"]: row for row in csv.DictReader(stream)}
        self.assertNotIn("cache/repository-audit/test/old.json", rows)
        self.assertEqual(rows["cache/catalog/测试.db"]["category"], "local_data_keep")
        self.assertEqual(rows["cache/catalog/测试.db"]["tracked"], "False")
        self.assertEqual(data.read_text(encoding="utf-8"), "keep this local data")
        self.assertEqual(json.loads((output / "summary.json").read_text(encoding="utf-8"))["head"], report["head"])

    def test_symlink_is_recorded_without_traversing_external_directory(self):
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "private.txt").write_text("outside", encoding="utf-8")
            link = self.root / "linked"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"Directory symlinks unavailable: {exc}")
            rows, errors = scan_tree(self.root, self.root / "output")
            self.assertEqual(errors, [])
            self.assertEqual([(row["path"], row["kind"]) for row in rows], [("linked", "link")])

    def test_output_cannot_overwrite_sources_or_escape_repository(self):
        for output in (self.root, self.root / "core", self.root.parent / "audit-outside"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                validate_output(self.root, output)
        validate_output(self.root, self.root / "cache/repository-audit/ok")

    def test_windows_reparse_directory_is_not_queued_for_traversal(self):
        entry = SimpleNamespace(path=str(self.root / "junction"))
        entry.stat = lambda **_: SimpleNamespace(
            st_mode=stat.S_IFDIR, st_file_attributes=0x400, st_size=0, st_mtime_ns=123,
        )
        iterator = MagicMock()
        iterator.__enter__.return_value = [entry]
        with patch("scripts.audit_repository.os.scandir", return_value=iterator) as scan:
            rows, errors = scan_tree(self.root, self.root / "output")
        scan.assert_called_once_with(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]["kind"], "link")

    def test_copy_without_git_marker_does_not_inherit_parent_repository_status(self):
        self.write(".kd-old-copy/README.md", "preserve me")
        records = workspace_analysis(self.root)
        self.assertEqual(records, [{"path": ".kd-old-copy", "kind": "copy", "dirty_entries": []}])


if __name__ == "__main__":
    unittest.main()
