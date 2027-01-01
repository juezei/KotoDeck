"""Behavior shared by the Generic and NScripter MTool exports."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from adapters import get_adapter


class SnapshotMToolExportTests(unittest.TestCase):
    engines = ("generic", "nscripter")

    def _project(self, root, cache):
        return SimpleNamespace(
            contexts_path=root / "dialogue_contexts.json",
            ui_path=root / "ui_texts.json",
            mtool_path=str(root / "ManualTransFile.json"),
            load_cache=lambda: cache,
        )

    def test_empty_snapshot_skips_without_creating_output(self):
        for engine in self.engines:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                proj = self._project(root, {})
                result = get_adapter(engine).export_mtool(proj, include_empty=True)
                self.assertEqual(result, {"skipped": True, "total": 0, "translated": 0, "missing": 0})
                self.assertEqual(list(root.iterdir()), [])

    def test_export_deduplicates_and_preserves_invalid_or_missing_sources_in_template(self):
        for engine in self.engines:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                proj = self._project(root, {"Hello [name]": "你好 [name]", "Wait [name]": "等等"})
                proj.contexts_path.write_text(json.dumps({"scenes": [{
                    "entries": [{"text": "Hello [name]"}, {"text": "Wait [name]"}],
                }]}), encoding="utf-8")
                proj.ui_path.write_text(json.dumps({"items": [
                    {"text": "Hello [name]"}, {"text": "Start"},
                ]}), encoding="utf-8")
                adapter = get_adapter(engine)

                result = adapter.export_mtool(proj)
                self.assertEqual(result, {"out": proj.mtool_path, "total": 1, "translated": 1, "missing": 2})
                self.assertEqual(json.loads(Path(proj.mtool_path).read_text(encoding="utf-8")), {
                    "Hello [name]": "你好 [name]",
                })

                out = root / "custom" / "MTool.json"
                result = adapter.export_mtool(proj, str(out), str(root / "ignored.json"), True)
                self.assertEqual(result, {"out": str(out), "total": 3, "translated": 1, "missing": 2})
                self.assertEqual(list(json.loads(out.read_text(encoding="utf-8")).items()), [
                    ("Hello [name]", "你好 [name]"), ("Wait [name]", "Wait [name]"), ("Start", "Start"),
                ])

    def test_missing_only_export_does_not_overwrite_an_existing_file(self):
        for engine in self.engines:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                proj = self._project(root, {})
                proj.ui_path.write_text('{"items":[{"text":"Start"}]}', encoding="utf-8")
                out = Path(proj.mtool_path)
                out.write_bytes(b'{"Keep":"Existing"}')

                result = get_adapter(engine).export_mtool(proj)

                self.assertEqual(result, {"out": str(out), "total": 0, "translated": 0, "missing": 1})
                self.assertEqual(out.read_bytes(), b'{"Keep":"Existing"}')
