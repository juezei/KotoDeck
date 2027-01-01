"""三大核心差异化体验回归测试：一键全自动汉化、新版本一键升级、局内边玩边改热修。"""
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

import core.common as common_mod
import core.pipeline as pipe_mod
import core.project as project_mod
import core.translator as translator_mod
import server.app as server_mod


class TestFlagshipFlows(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_flagship_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp
        server_mod.SETTINGS_PATH = os.path.join(self._tmp, "_settings.json")

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _make_renpy_game(self, name, extra_line="", save_content=b""):
        gdir = os.path.join(self._tmp, name)
        os.makedirs(os.path.join(gdir, "game", "saves"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "renpy"), exist_ok=True)
        with open(os.path.join(gdir, "game", "script.rpy"), "w", encoding="utf-8") as f:
            f.write('define a = Character("Alice")\nlabel start:\n    a "Welcome back, [mc]!"\n')
            if extra_line:
                f.write(f'    a "{extra_line}"\n')
        if save_content:
            with open(os.path.join(gdir, "game", "saves", "1-1-LT1.save"), "wb") as f:
                f.write(save_content)
        return gdir

    def test_auto_pipeline_end_to_end(self):
        gdir = self._make_renpy_game("rp_auto")
        proj = project_mod.open_or_create_project(gdir, "renpy")

        def fake_call(_cfg, _msgs):
            answers = {'Welcome back, [mc]!': '欢迎回来，[mc]！', 'Alice': '爱丽丝'}
            rows = json.loads(_msgs[-1]['content'])['lines']
            return (
                json.dumps([{"id": row['id'], "dst": answers[row['src']]}
                            for row in rows if 'id' in row], ensure_ascii=False),
                {"prompt_tokens": 50, "completion_tokens": 12, "cached_tokens": 0},
            )

        with mock.patch.object(translator_mod, "call_llm_with_usage", side_effect=fake_call):
            res = pipe_mod.run_auto_pipeline(
                proj,
                {"engine": "llm", "api_key": "sk-test", "workers": 1},
                auto_profiles=False,
                auto_terms=False,
                auto_mount=True,
            )

        self.assertEqual(res["stages"]["translate"]["translated"], 2)  # Dialogue plus static display name.
        self.assertEqual(proj.get_cached('Alice'), '爱丽丝')
        self.assertTrue(os.path.isfile(os.path.join(gdir, "game", "00_nexttrans_loader.rpy")))
        self.assertTrue(os.path.isfile(os.path.join(gdir, "game", "nexttrans_dict.zlib")))

    def test_upgrade_project_version_preserves_cache_and_migrates_saves(self):
        v1_dir = self._make_renpy_game("game_v1", save_content=b"SAVE_V1_DATA")
        v2_dir = self._make_renpy_game("game_v2", extra_line="A brand new chapter begins!")
        proj = project_mod.open_or_create_project(v1_dir, "renpy")
        proj.save_meta(save_dir=os.path.join(v1_dir, "game", "saves"))
        proj.update_cache({"Welcome back, [mc]!": "老版本人工精校译文，[mc]！", 'Alice': '爱丽丝'},
                          source="manual", status="locked")

        called_lines = []

        def fake_call(_cfg, msgs):
            called_lines.append(msgs[-1]["content"])
            return (
                json.dumps([{"id": "1", "dst": "全新的篇章开始了！"}], ensure_ascii=False),
                {"prompt_tokens": 40, "completion_tokens": 10, "cached_tokens": 0},
            )

        # 清除自定义 save_dir 以便迁移后指向 v2 的本地存档目录
        with mock.patch.object(translator_mod, "call_llm_with_usage", side_effect=fake_call):
            proj.save_meta(save_dir="")
            res = pipe_mod.upgrade_project_version(
                proj,
                v2_dir,
                {"engine": "llm", "api_key": "sk-test", "workers": 1},
                vault_dir=os.path.join(self._tmp, "vault"),
                migrate_saves=True,
                auto_translate=True,
                auto_mount=True,
            )

        self.assertEqual(res["new_game_dir"], os.path.abspath(v2_dir))
        cache = proj.load_cache()
        self.assertEqual(cache["Welcome back, [mc]!"], "老版本人工精校译文，[mc]！")
        self.assertEqual(cache["A brand new chapter begins!"], "全新的篇章开始了！")
        # 验证旧句没有被重复送给大模型
        self.assertEqual(len(called_lines), 1)
        self.assertTrue(os.path.isfile(os.path.join(v2_dir, "game", "saves", "1-1-LT1.save")))
        self.assertTrue(os.path.isfile(os.path.join(v2_dir, "game", "00_nexttrans_loader.rpy")))

    def test_live_edit_trace_override_and_retranslate(self):
        proj = project_mod.Project("live_proj")
        proj.save_meta(engine="renpy", name="LiveGame")
        proj.update_cache({"Good morning!": "早安！"}, source="llm")
        server_mod._save_settings({"api_key": "sk-live", "engine": "llm"})

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_mod.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{port}"
            auth = {"Content-Type": "application/json", "X-NT-Token": server_mod.API_TOKEN}

            # 1. 游戏端上报 trace（免 Token）
            req_t = urllib.request.Request(
                f"{base}/api/runtime/trace",
                data=json.dumps({"project_id": proj.id, "items": [{"src": "Good morning!", "dst": "早安！"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_t) as r:
                self.assertEqual(r.status, 200)

            # 2. Web UI 拉取最近对白流
            req_r = urllib.request.Request(f"{base}/api/projects/{proj.id}/live-recent", headers={"X-NT-Token": server_mod.API_TOKEN})
            with urllib.request.urlopen(req_r) as r:
                items = json.loads(r.read().decode("utf-8"))["items"]
                self.assertEqual(items[0]["src"], "Good morning!")

            # 3. Web UI 热修并锁定
            req_o = urllib.request.Request(
                f"{base}/api/projects/{proj.id}/live-override",
                data=json.dumps({"src": "Good morning!", "dst": "早上好呀！"}).encode("utf-8"),
                headers=auth,
                method="POST",
            )
            with urllib.request.urlopen(req_o) as r:
                self.assertEqual(r.status, 200)
            self.assertIn("Good morning!", proj.get_locked_keys())

            # 4. 游戏端拉取热修更新（免 Token）
            with urllib.request.urlopen(f"{base}/api/runtime/updates?project_id={proj.id}&since=0") as r:
                ups = json.loads(r.read().decode("utf-8"))["updates"]
                self.assertTrue(any(u["src"] == "Good morning!" and u["dst"] == "早上好呀！" for u in ups))

            # 5. Web UI 带修改意见单句 AI 重翻
            with mock.patch.object(translator_mod, "call_llm", return_value='[{"id":"0","dst":"早呀，睡得好吗？"}]'):
                req_rt = urllib.request.Request(
                    f"{base}/api/projects/{proj.id}/live-retranslate",
                    data=json.dumps({"src": "Good morning!", "old_dst": "早上好呀！", "note": "语气更亲切"}).encode("utf-8"),
                    headers=auth,
                    method="POST",
                )
                with urllib.request.urlopen(req_rt) as r:
                    got = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(got["dst"], "早呀，睡得好吗？")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
