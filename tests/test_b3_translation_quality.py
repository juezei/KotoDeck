"""B3 翻译质量验收测试：角色语气、章节摘要、风格预设、多模型分工、独立校对与固定样本对比评估。"""
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import project, translator
from core.common import save_json
from core.translation.name_locks import confirm_name_locks
from core.translation.proofreader import proofread_project
from core.translation.quality_eval import compare_quality_runs
from core.translation.quality_presets import list_style_presets, resolve_role_cfg
from core.translation.scene_summary import generate_scene_summaries, load_scene_summaries, save_scene_summaries
from core.translation.translation_protocol import Hints, build_system_prompt
from server import app as server_app


class B3TranslationQualityTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project.Project("b3_sample")
        self.proj.save_meta(name="QualityVN", engine="renpy", source_lang="ja", game_dir=str(self.tmp))

    def _seed(self):
        save_json(self.proj.glossary_path, [
            {
                "name": "美咲",
                "zh": "美崎",
                "tone": "傲娇毒舌但内心温柔",
                "pronoun": "人家",
                "catchphrase": "才不是呢",
                "style": "句尾略带逞强",
            }
        ])
        save_json(self.proj.terms_path, {"星辰学園": "星辰学院", "美咲": "美崎"})
        save_json(self.proj.contexts_path, {
            "scenes": [
                {
                    "scene_id": "ch1_rooftop",
                    "entries": [
                        {"id": "1", "speaker": "美咲", "text": "べ、別に[mc]のために待ってたわけじゃないんだから！"},
                        {"id": "2", "speaker": "蒼太", "text": "星辰学園の屋上は風が強いな。"},
                    ],
                }
            ]
        })
        save_json(self.proj.ui_path, {
            "items": [{"id": "u1", "file": "gui.rpy", "type": "ui", "text": "セーブ"}]
        })

    def test_character_tone_chapter_summary_style_preset_and_multi_model_division(self):
        """验证角色语气、章节摘要、风格预设与多模型分工（scene 用主模型，UI 用低价快模型）。"""
        self._seed()
        # 1) 风格预设注入系统提示词
        self.assertGreaterEqual(len(list_style_presets()), 5)
        sp = build_system_prompt({"style_preset": "galgame_daily"}, source_lang="ja")
        self.assertIn("日常恋爱 / Galgame", sp)

        # 2) 角色语气/自称/口癖注入 Hints
        hints = Hints(
            [{"name": "美咲", "zh": "美崎", "tone": "傲娇", "pronoun": "人家", "catchphrase": "才不是呢"}],
            {},
        )
        chars, _ = hints.build([{"speaker": "美咲", "text": "おはよう"}])
        self.assertIn("语气:傲娇", chars[0])
        self.assertIn("自称:人家", chars[0])
        self.assertIn("口癖:才不是呢", chars[0])

        # 3) 多模型分工：summary 模型生成章节摘要 -> 主模型翻剧情 -> UI 快模型翻界面
        st = {
            "llm_profiles": [
                {"id": "p_main", "model": "deepseek-chat", "api_key": "k1", "protocol": "openai", "api_base": "http://x"},
                {"id": "p_fast", "model": "gemini-2.0-flash", "api_key": "k2", "protocol": "openai", "api_base": "http://x"},
                {"id": "p_sum", "model": "gpt-4o-mini", "api_key": "k3", "protocol": "openai", "api_base": "http://x"},
                {"id": "p_pr", "model": "claude-3-5-sonnet", "api_key": "k4", "protocol": "openai", "api_base": "http://x"},
            ],
            "role_profile_ids": {"ui": "p_fast", "summary": "p_sum", "proofread": "p_pr"},
        }
        sum_cfg = resolve_role_cfg({"engine": "llm", "model": "deepseek-chat"}, st, "summary")
        self.assertEqual(sum_cfg["model"], "gpt-4o-mini")

        with patch("core.translation.scene_summary.call_llm_with_usage") as mock_sum:
            mock_sum.return_value = (
                json.dumps({"summary": "放学后在星辰学院天台，美崎嘴硬等待主角到来。"}, ensure_ascii=False),
                {"prompt_tokens": 500, "completion_tokens": 60},
            )
            sres = generate_scene_summaries(self.proj, sum_cfg)
        self.assertEqual(sres["generated"], 1)
        self.assertIn("星辰学院天台", load_scene_summaries(self.proj)["ch1_rooftop"]["summary"])

        seen_calls = []

        def fake_translate(cfg, msgs):
            seen_calls.append((cfg.get("model"), msgs[0]["content"], json.loads(msgs[-1]["content"])))
            payload = json.loads(msgs[-1]["content"])
            out = []
            for row in payload["lines"]:
                if "id" not in row:
                    continue
                if "セーブ" in row["src"]:
                    out.append({"id": row["id"], "dst": "保存"})
                elif "[mc]" in row["src"]:
                    out.append({"id": row["id"], "dst": "才、才不是专门为了[mc]才等的呢！"})
                else:
                    out.append({"id": row["id"], "dst": "星辰学院的天台风真大啊。"})
            return json.dumps(out, ensure_ascii=False), {"prompt_tokens": 300, "completion_tokens": 100}

        with patch.object(translator, "call_llm_with_usage", side_effect=fake_translate):
            cfg = {
                "engine": "llm",
                "model": "deepseek-chat",
                "style_preset": "galgame_daily",
                "role_cfgs": {"ui": resolve_role_cfg({"engine": "llm"}, st, "ui")},
                "workers": 1,
                "rounds": 1,
                "google_fallback": False,
            }
            tres = translator.translate_project(self.proj, cfg)

        self.assertEqual(tres["translated"], 3)
        models_used = {m for m, _, _ in seen_calls}
        self.assertEqual(models_used, {"deepseek-chat", "gemini-2.0-flash"})
        scene_call = next(c for c in seen_calls if c[0] == "deepseek-chat")
        self.assertIn("日常恋爱 / Galgame", scene_call[1])
        self.assertIn("星辰学院天台", scene_call[2]["chapter_summary"])
        self.assertTrue(any("语气:傲娇毒舌但内心温柔" in x for x in scene_call[2]["characters"]))

    def test_independent_proofreader_preserves_locks_tokens_and_locked_names(self):
        """独立校对使用校对模型审校初翻：保留人工锁定、校验控制符与锁名并记录实际费用。"""
        self._seed()
        save_scene_summaries(self.proj, {"ch1_rooftop": "天台重逢，氛围轻松。"})
        confirm_name_locks(self.proj, [{"src": "美咲", "dst": "美崎", "kind": "full_name", "character": "美咲"}])
        self.proj.update_cache(
            {
                "べ、別に[mc]のために待ってたわけじゃないんだから！": "不、不是为了[mc]而等待的！",
                "星辰学園の屋上は風が強いな。": "玩家人工精校好的句子。",
            },
            source="llm",
            status="auto",
        )
        # 将第 2 句锁定为人工精校
        self.proj.update_cache(
            {"星辰学園の屋上は風が強いな。": "玩家人工精校好的句子。"},
            source="manual",
            status="locked",
        )

        with patch("core.translation.proofreader.call_llm_with_usage") as mock_pr:
            mock_pr.return_value = (
                json.dumps([{"id": "1", "dst": "才、才不是专门为了[mc]才等你的呢！"}], ensure_ascii=False),
                {"prompt_tokens": 1000, "completion_tokens": 200},
            )
            res = proofread_project(
                self.proj,
                {"engine": "llm", "model": "claude-3-5-sonnet", "style_preset": "galgame_daily"},
                respect_locked=True,
            )

        self.assertEqual(res["checked"], 1)
        self.assertEqual(res["revised"], 1)
        self.assertEqual(res["skipped_locked"], 1)
        self.assertEqual(res["failed"], 0)
        self.assertGreater(res["actual_cost_cny"], 0)
        self.assertEqual(
            self.proj.get_cached("べ、別に[mc]のために待ってたわけじゃないんだから！"),
            "才、才不是专门为了[mc]才等你的呢！",
        )
        # 人工锁定句未被发送也未被覆盖
        self.assertEqual(self.proj.get_cached("星辰学園の屋上は風が強いな。"), "玩家人工精校好的句子。")
        sent = json.loads(mock_pr.call_args.args[1][-1]["content"])
        self.assertEqual(sent["chapter_summary"], "天台重逢，氛围轻松。")
        self.assertEqual(len(sent["lines"]), 1)

    def test_fixed_sample_comparative_evaluation_metrics(self):
        """固定样本对比评估：比较术语一致性、控制符错误、人工返工率与费用，且不污染原词库。"""
        self._seed()
        self.proj.update_cache({"セーブ": "原词库保存"}, source="manual", status="locked")
        s1 = "べ、別に[mc]のために待ってたわけじゃないんだから！"
        s2 = "星辰学園の屋上は風が強いな。"
        reviewed = {
            s1: "才、才不是专门为了[mc]才等你的呢！",
            s2: "星辰学院的天台风真大啊。",
            "セーブ": "保存",
        }
        baseline_run = {
            "label": "baseline",
            "cache": {
                s1: "不是为了你而等待的！",          # 缺 [mc] 控制符
                s2: "星辰学园的屋顶风好大。",         # 术语不一致（星辰学园 vs 星辰学院）
                "セーブ": "存档",
            },
            "usage": {"prompt_tokens": 10_000, "completion_tokens": 5_000},
            "cfg": {"engine": "llm", "model": "deepseek-chat"},
        }
        enhanced_run = {
            "label": "b3_enhanced",
            "cache": {
                s1: "才、才不是专门为了[mc]才等你的呢！",
                s2: "星辰学院的天台风真大啊。",
                "セーブ": "保存",
            },
            "usage": {"prompt_tokens": 15_000, "completion_tokens": 6_000},
            "cfg": {"engine": "llm", "model": "deepseek-chat"},
        }

        report = compare_quality_runs(self.proj, [baseline_run, enhanced_run], reviewed_cache=reviewed)
        self.assertEqual(report["best_label"], "b3_enhanced")
        r_base, r_enh = report["runs"]
        self.assertGreater(r_base["token_errors"], 0)
        self.assertGreater(r_base["term_issues"], 0)
        self.assertEqual(r_enh["token_errors"], 0)
        self.assertEqual(r_enh["term_issues"], 0)
        self.assertEqual(r_enh["human_rework_rate_pct"], 0.0)
        self.assertLess(report["deltas"]["b3_enhanced"]["human_rework_rate_delta"], 0)
        # 验证原项目词库与锁定完好还原
        self.assertEqual(self.proj.get_cached("セーブ"), "原词库保存")
        self.assertIn("セーブ", self.proj.get_locked_keys())

    def test_http_quality_endpoints(self):
        """验证 HTTP 路由：/api/llm/style-presets 与 /api/projects/{id}/scene-summaries。"""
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

        st, pdata = req("GET", "/api/llm/style-presets")
        self.assertEqual(st, 200)
        self.assertTrue(any(p["id"] == "galgame_daily" for p in pdata["presets"]))

        st, ssave = req("POST", f"/api/projects/{self.proj.id}/scene-summaries", {
            "action": "save",
            "summaries": {"ch1": "第一章开场简介"},
        })
        self.assertEqual(st, 200)
        self.assertEqual(ssave["count"], 1)

        st, sget = req("GET", f"/api/projects/{self.proj.id}/scene-summaries")
        self.assertEqual(st, 200)
        self.assertEqual(sget["summaries"]["ch1"]["summary"], "第一章开场简介")
