"""B2 预算控制、按模型定价、预估/实际分离、限流退避与队列持久化重启续传验收测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import project, translator
from core.common import save_json
from core.translation.budget import (
    RateLimitBackoff,
    calculate_actual_cost,
    estimate_project_translation,
    resolve_model_pricing,
)
from core.translation.task_queue import TaskQueueStore
from server import app as server_app, routes_queue


class B2BudgetAndQueueTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project.Project("b2_game")
        self.proj.save_meta(name="BudgetVN", engine="renpy", source_lang="ja", game_dir=str(self.tmp))
        self.model = self.enterContext(patch.object(translator, "call_llm_with_usage"))

    def _seed(self, lines: list[str]):
        save_json(self.proj.contexts_path, {
            "scenes": [{"scene_id": "s1", "entries": [{"id": f"e{i}", "text": t} for i, t in enumerate(lines)]}]
        })
        save_json(self.proj.ui_path, {"items": []})

    def test_custom_model_pricing_and_estimated_vs_actual_separation(self):
        """按模型配置价格，清晰区分预估用量与实际累计用量。"""
        self._seed(["おはよう、美咲。", "今日もいい天気だね。"])
        st = {
            "engine": "llm",
            "protocol": "openai",
            "model": "my-custom-llm",
            "price_input_per_m": 10.0,
            "price_output_per_m": 40.0,
            "price_cached_per_m": 2.0,
            "batch_size": 1,
        }
        pricing = resolve_model_pricing(st)
        self.assertEqual(pricing["pricing_source"], "custom")
        self.assertEqual(pricing["input_cny_per_m"], 10.0)
        self.assertEqual(pricing["cached_cny_per_m"], 2.0)

        # 缓存命中 500k + 普通输入 500k + 输出 250k = 1.0 + 5.0 + 10.0 = 16.0 元
        cost = calculate_actual_cost(
            {"prompt_tokens": 1_000_000, "cached_tokens": 500_000, "completion_tokens": 250_000},
            pricing,
        )
        self.assertEqual(cost, 16.0)

        # 翻译前：预估 > 0，实际 = 0
        est_before = estimate_project_translation(self.proj, st)
        self.assertEqual(est_before["estimated"]["missing_lines"], 2)
        self.assertGreater(est_before["estimated"]["cost_cny"], 0)
        self.assertEqual(est_before["actual"]["runs_count"], 0)
        self.assertEqual(est_before["actual"]["total_cost_cny"], 0.0)

        # 翻译 1 条后：预估减半，实际记录真实 token 与费用
        self.model.return_value = (
            json.dumps([{"id": "1", "dst": "早安，美咲。"}], ensure_ascii=False),
            {"prompt_tokens": 100_000, "completion_tokens": 50_000, "cached_tokens": 0},
        )
        res = translator.translate_project(
            self.proj, {**st, "workers": 1, "rounds": 1, "limit": 1, "google_fallback": False}
        )
        # 100k*10/1M + 50k*40/1M = 1.0 + 2.0 = 3.0 元
        self.assertEqual(res["actual_cost_cny"], 3.0)
        est_after = estimate_project_translation(self.proj, st)
        self.assertEqual(est_after["estimated"]["missing_lines"], 1)
        self.assertEqual(est_after["actual"]["runs_count"], 1)
        self.assertEqual(est_after["actual"]["total_cost_cny"], 3.0)
        self.assertEqual(est_after["actual"]["total_prompt_tokens"], 100_000)

    def test_budget_limit_pauses_cleanly_and_resume_finishes_remaining(self):
        """触达预算上限立即暂停，已翻入库且剩余不记失败；放开预算后仅续翻剩余句。"""
        self._seed(["第1句の台詞。", "第2句の台詞。", "第3句の台詞。"])
        calls = []

        def fake_llm(_cfg, msgs):
            payload = json.loads(msgs[-1]["content"])
            req_lines = [x for x in payload["lines"] if "id" in x]
            calls.append([x["src"] for x in req_lines])
            out = [{"id": x["id"], "dst": f"译文:{x['src']}"} for x in req_lines]
            # 每次调用消耗 1.0 元（input 100k * 10/1M）
            return json.dumps(out, ensure_ascii=False), {"prompt_tokens": 100_000, "completion_tokens": 0, "cached_tokens": 0}

        self.model.side_effect = fake_llm
        base_cfg = {
            "engine": "llm", "protocol": "openai", "model": "custom-m",
            "price_input_per_m": 10.0, "price_output_per_m": 0.0,
            "batch_size": 1, "workers": 1, "rounds": 1, "google_fallback": False,
        }
        # 预算上限 1.5 元 -> 第 1 批(1.0)通过，第 2 批(2.0 >= 1.5)触发预算暂停，第 3 批不再请求
        r1 = translator.translate_project(self.proj, {**base_cfg, "budget_limit_cny": 1.5})
        self.assertTrue(r1["paused_by_budget"])
        self.assertFalse(r1["cancelled"])
        self.assertEqual(r1["translated"], 2)
        self.assertEqual(r1["failed"], 0)
        self.assertEqual(r1["skipped"], 1)
        self.assertEqual(r1["actual_cost_cny"], 2.0)
        self.assertEqual(len(calls), 2)

        # 放开预算续传 -> 仅翻译第 3 句
        calls.clear()
        r2 = translator.translate_project(self.proj, {**base_cfg, "budget_limit_cny": 0.0})
        self.assertFalse(r2["paused_by_budget"])
        self.assertEqual(r2["reused"], 2)
        self.assertEqual(r2["translated"], 1)
        self.assertEqual(calls, [["第3句の台詞。"]])

    def test_rate_limit_exponential_backoff_and_retry_after(self):
        """限流退避：连续 429 指数递增，支持 Retry-After，成功后重置。"""
        sleeps = []
        backoff = RateLimitBackoff(base_delay=1.0, max_delay=10.0, jitter=0.0, sleep_fn=sleeps.append)
        self.assertEqual(backoff.wait(RuntimeError("HTTP 429 Too Many Requests")), 1.0)
        self.assertEqual(backoff.wait(RuntimeError("HTTP 429 Too Many Requests")), 2.0)
        self.assertEqual(backoff.wait(RuntimeError("HTTP 429 Retry-After: 5")), 5.0)
        backoff.on_success()
        self.assertEqual(backoff.wait(RuntimeError("HTTP 429")), 1.0)
        self.assertEqual(sleeps, [1.0, 2.0, 5.0, 1.0])

        # 集成到 Translator：首次 429 后退避并重试成功
        self._seed(["限流テスト文"])
        rl_sleeps = []
        self.model.side_effect = [
            RuntimeError("HTTP 429 Too Many Requests"),
            (json.dumps([{"id": "1", "dst": "限流测试句"}], ensure_ascii=False), {"prompt_tokens": 100, "completion_tokens": 50}),
        ]
        res = translator.translate_project(self.proj, {
            "engine": "llm", "workers": 1, "rounds": 2, "google_fallback": False,
            "rate_limit_base_delay": 0.5, "_sleep_fn": rl_sleeps.append,
        })
        self.assertEqual(res["translated"], 1)
        self.assertEqual(res["rate_limit_retries"], 1)
        self.assertEqual(len(rl_sleeps), 1)

    def test_queue_persistence_secret_stripping_restart_recovery_and_http_resume(self):
        """队列持久化不存明文密钥；模拟重启恢复 interrupted 状态并通过 HTTP 续传完成剩余句。"""
        self._seed(["中断前の文", "再開後の文"])
        self.proj.update_cache({"中断前の文": "中断前已完成"}, source="llm", status="auto")

        qpath = str(self.tmp / "projects" / "_task_queue.json")
        store1 = TaskQueueStore(queue_path=qpath)
        item = store1.enqueue(
            project_id=self.proj.id,
            action="translate",
            title="智能翻译 · BudgetVN",
            payload={"api_key": "sk-secret-must-not-persist", "batch_size": 5},
            status="running",
            budget_limit_cny=10.0,
        )
        # 确认磁盘 JSON 不含明文密钥
        raw_disk = Path(qpath).read_text(encoding="utf-8")
        self.assertNotIn("sk-secret-must-not-persist", raw_disk)

        # 模拟进程重启：新建 Store 实例，自动将 running 标记为 interrupted
        store2 = TaskQueueStore(queue_path=qpath)
        recovered = store2.list_items()
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["status"], "interrupted")

        # 通过 HTTP /api/queue 与 /api/queue/resume 续传完成剩余句
        self.model.return_value = (
            json.dumps([{"id": "1", "dst": "重启续传完成"}], ensure_ascii=False),
            {"prompt_tokens": 200, "completion_tokens": 80},
        )
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def req(method, path, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        fake_settings = {
            "engine": "llm", "protocol": "openai", "api_base": "http://localhost", "api_key": "sk-live",
            "model": "deepseek-chat", "temperature": 0.3, "batch_size": 10, "workers": 1, "timeout": 30,
            "llm_profiles": [], "model_pricing": {},
        }
        with patch.object(routes_queue, "DEFAULT_TASK_QUEUE", store2), \
             patch.object(server_app, "_load_settings", return_value=fake_settings):
            st_q, qdata = req("GET", "/api/queue")
            self.assertEqual(st_q, 200)
            self.assertEqual(qdata["items"][0]["id"], item["id"])

            st_res, rdata = req("POST", "/api/queue/resume", {"queue_id": item["id"], "budget_limit_cny": 20.0})
            self.assertEqual(st_res, 200)
            self.assertTrue(rdata["task_id"])

            # 等待后台续传任务完成
            for _ in range(40):
                cur = store2.get(item["id"])
                if cur and cur["status"] == "done":
                    break
                time.sleep(0.05)
            self.assertEqual(store2.get(item["id"])["status"], "done")
            self.assertEqual(self.proj.get_cached("再開後の文"), "重启续传完成")

    def test_progress_percent_prefers_items_over_jobs_and_budget_pause_not_100(self):
        """回归问题 55：预算暂停/取消时 done_jobs==total_jobs 不得导致 percent 跳至 100%。"""
        from server.tasks import _normalize_progress, get_task, start_bg_task

        norm = _normalize_progress({
            "phase": "running",
            "total_jobs": 1000,
            "done_jobs": 1000,
            "total_items": 58870,
            "translated": 149,
            "failed": 0,
        })
        self.assertEqual(norm["percent"], 0)

        # 整数 percent=1 表示 1%，不得误乘 100 变成 100%
        self.assertEqual(_normalize_progress({"percent": 1})["percent"], 1)

        # 预算暂停结束的任务保留真实条目百分比，不强置为 100%
        def _fake_budget_paused(cb, stop_ev):
            cb({"phase": "running", "total_jobs": 500, "done_jobs": 500, "total_items": 58870, "translated": 149, "failed": 0})
            stop_ev.set()
            return {"translated": 149, "total_items": 58870, "paused_by_budget": True}

        tid = start_bg_task(_fake_budget_paused, task_type="translate", project_id=self.proj.id, title="预算测试")
        for _ in range(40):
            t = get_task(tid)
            if t and t["status"] != "running":
                break
            time.sleep(0.02)
        t = get_task(tid)
        self.assertEqual(t["status"], "done")
        self.assertEqual(t["progress"]["phase"], "paused_budget")
        self.assertLess(t["progress"]["percent"], 5)

        # 嵌套 pipeline（升级任务）预算暂停时同样按真实 translated/total_items 校正百分比，不强置 100%
        def _fake_nested_budget_paused(cb, stop_ev):
            cb({"phase": "translate", "done_jobs": 3, "total_jobs": 5})
            stop_ev.set()
            return {"pipeline": {"paused_by_budget": True, "stages": {"translate": {"translated": 10, "total_items": 1000, "failed": 0, "paused_by_budget": True}}}}

        tid2 = start_bg_task(_fake_nested_budget_paused, task_type="upgrade", project_id=self.proj.id, title="升级预算测试")
        for _ in range(40):
            t2 = get_task(tid2)
            if t2 and t2["status"] != "running":
                break
            time.sleep(0.02)
        t2 = get_task(tid2)
        self.assertEqual(t2["status"], "done")
        self.assertEqual(t2["progress"]["phase"], "paused_budget")
        self.assertEqual(t2["progress"]["percent"], 1)

