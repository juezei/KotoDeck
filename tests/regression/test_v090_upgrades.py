"""NextTrans v0.9.0 竞品吸收改造（Batch 1 Runtime 保护 + Batch 2 上下文双层缓存 + Batch 3 GalTransl 风格策略）回归测试。"""
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from core.common import APP_VERSION
from core.llm import NonRetryableHTTP
import core.project as proj_mod
from core.project import Project
from core.rules import apply_post_rules, apply_pre_rules, normalize_rules
from core import runtime_guard as rg
from core import translator as tr_mod
import server.app as server_app


class TestV090Upgrades(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexttrans_v090_")
        self._orig_projects_dir = proj_mod.PROJECTS_DIR
        proj_mod.PROJECTS_DIR = os.path.join(self.tmp, "projects")
        os.makedirs(proj_mod.PROJECTS_DIR, exist_ok=True)
        rg.RUNTIME_CIRCUIT.reset()
        rg.RUNTIME_METRICS.reset()

    def tearDown(self):
        proj_mod.PROJECTS_DIR = self._orig_projects_dir
        rg.RUNTIME_CIRCUIT.reset()
        rg.RUNTIME_METRICS.reset()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── Batch 1: Runtime 空白标准化、数字模板化、熔断器、并发保护与指标 API ──
    def test_batch1_ws_normalization_and_numeric_template(self):
        proj = Project("rt_tpl_proj")
        proj.save_meta(name="RTTpl", engine="unity")
        proj.update_cache({"Start Game": "开始游戏"}, source="llm")

        llm_calls = []

        def fake_call_llm(cfg, messages, *args, **kwargs):
            llm_calls.append(messages)
            return json.dumps([{"id": "0", "dst": "你有 3 个物品。"}], ensure_ascii=False)

        with mock.patch.object(tr_mod, "call_llm", side_effect=fake_call_llm):
            # 1) 空白标准化命中（不调 LLM，保留首尾空白）
            res_ws = tr_mod.translate_runtime_texts(
                proj, ["  Start   Game  "],
                cfg={"api_key": "k", "model": "m", "api_url": "http://x", "google_fallback": False},
            )
            self.assertEqual(res_ws["translations"]["  Start   Game  "], "  开始游戏  ")
            self.assertEqual(len(llm_calls), 0)

            # 2) 首次翻译带数字短句 -> 自动生成 {{N}} 模板缓存
            res_n1 = tr_mod.translate_runtime_texts(
                proj, ["You have 3 items."],
                cfg={"api_key": "k", "model": "m", "api_url": "http://x", "google_fallback": False},
            )
            self.assertEqual(res_n1["translations"]["You have 3 items."], "你有 3 个物品。")
            self.assertEqual(len(llm_calls), 1)

            # 3) 同结构不同数字 -> 命中数字模板缓存，0 次新增 LLM 调用
            res_n2 = tr_mod.translate_runtime_texts(
                proj, ["You have 12 items."],
                cfg={"api_key": "k", "model": "m", "api_url": "http://x", "google_fallback": False},
            )
            self.assertEqual(res_n2["translations"]["You have 12 items."], "你有 12 个物品。")
            self.assertEqual(len(llm_calls), 1)

        snap = rg.RUNTIME_METRICS.snapshot()
        self.assertGreaterEqual(snap["ws_hits"], 1)
        self.assertGreaterEqual(snap["template_hits"], 1)
        self.assertGreater(snap["hit_rate"], 0.0)

    def test_batch1_circuit_breaker_and_concurrency_guard_and_stats_api(self):
        proj_a = Project("cb_proj_a")
        proj_a.save_meta(name="CBA", engine="tyrano")
        proj_b = Project("cb_proj_b")
        proj_b.save_meta(name="CBB", engine="tyrano")

        cb = rg.RuntimeCircuitBreaker(fail_threshold=2, cooldown_sec=60.0)
        with mock.patch.object(tr_mod, "RUNTIME_CIRCUIT", cb):
            with mock.patch.object(tr_mod, "call_llm", side_effect=RuntimeError("boom")):
                # 连续失败 2 次触发项目 A 熔断
                tr_mod.translate_runtime_texts(proj_a, ["Fail 1"], cfg={"api_key": "k", "model": "m", "google_fallback": False})
                tr_mod.translate_runtime_texts(proj_a, ["Fail 2"], cfg={"api_key": "k", "model": "m", "google_fallback": False})
                self.assertTrue(cb.is_open(proj_a.id))
                # 项目 B 不受项目 A 熔断影响
                self.assertFalse(cb.is_open(proj_b.id))

                # 第 3 次请求项目 A 应被熔断直接拦截，不再调 LLM
                with mock.patch.object(tr_mod, "call_llm") as m_llm:
                    r3 = tr_mod.translate_runtime_texts(proj_a, ["Fail 3"], cfg={"api_key": "k", "model": "m", "google_fallback": False})
                    self.assertTrue(r3.get("circuit_open"))
                    m_llm.assert_not_called()

        # 并发保护：当并发槽耗尽时应丢弃并计数
        cg = rg.RuntimeConcurrencyGuard(max_global=1, max_per_project=1)
        self.assertTrue(cg.try_acquire(proj_a.id))
        with mock.patch.object(tr_mod, "RUNTIME_CONCURRENCY", cg):
            r_drop = tr_mod.translate_runtime_texts(proj_a, ["Overload"], cfg={"api_key": "k", "model": "m", "google_fallback": False})
            self.assertEqual(r_drop.get("dropped"), 1)
        cg.release(proj_a.id)

        # HTTP GET /api/runtime/stats 返回有效指标
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/runtime/stats")
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("hit_rate", data["stats"])
            self.assertIn("circuit_open_blocked", data["stats"])
            self.assertIn("dropped", data["stats"])
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()

    # ── Batch 2: 上下文感知双层缓存（多上下文同句异译 + 五级优先级 + 边界通配 + API） ──
    def test_batch2_context_cache_five_tier_priority_and_api(self):
        proj = Project("ctx_cache_proj")
        proj.save_meta(name="CtxCache", engine="renpy")

        # 1) 同一原文在 3 个上下文中保存 3 份不同译文
        proj.update_context_cache([
            {"src": "そうですか。", "dst": "是吗？那太好了。", "speaker": "alice", "scene_id": "ch1", "prev_src": "合格したよ！", "next_src": "おめでとう！"},
            {"src": "そうですか。", "dst": "这样啊……", "speaker": "alice", "scene_id": "ch2", "prev_src": "残念ながら…", "next_src": "ごめんね。"},
            {"src": "そうですか。", "dst": "哦，是吗。", "speaker": "bob", "scene_id": "ch3", "prev_src": "今日は雨だ。", "next_src": "帰ろう。"},
        ], source="llm", status="auto")

        # 全局自动译文
        proj.update_cache({"そうですか。": "是这样吗。"}, source="llm", status="auto")

        # 验证自动上下文优先于自动全局
        r_a = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch1", prev_src="合格したよ！", next_src="おめでとう！")
        r_b = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch2", prev_src="残念ながら…", next_src="ごめんね。")
        r_c = proj.resolve_cached("そうですか。", speaker="bob", scene_id="ch3", prev_src="今日は雨だ。", next_src="帰ろう。")
        r_other = proj.resolve_cached("そうですか。", speaker="charlie", scene_id="ch9", prev_src="X", next_src="Y")
        self.assertEqual(r_a["dst"], "是吗？那太好了。")
        self.assertEqual(r_a["tier"], "context_auto")
        self.assertEqual(r_b["dst"], "这样啊……")
        self.assertEqual(r_c["dst"], "哦，是吗。")
        self.assertEqual(r_other["dst"], "是这样吗。")
        self.assertEqual(r_other["tier"], "global_auto")

        # 分片边界通配：仅提供前句（next_src=""）也能命中同 speaker/scene 上下文
        r_boundary = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch1", prev_src="合格したよ！", next_src="")
        self.assertEqual(r_boundary["dst"], "是吗？那太好了。")
        self.assertEqual(r_boundary["tier"], "context_auto")

        # 2) 人工锁定全局译文应优先于自动上下文译文
        proj.update_cache({"そうですか。": "原来如此（全局锁定）"}, source="manual", status="locked")
        r_glb_lock = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch1", prev_src="合格したよ！", next_src="おめでとう！")
        self.assertEqual(r_glb_lock["dst"], "原来如此（全局锁定）")
        self.assertEqual(r_glb_lock["tier"], "global_locked")

        # 3) 人工锁定上下文译文应具有最高优先级（压过全局锁定）
        proj.update_context_cache([
            {"src": "そうですか。", "dst": "真的吗？太棒了！（上下文锁定）", "speaker": "alice", "scene_id": "ch1", "prev_src": "合格したよ！", "next_src": "おめでとう！"},
        ], source="manual", status="locked", respect_locked=False)
        r_ctx_lock = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch1", prev_src="合格したよ！", next_src="おめでとう！")
        self.assertEqual(r_ctx_lock["dst"], "真的吗？太棒了！（上下文锁定）")
        self.assertEqual(r_ctx_lock["tier"], "context_locked")

        # 4) 自动写入（respect_locked=True）绝不覆盖人工锁定上下文项
        proj.update_context_cache([
            {"src": "そうですか。", "dst": "被覆盖的错误译文", "speaker": "alice", "scene_id": "ch1", "prev_src": "合格したよ！", "next_src": "おめでとう！"},
        ], source="llm", status="auto", respect_locked=True)
        r_after = proj.resolve_cached("そうですか。", speaker="alice", scene_id="ch1", prev_src="合格したよ！", next_src="おめでとう！")
        self.assertEqual(r_after["dst"], "真的吗？太棒了！（上下文锁定）")

        # 5) HTTP GET/POST /api/projects/<id>/context-cache
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "GET",
                f"/api/projects/{proj.id}/context-cache",
                headers={"X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            body = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertEqual(len(body["entries"]), 3)
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()

    # ── Batch 3A: 条件词典（scope/speaker/scene/condition/priority/once） ──
    def test_batch3_conditional_dictionary(self):
        rules = normalize_rules({
            "conditional": [
                {
                    "src": "先輩",
                    "dst": "学长",
                    "phase": "pre",
                    "scope": "dialogue",
                    "speaker": "alice",
                    "scene": "school",
                    "condition": {"contains": ["学校"]},
                    "priority": 200,
                    "enabled": True,
                },
                {
                    "src": "先輩",
                    "dst": "前辈",
                    "phase": "pre",
                    "scope": "dialogue",
                    "priority": 100,
                    "enabled": True,
                },
                {
                    "src": "好",
                    "dst": "太棒了",
                    "phase": "post",
                    "scope": "dialogue",
                    "condition": {"prev_contains": ["恭喜"]},
                    "once": True,
                },
            ]
        })

        # 命中高优先级 school + alice + contains=["学校"]
        out1, _ = apply_pre_rules(
            "先輩、学校に行こう", rules,
            context={"scope": "dialogue", "speaker": "alice", "scene_id": "ch1_school"},
        )
        self.assertEqual(out1, "学长、学校に行こう")

        # 不在 school 场景 -> 回落到低优先级通用对话规则
        out2, _ = apply_pre_rules(
            "先輩、おはよう", rules,
            context={"scope": "dialogue", "speaker": "bob", "scene_id": "ch2_home"},
        )
        self.assertEqual(out2, "前辈、おはよう")

        # UI 作用域不触发 dialogue 规则
        out3, _ = apply_pre_rules(
            "先輩", rules,
            context={"scope": "ui", "speaker": "", "scene_id": "menu"},
        )
        self.assertEqual(out3, "先輩")

        # 译后条件词典（prev_contains + once=True 只替换一次）
        post_out = apply_post_rules(
            "好好", rules, saved_dnt=[],
            context={"scope": "dialogue", "prev_src": "恭喜你！"},
        )
        self.assertEqual(post_out, "太棒了好")

    # ── Batch 3B: 失败分类 + XML 协议自动切换 + 可选多轮会话（连续/断裂/失败重置） ──
    def test_batch3_failure_classification_xml_fallback_and_multi_turn_session(self):
        self.assertGreaterEqual(tuple(int(x) for x in APP_VERSION.partition('-')[0].split(".")), (0, 9, 0))
        self.assertEqual(tr_mod.classify_translation_failure(exc=NonRetryableHTTP("401")), "auth")
        self.assertEqual(tr_mod.classify_translation_failure(exc=RuntimeError("HTTP 429 rate limit")), "rate_limit")
        self.assertEqual(tr_mod.classify_translation_failure(exc=TimeoutError("timed out")), "timeout_net")
        self.assertEqual(tr_mod.classify_translation_failure(has_refusal=True), "refusal")
        self.assertEqual(tr_mod.classify_translation_failure(raw_out="not json at all", got={}), "format_error")
        self.assertEqual(tr_mod.classify_translation_failure(has_token_err=True), "token_error")

        proj = Project("mt_sess_proj")
        proj.save_meta(name="MTSess", engine="renpy")
        cfg = {
            "api_key": "k", "model": "m", "api_url": "http://x",
            "context_mode": "hybrid", "rounds": 2, "google_fallback": False,
        }
        tr = tr_mod.Translator(proj, cfg, cache={}, hints=tr_mod.Hints([], {}), source_lang="en")

        seen_prompts = []
        call_idx = 0

        def fake_llm_usage(c, msgs):
            nonlocal call_idx
            call_idx += 1
            seen_prompts.append(msgs)
            # 第 1 批（连续段 0..1）：正常 JSON 成功 -> 写入会话历史
            if call_idx == 1:
                return json.dumps([{"id": "1", "dst": "你好。"}], ensure_ascii=False), {}
            # 第 2 批（连续段 1..2）：应携带第 1 批历史（len(msgs) == 4）；故意返回损坏格式触发 format_error
            if call_idx == 2:
                return "Here is the translation without json!", {}
            # 第 2 批第 2 轮：自动切换 XML 协议（system prompt 含 XML_FALLBACK_INSTRUCTION），返回 <t id="1">...</t>
            if call_idx == 3:
                return '<t id="1">再见。</t>', {}
            return json.dumps([{"id": "1", "dst": "保底"}], ensure_ascii=False), {}

        with mock.patch.object(tr_mod, "call_llm_with_usage", side_effect=fake_llm_usage):
            items1 = [{"key": "1", "src": "Hello.", "_ctx": {"speaker": "a", "scene_id": "s1", "prev_src": "", "next_src": "Bye.", "scope": "dialogue"}}]
            tr._translate_items(items1, lambda ak, fb: {"lines": [{"id": "1", "src": "Hello."}]}, session_key=("s1", "translate"), batch_span=(0, 1))

            items2 = [{"key": "1", "src": "Bye.", "_ctx": {"speaker": "a", "scene_id": "s1", "prev_src": "Hello.", "next_src": "", "scope": "dialogue"}}]
            tr._translate_items(items2, lambda ak, fb: {"lines": [{"id": "1", "src": "Bye."}]}, session_key=("s1", "translate"), batch_span=(1, 2))
            tr.save()

        # 验证第 2 批首轮携带了第 1 批多轮历史（system + prev_user + prev_assistant + cur_user = 4）
        self.assertEqual(len(seen_prompts[0]), 2)
        self.assertEqual(len(seen_prompts[1]), 4)
        # 验证格式错误后第 3 次调用自动切换为 XML 兜底协议并成功恢复
        self.assertIn("XML", seen_prompts[2][0]["content"])
        self.assertEqual(tr.failure_stats.get("format_error"), 1)
        self.assertEqual(tr.get("Hello."), "你好。")
        self.assertEqual(tr.get("Bye."), "再见。")
        # 验证上下文缓存也已同步落盘
        self.assertGreaterEqual(len(proj.list_context_entries()), 2)
        # 验证失败后会话已被重置（坏输出不污染后续轮次）
        self.assertEqual(tr._get_session(("s1", "translate")).turns, 0)


    # ── 解耦架构契约测试（core.models / translation_protocol / runtime_translator / server.*） ──
    def test_decoupled_modules_and_models_contract(self):
        from core.models import ExtractedText, RuntimeTranslationJob
        from core.translation_protocol import build_system_prompt, parse_json_array, classify_translation_failure
        from core.runtime_translator import translate_runtime_texts as rt_direct
        from server.settings_store import mask_secret, public_settings
        from server.tasks import start_bg_task, TASKS
        from server.project_helpers import estimate_translation

        # 1) ExtractedText 序列化与反序列化
        et = ExtractedText(
            id="sc1:10", engine="renpy", text="Hello", file_path="game/script.rpy",
            scene_id="sc1", branch="if a", line=10, speaker="alice", text_type="dialogue",
            previous_text="Hi", next_text="Bye", tokens=["[mc]"], metadata={"raw": True},
        )
        et2 = ExtractedText.from_dict(et.to_dict())
        self.assertEqual(et2, et)

        # 2) RuntimeTranslationJob 状态机流转
        job = RuntimeTranslationJob(key="k1", text="Hello", project_id="p1", engine="tyrano")
        self.assertEqual(job.state, "pending")
        job.mark_inflight()
        self.assertEqual((job.state, job.attempts), ("inflight", 1))
        job.mark_failure("timeout", retryable=True, max_attempts=2)
        self.assertEqual(job.state, "retry_wait")
        job.mark_inflight()
        job.mark_failure("timeout", retryable=True, max_attempts=2)
        self.assertEqual(job.state, "failed")
        job.mark_success("你好")
        self.assertEqual((job.state, job.result), ("success", "你好"))

        # 3) 直接调用拆出的模块接口正常
        self.assertIn("简体中文", build_system_prompt({"model": "gpt-4o-mini"}, "en"))
        self.assertEqual(parse_json_array('<t id="1">测试</t>'), {"1": "测试"})
        self.assertEqual(classify_translation_failure(exc=ValueError("bad json")), "format_error")
        self.assertEqual(mask_secret("sk-1234567890abcd"), "sk-****abcd")
        self.assertIn("api_key", public_settings({"api_key": "sk-1234567890abcd"}))
        self.assertTrue(callable(rt_direct))
        self.assertTrue(callable(start_bg_task))
        # 4) 四引擎适配器能力声明与路由模块导入
        from adapters import BY_NAME
        from server.routes_runtime import handle_runtime_get, handle_runtime_post
        from server.routes_saves import handle_saves_get, handle_saves_post
        from server.routes_ocr import handle_ocr_post, handle_project_ocr_get, handle_project_ocr_post

        for eng_name in ("renpy", "rpgmaker", "tyrano", "unity"):
            caps = BY_NAME[eng_name].get_capabilities()
            self.assertTrue(caps["runtime_translate"])
            self.assertTrue(caps["standalone_patch"])
        self.assertTrue(BY_NAME["renpy"].get_capabilities()["tl_export"])
        self.assertFalse(BY_NAME["tyrano"].get_capabilities()["tl_export"])
        for fn in (handle_runtime_get, handle_runtime_post, handle_saves_get, handle_saves_post,
                   handle_ocr_post, handle_project_ocr_get, handle_project_ocr_post):
            self.assertTrue(callable(fn))
        self.assertIsInstance(TASKS, dict)
        self.assertTrue(callable(estimate_translation))

if __name__ == "__main__":
    unittest.main()
