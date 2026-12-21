"""提取统计字段对齐、缓存失效与 MTool JSON 导出回归测试。"""
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import core.common as common_mod
import core.library.project as project_mod
import server.app as app_mod
from core.project import Project


class TestTranslateExtractAndMtoolExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.p1 = mock.patch.object(common_mod, "PROJECTS_DIR", self.projects_dir)
        self.p2 = mock.patch.object(project_mod, "PROJECTS_DIR", self.projects_dir)
        self.p1.start()
        self.p2.start()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app_mod.Handler)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p2.stop()
        self.p1.stop()
        project_mod._EXTRACTED_SRCS_CACHE.clear()
        self.tmp.cleanup()

    def _post(self, path: str, payload: dict):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-NT-Token": app_mod.API_TOKEN,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_renpy_extract_populates_line_count_aliases_and_export_mtool_include_empty(self):
        gdir = os.path.join(self.tmp.name, "ScarletDemo")
        os.makedirs(os.path.join(gdir, "game"), exist_ok=True)
        with open(os.path.join(gdir, "game", "script.rpy"), "w", encoding="utf-8") as f:
            f.write(
                'define a = Character("Alice")\n'
                'label start:\n'
                '    a "Good morning, traveler."\n'
                '    a "Welcome to Scarlet Demo."\n'
            )

        proj = Project("scarlet_demo_001")
        proj.save_meta(name="ScarletDemo", engine="renpy", game_dir=gdir)

        code, body = self._post("/api/projects/scarlet_demo_001/extract", {})
        self.assertEqual(code, 200)
        pstats = body["project"]
        self.assertGreater(pstats["total_unique"], 0)
        self.assertEqual(pstats["total_lines"], pstats["total_unique"])
        self.assertEqual(pstats["translated_lines"], pstats["translated"])

        # export-mtool with include_empty=True exports untranslated strings as src->src
        code2, body2 = self._post(
            "/api/projects/scarlet_demo_001/export-mtool",
            {"include_empty": True},
        )
        self.assertEqual(code2, 200)
        res = body2["result"]
        self.assertTrue(os.path.isfile(res["out"]))
        self.assertGreaterEqual(res["total"], 2)
        with open(res["out"], "r", encoding="utf-8") as fh:
            exported = json.load(fh)
        self.assertEqual(exported.get("Good morning, traveler."), "Good morning, traveler.")
        self.assertEqual(exported.get("Welcome to Scarlet Demo."), "Welcome to Scarlet Demo.")

    def test_extracted_srcs_cache_invalidates_on_file_update(self):
        proj = Project("cache_inval_001")
        proj.save_meta(name="CacheTest", engine="renpy", game_dir=self.tmp.name)

        # Write >= 32KB contexts so cache activates
        entries = [{"id": f"e{i}", "speaker": "a", "text": f"Unique line {i} " + ("x" * 60)} for i in range(400)]
        dc = {"scenes": [{"scene_id": "s1", "entries": entries}]}
        with open(proj.contexts_path, "w", encoding="utf-8") as f:
            json.dump(dc, f)
        self.assertEqual(proj.stats()["total_lines"], 400)
        self.assertEqual(proj.stats()["total_unique"], 400)

        # Append one more entry with a strictly newer mtime / different size
        time.sleep(0.02)
        entries.append({"id": "e400", "speaker": "a", "text": "Brand new line after update"})
        with open(proj.contexts_path, "w", encoding="utf-8") as f:
            json.dump(dc, f)
        self.assertEqual(proj.stats()["total_lines"], 401)
        self.assertEqual(proj.stats()["total_unique"], 401)


if __name__ == "__main__":
    unittest.main()
