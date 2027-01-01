"""行动队列。真实副本使用 KOTODECK_WITCHHOUSE_DIR 或 KOTODECK_REAL_SAMPLES/rpgvx-witchhouse。"""
import hashlib
import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import core.library.project as projects
from adapters import detect_adapter
from core.common import save_json
from core.library.quality_queue import quality_queue
from core.library.tm_preview import digest
from core.library.translation_memory import record_to_translation_memory
from server import app


def change(row, target="done"):
    return {"src": row["src"], "version": row["version"], "previous": row["state"], "state": target}


def hashes(directory):
    return {p.relative_to(directory): hashlib.sha256(p.read_bytes()).digest()
            for p in directory.rglob("*") if p.is_file()}


class QualityQueueTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(projects, "PROJECTS_DIR", str(self.root / "projects")))
        self.game = self.root / "game"
        self.proj = projects.Project("queue")
        self.path = Path(self.proj.dir) / "quality_queue.json"
        self.proj.save_meta(engine="renpy", game_dir=str(self.game))
        save_json(self.proj.ui_path, {"items": [{"text": s} for s in ("Alpha", "Beta", "Gamma", "Delta")]})
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path, body=None, expected=200):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)) as conn:
            headers = {"X-NT-Token": app.API_TOKEN, "Content-Type": "application/json"}
            payload = json.dumps(body) if body is not None else None
            conn.request("GET" if body is None else "POST", path, payload, headers)
            resp = conn.getresponse()
            data = json.loads(resp.read())
            self.assertEqual(resp.status, expected, data.get("error"))
            return data

    def queue(self, expected=200, **body):
        return self.request("/api/projects/queue/quality-queue", body, expected)

    def test_tags_search_memory_and_counts(self):
        p = self.proj
        texts = ["Alpha", "Beta", "はい。", "Locked", "Machine", "Plain", "Empty", "Old", "いいえ。", "Alpha"]
        save_json(p.ui_path, {"items": [{"text": s} for s in texts]})
        save_json(p.contexts_path, {"scenes": [{"scene_id": "yes", "entries": [{"text": "はい。"}]}]})
        p.update_cache({"Alpha": "目标Target", "Machine": "机翻", "Plain": "已译", "Old": "新译"})
        p.update_cache({"Locked": "人工", "いいえ。": ""}, source="manual", status="locked")
        record_to_translation_memory(p, {"はい。": "给你。", "いいえ。": "不用。"}, scene_id="give")
        record_to_translation_memory(p, {"はい。": "是的。"}, scene_id="yes")
        save_json(p.failed_path, {"Beta": "失败", "Old": "旧错误"})
        save_json(p.google_path, {"Machine": "机翻", "Locked": "旧译"})
        save_json(p.qa_path, {"issues": [{"src": "Alpha"}, {"src": "Beta", "category": "标点"}, {"src": "gone"}]})
        result = quality_queue(p)
        counts = {"failed": 1, "qa": 2, "memory": 1, "untranslated": 4, "locked": 2, "google": 1, "translated": 5}
        self.assertEqual(result["summary"]["counts"], counts)
        self.assertEqual(result["summary"]["coverage_pct"], 55.56)
        self.assertEqual(result["total"], 7)
        for kind, count in counts.items():
            self.assertEqual(quality_queue(p, kind=kind)["total"], count)
        rows = {row["src"]: row for row in result["items"]}
        self.assertEqual(rows["はい。"]["memory_dst"], "是的。")
        self.assertFalse(rows["はい。"]["dst"])
        self.assertEqual(rows["Alpha"]["note"], "")
        self.assertEqual(rows["Beta"]["note"], "失败；标点")
        quality_queue(p, change=change(rows["Alpha"]))
        self.assertEqual(quality_queue(p)["states"]["pending"], 6)
        self.assertEqual(quality_queue(p, kind="qa")["states"], {"pending": 1, "done": 1, "ignored": 0})
        for query in ("target", "ALPHA"):
            filtered = quality_queue(p, query=query, state="all")
            self.assertEqual(filtered["states"], {"pending": 0, "done": 1, "ignored": 0})
            self.assertEqual(filtered["summary"]["counts"], counts)
        p.update_cache({"Alpha": "修改"})
        self.assertEqual(quality_queue(p)["states"]["done"], 0)
        quality_queue(p, change=change(quality_queue(p, query="alpha")["items"][0]))
        save_json(p.qa_path, {"issues": [{"src": "Alpha", "detail": "不同问题"}]})
        self.assertEqual(quality_queue(p)["states"]["done"], 0)

    def test_http_filters_paging_and_conflicts(self):
        self.assertEqual(self.queue(page=999, size=0)["page"], 4)
        self.assertEqual(self.queue(page=-3, size=-5)["size"], 1)
        self.assertEqual(self.queue(page="1", size="9999")["size"], 200)
        for field, value in (("page", "abc"), ("page", None), ("size", []), ("size", True), ("page", 1.5)):
            self.assertIn("必须为整数", self.queue(400, **{field: value})["error"])
        for body in ({"kind": "bogus"}, {"state": "bogus"}, {"change": []}):
            self.queue(400, **body)
        row = self.queue()["items"][0]
        self.queue(400, change=change(row, "bogus"))
        self.assertIn("不存在", self.queue(409, change={**change(row), "src": "gone"})["error"])
        for filters in ({"query": "Beta"}, {"size": 1, "page": 2}):
            self.assertIn("当前页", self.queue(409, change=change(row), **filters)["error"])
        self.assertFalse(self.path.exists())
        self.queue(change=change(row))
        self.assertIn("已变化", self.queue(409, state="all", change=change(row))["error"])
        done = self.queue(state="done")["items"][0]
        self.queue(state="done", change=change(done, "ignored"))
        ignored = self.queue(state="ignored")["items"][0]
        self.queue(state="ignored", change=change(ignored, "pending"))
        self.assertEqual(self.queue()["total"], 4)

    def test_http_unknown_engine(self):
        for engine in ("unknown_xyz", "", "  ", None, "kirikiri", "generic"):
            self.proj.save_meta(engine=engine, hook_installed=True)
            page = self.queue()
            summary = page["summary"]
            self.assertEqual(summary["ocr_only"], engine not in ("generic", "kirikiri"))
            self.assertTrue(summary["ocr_fallback"])
            self.assertFalse(summary["can_mount"] or summary["mounted"] or summary["mount_ready"])
            self.queue(change=change(page["items"][0]))
            self.assertEqual(self.queue()["states"]["done"], 1)
        meta = self.proj.meta
        del meta["engine"]
        save_json(self.proj.meta_path, meta)
        self.assertTrue(self.queue()["summary"]["ocr_only"])

    def test_http_damage_matrix(self):
        self.check_damage_matrix(4)

    def test_witch_house_http_damage_matrix(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES") or "D:/download/KotoDeck测试")
        source = Path(os.environ.get("KOTODECK_WITCHHOUSE_DIR") or root / "rpgvx-witchhouse")
        if not source.is_dir():
            self.skipTest("需要 Witch House 样本")
        before = hashes(source)
        self.addCleanup(lambda: self.assertEqual(before, hashes(source)))
        shutil.copytree(source, self.game)
        adapter = detect_adapter(str(self.game))
        self.assertEqual(adapter.name, "rpgmaker_rgss")
        self.proj.set_engine(adapter.name)
        result = self.request("/api/projects/queue/extract", {})
        from tests.extraction_counts import current_count
        self.assertEqual(result["project"]["total_unique"], current_count('rpgvx-witchhouse', 967))
        self.check_damage_matrix(current_count('rpgvx-witchhouse', 967))

    def check_damage_matrix(self, total):
        page = self.queue()
        self.assertEqual(page["total"], total)
        first, second, third = page["items"][:3]
        self.queue(change=change(first))
        saved = json.loads(self.path.read_bytes())
        namespace = next(iter(saved["marks"]))
        valid = saved["marks"][namespace]
        bad_marks = ["broken", {"state": "done"}, {"version": 9, "state": "done"},
                     {"version": second["version"]}, {"state": "bogus", "version": second["version"]}]
        for bad in bad_marks:
            with self.subTest(mark=bad):
                mixed = {**valid, second["src"]: bad}
                save_json(str(self.path), {"version": 1, "marks": {namespace: mixed}})
                self.check_damaged_marks(second, third, expect_done=1)
        for data in ([], {"version": 1, "marks": []}, {"version": 1, "marks": {namespace: "bad"}}, None):
            with self.subTest(root=data):
                self.path.write_bytes(b'{' if data is None else json.dumps(data).encode())
                self.check_damaged_marks(second, third, expect_done=0)
        save_json(str(self.path), {"marks": {namespace: valid}})
        self.check_damaged_marks(second, third, expect_done=1)
        save_json(str(self.path), saved)
        for path in (self.proj.failed_path, self.proj.google_path, self.proj.qa_path):
            payloads = [b'[]', b'null', b'3', b'{', b'\xff']
            if path == self.proj.qa_path:
                payloads.extend([b'{"issues": 7}', b'{"issues": [42, {"src": [1]}]}'])
            for raw in payloads:
                with self.subTest(path=path, raw=raw):
                    Path(path).write_bytes(raw)
                    summary = self.request("/api/projects")["projects"][0]
                    self.assertEqual((summary["failed"], summary["google_fallback"]), (0, 0))
                    self.request("/api/projects/queue/entries")
                    self.request("/api/projects/queue/qa-issues")
                    result = self.queue(state="all")
                    self.assertEqual(result["total"], page["total"])
                    self.assertEqual(result["states"]["done"], 1)
                    self.assertIn(Path(path).name, result["warnings"][0])
                    self.assertIn("跳过", result["warnings"][0])
                    self.queue(change=change(second))
                    self.assertEqual(self.queue()["states"]["done"], 2)
                    self.assertEqual(Path(path).read_bytes(), raw)
                    save_json(str(self.path), saved)
            Path(path).unlink()
        self.check_combined_damage(saved, namespace, second, third)
        save_json(str(self.path), {"version": 2, "marks": [], "new_data": True})
        future = self.path.read_bytes()
        self.assertIn("升级", self.queue(400)["error"])
        self.queue(400, change=change(second))
        self.assertEqual(self.path.read_bytes(), future)

    def check_combined_damage(self, saved, namespace, second, third):
        p = self.proj
        active = p.meta["active_installation_id"]
        installs = p.get_installations()
        installs.append({"id": "other", "game_dir": str(self.root / "offline"), "engine": "godot"})
        p.save_meta(installations=installs)
        p.activate_installation("other")
        self.assertEqual(self.queue()['total'], 0)
        save_json(p.ui_path, {'items': [{'text': 'Other installation'}]})
        self.queue(change=change(self.queue()["items"][0], "ignored"))
        p.activate_installation(active)
        other = digest([p.id, "other", "godot"])
        data = json.loads(self.path.read_bytes())
        data["marks"][namespace][second["src"]] = "broken"
        save_json(str(self.path), data)
        for path in (p.failed_path, p.qa_path, p.google_path):
            save_json(path, [])
        page = self.queue()
        self.assertEqual(len(page["warnings"]), 4)
        self.assertEqual(page["states"]["done"], 1)
        with patch("core.library.quality_queue.backup_file_consistent", side_effect=PermissionError):
            self.assertIn("备份", self.queue(400, change=change(third))["error"])
            self.assertEqual(json.loads(self.path.read_bytes()), data)
        self.queue(change=change(third))
        kept = json.loads(self.path.read_bytes())["marks"]
        self.assertEqual(kept[other], data["marks"][other])
        self.assertEqual(kept[namespace].keys(), saved["marks"][namespace].keys() | {third["src"]})
        self.assertEqual(self.queue()["states"]["done"], 2)
        p.activate_installation("other")
        self.assertEqual(self.queue()["states"]["ignored"], 1)
        p.activate_installation(active)

    def check_damaged_marks(self, second, third, expect_done):
        original = self.path.read_bytes()
        page = self.queue(state="all")
        self.assertIn("quality_queue.json", page["warnings"][0])
        self.assertIn("跳过", page["warnings"][0])
        self.assertEqual(page["states"]["done"], expect_done)
        self.assertEqual(page["items"][1]["state"], "pending")
        self.assertEqual(self.path.read_bytes(), original)
        self.queue(change=change(third, "ignored"))
        page = self.queue()
        self.assertFalse(page["warnings"])
        self.assertEqual(page["states"]["done"], expect_done)
        self.assertEqual(page["states"]["ignored"], 1)
        self.assertIn(second["src"], [i["src"] for i in page["items"]])
        self.assertTrue(any(p.read_bytes() == original for p in self.path.parent.glob("quality_queue.json.bak.*")))

    def test_installation_isolation_and_cleanup(self):
        p = self.proj
        active = p.meta["active_installation_id"]
        installs = p.get_installations()
        for key, engine in (("offline", "godot"), ("removed", "renpy")):
            installs.append({"id": key, "game_dir": str(self.root / key), "engine": engine})
        p.save_meta(installations=installs)
        for key in ("offline", "removed", active):
            p.activate_installation(key)
            if key != active:
                self.assertEqual(self.queue()['total'], 0)
                save_json(p.ui_path, {'items': [{'text': key}]})
            self.assertEqual(self.queue()["states"]["done"], 0)
            self.queue(change=change(self.queue()["items"][0]))
        original = json.loads(self.path.read_bytes())["marks"]
        self.assertEqual(len(original), 3)
        p.remove_installation("removed")
        original[digest([p.id, active, "renpy"])]["Beta"] = 3
        save_json(str(self.path), {"version": 1, "marks": original})
        self.queue(change=change(self.queue()["items"][0], "ignored"))
        kept = json.loads(self.path.read_bytes())["marks"]
        self.assertNotIn(digest([p.id, "removed", "renpy"]), kept)
        offline = digest([p.id, "offline", "godot"])
        self.assertEqual(kept[offline], original[offline])
        p.activate_installation("offline")
        self.assertEqual(self.queue()["states"]["done"], 1)
        p.activate_installation(active)
        self.assertEqual(self.queue()["states"], {"done": 1, "ignored": 1, "pending": 2})
