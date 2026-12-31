"""A4 游戏更新与继承验收测试：五类差异预览、旧版本可启动、按需仅补译新增与无 Key 升级。"""
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from adapters import get_adapter
from core import project, translator
from core.common import iter_source_texts, load_json, save_json
from core.library.upgrade_diff import preview_upgrade_diff
from core.translation import pipeline
from server import app as server_app


def _make_renpy_game(root: Path, lines: list[str], exe_name: str = "Game.exe") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / exe_name).write_bytes(b"MZ_FAKE_EXE")
    game_dir = root / "game"
    game_dir.mkdir(parents=True, exist_ok=True)
    body = ["label start:"] + [f'    "{t}"' for t in lines] + [""]
    (game_dir / "script.rpy").write_text("\n".join(body), encoding="utf-8")
    return root


class A4UpgradeDiffAndInheritanceTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.enterContext(patch.object(server_app, "SETTINGS_PATH", str(self.tmp / "projects" / "_settings.json")))

        # 构造 v1 与 v2 两版 Ren'Py 游戏目录
        self.v1_dir = _make_renpy_game(
            self.tmp / "DemoGame_v1.0",
            [
                "おはよう、今日もいい天気だね。",
                "放課後に屋上で待ってるよ。",
                "旧バージョンだけのセリフです。",
            ],
            exe_name="DemoV1.exe",
        )
        self.v2_dir = _make_renpy_game(
            self.tmp / "DemoGame_v2.0",
            [
                "おはよう、今日もいい天気だね。",          # 可复用
                "放課後に屋上でずっと待ってるよ。",        # 变更（与人工锁定旧句高相似）
                "新章で追加された完全な新規テキストです。",  # 新增
            ],
            exe_name="DemoV2.exe",
        )

        self.proj = project.open_or_create_project(str(self.v1_dir), "renpy", exe_path=str(self.v1_dir / "DemoV1.exe"))
        get_adapter("renpy").extract(self.proj, str(self.v1_dir))
        self.proj.update_cache({"おはよう、今日もいい天気だね。": "早上好，今天天气真不错。"}, source="llm", status="auto")
        self.proj.update_cache({"放課後に屋上で待ってるよ。": "放学后在天台等你哦。"}, source="manual", status="locked")
        self.proj.update_cache({"旧バージョンだけのセリフです。": "仅旧版台词。"}, source="llm", status="auto")

    def test_preview_upgrade_diff_classifies_five_categories_and_is_readonly(self):
        """只读预览正确归类可复用、新增、变更、失效与冲突，且不修改原项目。"""
        before_dir = self.proj.meta["game_dir"]
        before_inst_cnt = len(self.proj.get_installations())

        prev = preview_upgrade_diff(self.proj, str(self.v2_dir))
        c = prev["counts"]
        self.assertEqual(c["reusable"], 1)
        self.assertEqual(c["added"], 1)
        self.assertEqual(c["changed"], 1)
        self.assertEqual(c["obsolete"], 1)
        self.assertEqual(c["conflicts"], 1)
        self.assertEqual(prev["samples"]["conflicts"][0]["kind"], "locked_changed")
        self.assertTrue(prev["old_version_preserved"])

        # 只读校验：原项目目录与安装列表未发生变更
        self.assertEqual(self.proj.meta["game_dir"], before_dir)
        self.assertEqual(len(self.proj.get_installations()), before_inst_cnt)

    def test_upgrade_preserves_old_version_and_translates_only_new_content(self):
        """升级后保留旧版本在 installations 中，且仅补译新增内容、不重翻已复用句。"""
        cfg = {"engine": "llm", "workers": 1, "rounds": 1, "google_fallback": False}
        with patch.object(translator, "call_llm_with_usage") as mock_llm:
            mock_llm.return_value = (
                json.dumps([{"id": "1", "dst": "新章节追加的全新文本。"}], ensure_ascii=False),
                {},
            )
            res = pipeline.upgrade_project_version(
                self.proj,
                str(self.v2_dir),
                cfg,
                vault_dir=str(self.tmp / "vault"),
                migrate_saves=False,
                auto_translate=True,
                auto_mount=True,
                translate_only_added=True,
            )

        self.assertFalse(res["partial_failure"])
        self.assertTrue(res["old_installation_id"])
        self.assertTrue(res["new_installation_id"])
        self.assertNotEqual(res["old_installation_id"], res["new_installation_id"])
        self.assertEqual(res["upgrade_diff"]["counts"]["reusable"], 1)
        self.assertEqual(res["upgrade_diff"]["counts"]["added"], 1)

        # 模型仅被请求翻译了纯新增句，未重翻已复用句
        sent_payload = json.loads(mock_llm.call_args.args[1][-1]["content"])
        sent_srcs = [x["src"] for x in sent_payload["lines"] if "id" in x]
        self.assertEqual(sent_srcs, ["新章で追加された完全な新規テキストです。"])
        self.assertEqual(self.proj.get_cached("新章で追加された完全な新規テキストです。"), "新章节追加的全新文本。")
        # 旧句仍保留在词库中，供旧版本继续使用
        self.assertEqual(self.proj.get_cached("旧バージョンだけのセリフです。"), "仅旧版台词。")

        # installations 同时保留旧版与新版
        insts = self.proj.get_installations()
        self.assertEqual(len(insts), 2)
        dirs = {Path(x["game_dir"]).resolve() for x in insts}
        self.assertIn(self.v1_dir.resolve(), dirs)
        self.assertIn(self.v2_dir.resolve(), dirs)

    def test_upgrade_only_sends_snapshot_added_rows(self):
        original = "The market opens at dawn."
        rewritten = "A dragon guards the sleeping princess."
        added = "Please select your difficulty."
        for name, extract_old, add_row, expected in (
            ("with-added", True, True, [added]),
            ("changed-only", True, False, []),
            ("first-extraction", False, False, [rewritten]),
        ):
            with self.subTest(name=name):
                old, new = (self.tmp / name / version for version in ("v1", "v2"))
                old_table = {"prologue": [original]}
                new_table = {"prologue": [rewritten]}
                if add_row:
                    new_table["difficultySelect"] = [added]
                for game, table in ((old, old_table), (new, new_table)):
                    (game / "www" / "js").mkdir(parents=True)
                    data = game / "www" / "data"
                    save_json(data / "System.json", {})
                    save_json(data / "english.json", table)
                proj = project.Project(name)
                proj.add_or_update_installation(str(old), engine="rpgmaker")
                if extract_old:
                    get_adapter("rpgmaker").extract(proj, str(old))

                sent = []

                def reply(_cfg, messages, sent=sent):
                    lines = json.loads(messages[-1]["content"])["lines"]
                    targets = [row for row in lines if "id" in row]
                    sent.extend(row["src"] for row in targets)
                    return json.dumps([{"id": row["id"], "dst": "测试译文。"} for row in targets]), {}

                cfg = {"engine": "llm", "workers": 1, "rounds": 1, "google_fallback": False}
                with patch.object(translator, "call_llm_with_usage", side_effect=reply):
                    pipeline.upgrade_project_version(
                        proj, str(new), cfg, vault_dir=str(self.tmp / "vault"),
                        migrate_saves=False, auto_translate=True, auto_mount=False, translate_only_added=True,
                    )

                rows = dict(iter_source_texts(load_json(proj.contexts_path), load_json(proj.ui_path)))
                self.assertEqual(rows[rewritten]["table_key"], "prologue/0")
                self.assertEqual(rows[rewritten].get("update_status"), "changed" if extract_old else None)
                if extract_old:
                    self.assertEqual(rows[rewritten]["previous_src"], original)
                if add_row:
                    self.assertEqual(rows[added]["update_status"], "added")
                self.assertCountEqual(sent, expected)

    def test_http_upgrade_preview_offline_upgrade_and_launch_old_version(self):
        """HTTP 端到端：预览差异、无 API Key 跳过补译升级、并通过 install_id 直接启动旧版本。"""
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

        pid = self.proj.id
        st, pdata = req("POST", f"/api/projects/{pid}/upgrade-preview", {"new_game_dir": str(self.v2_dir)})
        self.assertEqual(st, 200)
        self.assertEqual(pdata["preview"]["counts"]["reusable"], 1)
        self.assertEqual(pdata["preview"]["counts"]["added"], 1)

        # 无 API Key 但 auto_translate=False 应允许升级
        old_inst_id = self.proj.get_installations()[0]["id"]
        with patch.object(server_app, "_load_settings", return_value={
            "engine": "llm", "protocol": "openai", "api_base": "", "api_key": "", "model": "",
            "save_backup_dir": str(self.tmp / "vault"),
        }):
            st_up, up_data = req("POST", f"/api/projects/{pid}/upgrade-version", {
                "new_game_dir": str(self.v2_dir),
                "migrate_saves": False,
                "auto_translate": False,
                "auto_mount": False,
            })
            self.assertEqual(st_up, 200)
            self.assertTrue(up_data["task_id"])

            # 等待后台升级任务进入终态，避免与后续 /launch 并发读写 meta.json
            task_id = up_data["task_id"]
            deadline = time.monotonic() + 10.0
            task_view = {}
            while time.monotonic() < deadline:
                st_t, task_view = req("GET", f"/api/tasks/{task_id}")
                self.assertEqual(st_t, 200)
                if task_view.get("status") in ("done", "error", "cancelled"):
                    break
                time.sleep(0.05)
            self.assertEqual(task_view.get("status"), "done", task_view)

        # 直接按 old_inst_id 启动旧版本（验证传给 GAME_PROCESSES.launch 的是 DemoV1.exe）
        self.proj.add_or_update_installation(str(self.v2_dir), engine="renpy", activate=True)
        launched_exes = []
        with patch("server.routes_projects.GAME_PROCESSES.launch", side_effect=lambda _p, exe, on_exit=None: (launched_exes.append(exe), {"pid": 4321})[1]):
            st_l, ldata = req("POST", f"/api/projects/{pid}/launch", {"install_id": old_inst_id})
        self.assertEqual(st_l, 200)
        self.assertTrue(launched_exes[0].endswith("DemoV1.exe"))
        self.assertEqual(ldata["result"]["pid"], 4321)
