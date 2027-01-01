"""词库批量替换 API 与词条保护回归测试。"""
import json
import os
from pathlib import Path
import shutil
import unittest
import urllib.error
import urllib.parse
import urllib.request

from adapters import get_adapter
from core.project import Project
from tests.project_route_fixture import ProjectRouteFixture


class DictBatchReplaceRouteTests(ProjectRouteFixture, unittest.TestCase):
    def test_batch_replace_real_butterfly_archive(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        sample = root / "renpy-butterfly-soup"
        if not sample.is_dir():
            self.skipTest("需要 Butterfly Soup 样本")
        game = Path(self.tmp.name) / "Butterfly" / "game"
        game.mkdir(parents=True)
        shutil.copyfile(next(sample.glob("**/game/archive.rpa")), game / "archive.rpa")
        proj = Project("butterfly")
        proj.save_meta(engine="renpy", game_dir=str(game.parent))
        get_adapter("renpy").extract(proj, str(game.parent))
        from tests.extraction_counts import current_count
        self.assertEqual(proj.stats()["total_unique"], current_count('renpy-butterfly-soup', 5202))
        self.assertIn("Yes", proj.load_cache())
        self.check_batch_replace(proj)

    def test_batch_replace_protects_locked_and_invalid_entries(self):
        proj = Project("蝴蝶汤")
        proj.save_meta(engine="renpy")
        self.check_batch_replace(proj)

    def check_batch_replace(self, proj):
        proj.update_cache({"Yes": "是Test", "[Test]": "是[Test]"})
        proj.update_cache({"No": "否Test"}, source="manual", status="locked")
        proj.update_cache({"Skip": "跳过Test"}, source="ocr")
        original = proj.load_cache()
        base = f"/api/projects/{urllib.parse.quote(proj.id)}"
        url = base + "/batch-replace"
        params = {"find": "test", "replace": "替换", "case_sensitive": False}
        for invalid in ({"find": ""}, {"replace": None}, {"include_locked": "false"}):
            self.assertEqual(self._request("POST", url, params | invalid)[0], 400)
        status, body = self._request("POST", url, params | {"dry_run": True})
        self.assertEqual(status, 200, body)
        preview = json.loads(body)["result"]
        self.assertEqual(preview["matched"], 3)
        self.assertEqual(preview["skipped_invalid"], 1)
        self.assertEqual(preview["skipped_locked"], 1)
        self.assertEqual(preview["replaced"], 1)
        self.assertEqual(proj.load_cache(), original)
        status, body = self._request("POST", url, params | {"dry_run": False})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["project"]["locked_count"], 2)
        self.assertEqual(proj.load_cache(), original | {"Yes": "是替换"})
        _, history = self._request("GET", base + "/history-batches")
        batch = json.loads(history)["batches"][0]
        self.assertEqual(batch["action"], "batch_replace")
        self.assertEqual(self._request("POST", base + "/history-undo-batch", {"batch_id": batch["batch_id"]})[0], 200)
        self.assertEqual(proj.load_cache(), original)
        self.assertNotIn("Yes", proj.get_locked_keys())
