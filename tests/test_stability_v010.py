"""v0.10.0-beta 稳定性专项回归测试：
1. 统一任务契约、进度规范化、同项目互斥(409)与取消后 SSE 正常结束；
2. 翻译 worker 异常不再静默吞掉，记录 worker_errors 与 partial_failure；
3. SQLite CacheStore 按主键按需查询 (get / get_many / count_entries / count_existing)；
4. Runtime API 外部网页 Origin 403 拦截与单游戏独立 runtime_token 隔离。
"""
import http.client
import http.server
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import core.common as common_mod
import core.project as project_mod
import core.translator as translator_mod
import server.app as server_app
import server.tasks as tasks_mod


class TestStabilityV010(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_stab_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_task_contract_exclusive_and_sse_closes_on_cancel(self):
        gate = threading.Event()

        def slow_job(cb, stop_ev):
            cb({"phase": "running", "total_items": 100, "translated": 40})
            while not stop_ev.is_set() and not gate.is_set():
                time.sleep(0.02)
            return {"ok": True}

        tid = tasks_mod.start_bg_task(
            slow_job,
            task_type="translate",
            project_id="game_a",
            title="智能翻译 · Game A",
            exclusive=True,
        )
        try:
            # 同项目同类型或跨类型（如 translate 与 proofread/upgrade）互斥均应抛出 TaskConflictError
            with self.assertRaises(tasks_mod.TaskConflictError):
                tasks_mod.start_bg_task(
                    slow_job,
                    task_type="translate",
                    project_id="game_a",
                    title="智能翻译 · Game A",
                    exclusive=True,
                )
            with self.assertRaises(tasks_mod.TaskConflictError):
                tasks_mod.start_bg_task(
                    slow_job,
                    task_type="proofread",
                    project_id="game_a",
                    title="智能润色 · Game A",
                    exclusive=True,
                )
            # 不同项目之间的后台任务互不阻塞
            other_tid = tasks_mod.start_bg_task(
                lambda _cb, _s: {"ok": True},
                task_type="proofread",
                project_id="game_b",
                title="智能润色 · Game B",
                exclusive=True,
            )
            self.assertNotEqual(other_tid, tid)
            # 等待回调更新并校验规范化 percent
            for _ in range(30):
                st = tasks_mod.get_task(tid)
                if st and isinstance(st.get("progress"), dict) and st["progress"].get("percent") == 40:
                    break
                time.sleep(0.02)
            st = tasks_mod.get_task(tid)
            self.assertEqual(st["title"], "智能翻译 · Game A")
            self.assertEqual(st["progress"]["percent"], 40)

            # 启动 HTTP 服务并订阅 SSE，取消后 SSE 流应立即收到 cancelled 并关闭
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def trigger_cancel():
                    time.sleep(0.15)
                    tasks_mod.cancel_task(tid)

                threading.Thread(target=trigger_cancel, daemon=True).start()
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", f"/api/tasks/{tid}/stream?token={server_app.API_TOKEN}")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                raw = resp.read().decode("utf-8")
                conn.close()
                frames = [
                    json.loads(line[6:])
                    for line in raw.splitlines()
                    if line.startswith("data: ")
                ]
                self.assertTrue(frames)
                self.assertEqual(frames[-1]["status"], "cancelled")
            finally:
                srv.shutdown()
                srv.server_close()
        finally:
            gate.set()

    def test_translator_records_worker_exception_instead_of_swallowing(self):
        proj = project_mod.Project("proj_worker_err")
        common_mod.save_json(proj.contexts_path, {"scenes": []})
        common_mod.save_json(
            proj.ui_path,
            {"items": [{"id": "ui:1", "text": "Hello brave new world"}]},
        )
        cfg = {"engine": "llm", "api_key": "sk-test", "workers": 1}

        with mock.patch.object(translator_mod.Translator, "run", side_effect=RuntimeError("db_boom")):
            res = translator_mod.translate_project(proj, cfg)

        self.assertTrue(res["partial_failure"])
        self.assertEqual(len(res["worker_errors"]), 1)
        self.assertIn("db_boom", res["worker_errors"][0]["error"])

    def test_cache_store_indexed_queries_and_runtime_no_full_load(self):
        proj = project_mod.Project("proj_sqlite_idx")
        proj.update_cache(
            {"Apple": "苹果", "Banana": "香蕉", "You have {{N}} coins": "你有 {{N}} 枚金币"},
            source="llm",
            return_dict=False,
        )
        self.assertEqual(proj.get_cached("Apple"), "苹果")
        self.assertIsNone(proj.get_cached("NonExist"))
        self.assertEqual(proj.get_cached_many(["Apple", "NonExist"]), {"Apple": "苹果"})
        self.assertEqual(proj.count_cache(), 3)
        self.assertEqual(proj.count_cached_sources(["Apple", "Banana", "Missing"]), 2)

        # Runtime 查询命中缓存时不应触发全表 load_cache()
        with mock.patch.object(proj, "load_cache", side_effect=AssertionError("should not full-load cache")):
            res = translator_mod.translate_runtime_texts(
                proj,
                ["Apple", "You have 42 coins"],
                {"engine": "llm", "api_key": ""},
            )
        self.assertEqual(res["translations"]["Apple"], "苹果")
        self.assertEqual(res["translations"]["You have 42 coins"], "你有 42 枚金币")

    def test_runtime_origin_blocking_and_per_game_token_isolation(self):
        proj_a = project_mod.Project("game_alpha")
        proj_b = project_mod.Project("game_beta")
        proj_a.update_cache({"Hello": "你好A"}, return_dict=False)
        proj_b.update_cache({"Hello": "你好B"}, return_dict=False)
        tok_a = proj_a.ensure_runtime_token()
        tok_b = proj_b.ensure_runtime_token()
        self.assertNotEqual(tok_a, tok_b)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # 1) 外部恶意网页 Origin 访问 /api/runtime/dict 必须返回 403 且无 CORS *
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "GET",
                f"/api/runtime/dict?project_id={proj_a.id}",
                headers={"Origin": "https://evil.example.com"},
            )
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 403)
            self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"))
            conn.close()

            # 2) 游戏 A 的 runtime_token 访问游戏 A 成功
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "GET",
                f"/api/runtime/dict?project_id={proj_a.id}",
                headers={"X-NT-Runtime-Token": tok_a},
            )
            r = conn.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertEqual(data["dict"]["Hello"], "你好A")
            conn.close()

            # 3) 拿游戏 A 的 runtime_token 越权访问游戏 B 必须返回 403
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "GET",
                f"/api/runtime/dict?project_id={proj_b.id}",
                headers={"X-NT-Runtime-Token": tok_a},
            )
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 403)
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
