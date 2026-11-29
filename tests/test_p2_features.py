"""P2（能力跃升）回归测试。"""
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from unittest import mock

import core.common as common_mod
import core.llm as llm_mod
import core.project as project_mod
import core.qa as qa_mod
import core.rules as rules_mod
import core.term_extractor as term_mod
import core.translator as translator_mod
import server.app as server_mod
from adapters.unity.adapter import UnityAdapter


class TestP2Features(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_p2_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp
        server_mod.SETTINGS_PATH = os.path.join(self._tmp, "_settings.json")

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_source_lang_detection_and_sakura_prompt(self):
        self.assertEqual(common_mod.detect_source_lang(["こんにちは、世界！今日はいい天気ですね。"]), "ja")
        self.assertEqual(common_mod.detect_source_lang(["안녕하세요 반갑습니다 오늘 날씨가 좋네요"]), "ko")
        self.assertEqual(common_mod.detect_source_lang(["Hello world, nice weather today."]), "en")

        # 日文原文未翻译必须被 validate 拦截
        ja_src = "おはようございます、先輩！"
        self.assertIsNotNone(common_mod.validate(ja_src, ja_src, source_lang="ja"))
        self.assertIsNone(common_mod.validate(ja_src, "早上好，前辈！", source_lang="ja"))

        # SakuraLLM 提示词切换
        p_sakura = translator_mod.build_system_prompt({"model": "sakura-14b-qwen2.5"}, source_lang="ja")
        self.assertIn("日本轻小说", p_sakura)
        p_ja = translator_mod.build_system_prompt({"model": "deepseek-chat"}, source_lang="ja")
        self.assertIn("把日文文本翻译成", p_ja)

    def test_three_layer_rules_and_fine_grained_qa(self):
        proj = project_mod.Project("rules_qa_proj")
        rules = rules_mod.save_rules(proj, {
            "pre_replace": [{"src": "OldName", "dst": "NewName", "regex": False}],
            "dnt": ["HP", "MP"],
            "post_replace": [{"src": "，。", "dst": "。", "regex": False}],
        })
        pre, saved = rules_mod.apply_pre_rules("OldName recovered 100 HP and 50 MP.", rules)
        self.assertIn("NewName", pre)
        self.assertNotIn("HP", pre)
        self.assertNotIn("MP", pre)
        post = rules_mod.apply_post_rules("新名字恢复了 100 __DNT0__ 和 50 __DNT1__，。", rules, saved)
        self.assertEqual(post, "新名字恢复了 100 HP 和 50 MP。")

        # 细粒度 QA：换行数不一致 + 模型退化重复 + 残留假名
        common_mod.save_json(proj.contexts_path, {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "Line A\nLine B"},
            {"id": "2", "text": "Normal English line here."},
            {"id": "3", "text": "こんにちは世界、元気ですか？"},
        ]}]})
        common_mod.save_json(proj.ui_path, {"items": []})
        proj.save_cache({
            "Line A\nLine B": "合并成一行没有换行",
            "Normal English line here.": "哈哈哈哈哈哈哈哈真的吗",
            "こんにちは世界、元気ですか？": "你好世界、げんきですか？",
        })
        rep = qa_mod.run_qa(proj)
        self.assertGreaterEqual(rep["counts"].get("newline_mismatch", 0), 1)
        self.assertGreaterEqual(rep["counts"].get("repetition_degeneration", 0), 1)
        self.assertGreaterEqual(rep["counts"].get("residual_kana", 0), 1)

    def test_multi_key_rotation_and_real_usage_tracking(self):
        raw_keys = "sk-key-1, sk-key-2\nsk-key-3"
        picked = [llm_mod.pick_api_key(raw_keys, pool_id="test_pool_p2") for _ in range(4)]
        self.assertEqual(picked, ["sk-key-1", "sk-key-2", "sk-key-3", "sk-key-1"])

        proj = project_mod.Project("usage_proj")
        common_mod.save_json(proj.contexts_path, {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "Hello brave hero!", "type": "dialogue"},
        ]}]})
        common_mod.save_json(proj.ui_path, {"items": []})

        def fake_call(_cfg, _msgs):
            return (
                json.dumps([{"id": "1", "dst": "你好，勇敢的英雄！"}], ensure_ascii=False),
                {"prompt_tokens": 120, "completion_tokens": 35, "cached_tokens": 80},
            )

        with mock.patch.object(translator_mod, "call_llm_with_usage", side_effect=fake_call):
            res = translator_mod.translate_project(proj, {"engine": "llm", "api_key": "sk-1", "workers": 1})

        self.assertEqual(res["translated"], 1)
        self.assertEqual(res["usage"], {"prompt_tokens": 120, "completion_tokens": 35, "cached_tokens": 80})

    def test_xunity_custom_translate_endpoint_and_ini_config(self):
        gdir = os.path.join(self._tmp, "unity_game")
        ini_dir = os.path.join(gdir, "BepInEx", "config")
        os.makedirs(ini_dir, exist_ok=True)
        ini_path = os.path.join(ini_dir, "AutoTranslatorConfig.ini")
        orig_ini = "[Service]\nEndpoint=GoogleTranslate\n"
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write(orig_ini)

        proj = project_mod.Project("unity_p2")
        proj.save_cache({
            "Start Game": "开始游戏",
            r'r:"^HP: (\d+)$"': "生命值：$1",
        })
        ad = UnityAdapter()
        res = ad.install_hook(proj, gdir)
        self.assertTrue(res["custom_endpoint_configured"])
        with open(res["out"], "r", encoding="utf-8") as f:
            txt = f.read()
        self.assertIn("Start Game=开始游戏", txt)
        self.assertIn(r'r:"^HP: (\d+)$"=生命值：$1', txt)
        with open(ini_path, "r", encoding="utf-8") as f:
            ini_after = f.read()
        self.assertIn("Endpoint=CustomTranslate", ini_after)
        self.assertIn(f"/api/xunity/translate?project_id={proj.id}", ini_after)

        # 验证 /api/xunity/translate 真实 HTTP 响应（无需 Token，返回 text/plain）
        server_mod._save_settings({"api_key": "sk-xunity", "engine": "llm"})
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_mod.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            q = urllib.parse.urlencode({"project_id": proj.id, "from": "ja", "to": "zh", "text": "Start Game"})
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/xunity/translate?{q}") as r:
                self.assertEqual(r.status, 200)
                self.assertTrue(r.headers.get("Content-Type", "").startswith("text/plain"))
                self.assertEqual(r.read().decode("utf-8"), "开始游戏")
        finally:
            srv.shutdown()
            srv.server_close()

        # 卸载应还原 AutoTranslatorConfig.ini
        ad.uninstall_hook(proj, gdir)
        with open(ini_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), orig_ini)

    def test_term_extractor_merges_without_duplicates(self):
        proj = project_mod.Project("term_proj")
        common_mod.save_json(proj.glossary_path, [{"var": "a", "name": "Alice", "zh": "爱丽丝"}])
        common_mod.save_json(proj.terms_path, {"Guild": "公会"})
        common_mod.save_json(proj.contexts_path, {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "Alice entered the Astral Spire with the Guild."},
        ]}]})
        common_mod.save_json(proj.ui_path, {"items": []})

        def fake_llm(_cfg, _msgs):
            return json.dumps({"Alice": "艾丽斯", "Guild": "协会", "Astral Spire": "星界尖塔"}, ensure_ascii=False)

        with mock.patch.object(term_mod, "call_llm", side_effect=fake_llm):
            res = term_mod.extract_terms(proj, {"api_key": "sk-test"})

        self.assertEqual(res["added"], 1)
        terms = common_mod.load_json(proj.terms_path)
        self.assertEqual(terms.get("Astral Spire"), "星界尖塔")
        self.assertEqual(terms.get("Guild"), "公会")
        self.assertNotIn("Alice", terms)


if __name__ == "__main__":
    unittest.main()
