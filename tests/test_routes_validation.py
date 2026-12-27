"""通过真实 HTTP 入口复验扫盘、识别与提取的异常请求。"""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from core.library.project import Project
from core.library.search_title_helper import fill_hidden_search_title_zh, fill_hidden_search_titles_batch
from server.app import API_TOKEN, Handler


class RouteValidationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("core.library.project.PROJECTS_DIR", str(root / "projects")))
        self.games = root / "games"
        self.games.mkdir()
        self.server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        thread = Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, body=None, *, status=400):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            if body is not None and not isinstance(body, bytes):
                body = json.dumps(body).encode()
            conn.request("GET" if body is None else "POST", "/api/" + path, body,
                         {"X-NT-Token": API_TOKEN, "Content-Type": "application/json"})
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data)
            return data
        finally:
            conn.close()

    def test_path_and_depth_validation(self):
        for action, key in (("scan", "root_dir"), ("identify", "game_dir")):
            for value in (123, [str(self.games)], True, False, {}, []):
                with self.subTest(action=action, value=value):
                    error = self.request("projects/" + action, {key: value})["error"]
                    self.assertIn("字符串", error)
        for depth in ("abc", 1.25, True, None, []):
            error = self.request("projects/scan", {"root_dir": str(self.games), "max_depth": depth})["error"]
            self.assertIn("整数", error)
        for depth in (0, "5"):
            result = self.request("projects/scan", {"path": str(self.games), "max_depth": depth}, status=200)
            self.assertEqual(result["count"], 0)

    def test_extract_rejects_non_object_body(self):
        Project("madfather").save_meta(engine="wolf", game_dir=str(self.games))
        for body in (b"null", [], [1], True, 123, "zh"):
            self.assertIn("JSON 对象", self.request("projects/madfather/extract", body)["error"])

    def test_hidden_title_edit_during_translation_and_manual_clear_survive_reload(self):
        for mode in ("single", "batch", "llm"):
            project = Project(mode)
            title = "Butterfly Soup"
            project.save_meta(engine="renpy", name=title, game_dir=str(self.games))
            url = f"projects/{mode}/update-meta"
            items = [(project, {"id": mode, "raw_title": title})]

            def edit_while_waiting(*args, url=url, **kwargs):
                self.request(url, {"search_title_zh": "Butterfly 手选"}, status=200)
                return "蝴蝶汤"

            if mode == "single":
                self.assertEqual(fill_hidden_search_title_zh(project, title, google_translate_fn=edit_while_waiting), "")
            elif mode == "batch":
                self.assertEqual(fill_hidden_search_titles_batch(items, google_translate_fn=edit_while_waiting), 0)
            else:
                self.assertEqual(fill_hidden_search_titles_batch(
                    items, {"protocol": "ollama", "model": "local"},
                    call_llm_fn=lambda *_: json.dumps({"llm": edit_while_waiting()}),
                ), 0)
            self.assertEqual(Project(mode).meta["search_title_zh"], "Butterfly 手选")
            self.request(url, {"search_title_zh": ""}, status=200)
            self.assertEqual(fill_hidden_search_titles_batch(items, google_translate_fn=self.fail), 0)
            self.assertEqual(fill_hidden_search_title_zh(Project(mode), title, google_translate_fn=self.fail), "")
            self.assertEqual(project.meta["search_title_zh_kind"], "manual")
            self.assertEqual(project.meta["search_title_zh"], "")

    def test_malformed_json_and_unknown_endpoints(self):
        self.assertIn("第 1 行，第 2 列", self.request("projects/scan", b"{bad")["error"])
        self.assertIn("编码", self.request("projects/scan", b"\xff")["error"])
        for path in ("tasks/missing", "tasks/missing/stream"):
            self.assertEqual(self.request(path, status=404)["error"], "任务不存在")
        for body in (None, {}):
            self.assertEqual(self.request("unknown", body, status=404)["error"], "接口不存在")
