"""NextTrans v1.0 Phase 1（三层游戏身份识别、批量扫盘、进程时长监控、统一任务中心）回归测试。"""
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from core.identity import (
    compute_hard_fingerprint,
    match_existing_project,
    scan_games_root,
)
from core.process_manager import GameProcessManager
import core.project as proj_mod
from core.project import Project, list_project_objects, open_or_create_project
import server.app as server_app
from server import tasks as tasks_mod


class TestV100Phase1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexttrans_v100_p1_")
        self._orig_projects_dir = proj_mod.PROJECTS_DIR
        proj_mod.PROJECTS_DIR = os.path.join(self.tmp, "projects")
        os.makedirs(proj_mod.PROJECTS_DIR, exist_ok=True)
        with tasks_mod.TASKS_LOCK:
            tasks_mod.TASKS.clear()

    def tearDown(self):
        proj_mod.PROJECTS_DIR = self._orig_projects_dir
        with tasks_mod.TASKS_LOCK:
            tasks_mod.TASKS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_renpy_game(self, folder_name, script_lines, options_text=""):
        gdir = os.path.join(self.tmp, "games_root", folder_name)
        os.makedirs(os.path.join(gdir, "game"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "renpy"), exist_ok=True)
        if options_text:
            with open(os.path.join(gdir, "game", "options.rpy"), "w", encoding="utf-8") as f:
                f.write(options_text)
        with open(os.path.join(gdir, "game", "script.rpy"), "w", encoding="utf-8") as f:
            f.write("\n".join(script_lines) + "\n")
        return gdir

    def _make_rpgmaker_game(self, folder_name, title="Hero Quest", game_id=42099):
        gdir = os.path.join(self.tmp, "games_root", folder_name)
        os.makedirs(os.path.join(gdir, "data"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "js"), exist_ok=True)
        with open(os.path.join(gdir, "data", "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": title, "advanced": {"gameId": game_id}}, f)
        with open(os.path.join(gdir, "data", "Actors.json"), "w", encoding="utf-8") as f:
            json.dump([None, {"id": 1, "name": "Arthur"}, {"id": 2, "name": "Elena"}], f)
        return gdir

    # ── 1) L1 四引擎硬指纹 ──
    def test_l1_hard_fingerprints_all_engines(self):
        rp_dir = self._make_renpy_game(
            "RandomFolder_v04",
            ['label start:', '    e "Hello world from chapter one!"'],
            options_text='define config.save_directory = "MyVisualNovel-1699999999"\n',
        )
        self.assertEqual(compute_hard_fingerprint(rp_dir, "renpy"), "renpy:save:myvisualnovel")

        rm_dir = self._make_rpgmaker_game("RM_Test", game_id=88776)
        self.assertEqual(compute_hard_fingerprint(rm_dir, "rpgmaker"), "rpgmaker:gid:88776")

        u_dir = os.path.join(self.tmp, "unity_g")
        os.makedirs(os.path.join(u_dir, "MyGame_Data"), exist_ok=True)
        with open(os.path.join(u_dir, "MyGame_Data", "app.info"), "w", encoding="utf-8") as f:
            f.write("CoolStudio\nStarlightVN\n")
        self.assertEqual(compute_hard_fingerprint(u_dir, "unity"), "unity:app:coolstudio_starlightvn")

        ty_dir = os.path.join(self.tmp, "tyrano_g")
        os.makedirs(os.path.join(ty_dir, "data", "system"), exist_ok=True)
        with open(os.path.join(ty_dir, "data", "system", "Config.tjs"), "w", encoding="utf-8") as f:
            f.write(';projectID = "sakura_story_01";\n')
        self.assertEqual(compute_hard_fingerprint(ty_dir, "tyrano"), "tyrano:pid:sakurastory01")

    # ── 2) L2 内容指纹：彻底改名 + 无硬指纹 + 换版本增章仍精准识别为同一游戏 ──
    def test_l2_content_similarity_survives_full_rename_and_version_bump(self):
        base_lines = [
            "label start:",
            '    alice "Welcome back to the seaside academy, captain."',
            '    bob "The morning bell is already ringing across the courtyard."',
            '    alice "Did you bring the silver pocket watch from yesterday?"',
            '    bob "Yes, I kept it safe inside my coat pocket all night."',
            '    alice "Then let us meet behind the old greenhouse after class."',
            '    bob "Sounds like a plan. Do not let the student council see us."',
        ]
        g_v1 = self._make_renpy_game("SeasideAcademy_v0.4_EN", base_lines)
        proj_v1 = open_or_create_project(g_v1, "renpy")
        self.assertTrue(len(proj_v1.meta.get("content_sig") or []) >= 5)

        # 新版本：文件夹彻底改名成中文搬运名 + 无 options.rpy + 新增 3 句新剧情
        v2_lines = base_lines + [
            '    alice "Wait, chapter five starts right here with a new mystery!"',
            '    bob "Look at the lighthouse signal blinking in the fog."',
            '    alice "Let us hurry before the tide rises."',
        ]
        g_v2 = self._make_renpy_game("【机翻】海滨学院最终版_v0.5", v2_lines)
        m = match_existing_project(g_v2, "renpy", list_project_objects())
        self.assertTrue(m["matched"])
        self.assertEqual(m["match_type"], "content_similarity")
        self.assertGreaterEqual(m["confidence"], 0.70)
        self.assertEqual(m["project"].id, proj_v1.id)

    # ── 3) 批量扫盘 + HTTP /api/projects/scan & /api/projects/identify ──
    def test_batch_scan_and_http_identify_api(self):
        lines = [
            "label start:",
            '    a "The autumn leaves fall silently over the shrine stairs."',
            '    b "Have you been waiting here since noon, Haruka?"',
            '    a "Only for ten minutes, do not worry about it."',
            '    b "Let us go buy some warm roasted sweet potatoes."',
        ]
        g_installed = self._make_renpy_game("ShrineStory_v1.0", lines)
        proj_existing = open_or_create_project(g_installed, "renpy")
        g_upgrade = self._make_renpy_game("【汉化】神社物语_v1.2_完整版", lines + ['    a "New epilogue scene added!"'])
        self._make_rpgmaker_game("BrandNewRPG_v1.0", title="Dungeon Echo", game_id=55661)

        root_dir = os.path.join(self.tmp, "games_root")
        found = scan_games_root(root_dir, list_project_objects(), max_depth=2)
        by_name = {x["name"]: x for x in found}
        self.assertEqual(len(found), 3)
        self.assertEqual(by_name["ShrineStory_v1.0"]["status"], "installed")
        self.assertEqual(by_name["【汉化】神社物语_v1.2_完整版"]["status"], "upgrade_candidate")
        self.assertEqual(by_name["【汉化】神社物语_v1.2_完整版"]["matched_project_id"], proj_existing.id)
        self.assertEqual(by_name["BrandNewRPG_v1.0"]["status"], "new")

        # HTTP API 端到端验证
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/projects/scan",
                body=json.dumps({"root_dir": root_dir}),
                headers={"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertEqual(data["count"], 3)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/projects/identify",
                body=json.dumps({"game_dir": g_upgrade}),
                headers={"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            id_res = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertTrue(id_res["matched"])
            self.assertEqual(id_res["matched_project"]["id"], proj_existing.id)
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()

    # ── 4) 进程管理器：运行状态监控、游玩时长累计与退出回调 ──
    def test_process_manager_tracks_running_playtime_and_exit_callback(self):
        proj = Project("proc_demo")
        proj.save_meta(name="ProcDemo", engine="renpy")
        fake_exe = os.path.join(self.tmp, "Game.exe")
        with open(fake_exe, "wb") as f:
            f.write(b"MZ")

        exit_flag = threading.Event()
        exited_info = {}

        class FakeProc:
            pid = 43210
            def poll(self):
                return 0 if exit_flag.is_set() else None

        pm = GameProcessManager(poll_interval=0.05)
        info = pm.launch(
            proj, fake_exe,
            popen_fn=lambda cmd, cwd=None: FakeProc(),
            on_exit=lambda p, sec: exited_info.update({"pid": p.id, "sec": sec}),
        )
        self.assertEqual(info["pid"], 43210)
        self.assertTrue(pm.is_running(proj.id))
        self.assertIn(proj.id, pm.list_running())

        # 模拟游玩 0.15s 后退出
        time.sleep(0.15)
        exit_flag.set()
        for _ in range(40):
            if not pm.is_running(proj.id) and exited_info:
                break
            time.sleep(0.05)

        self.assertFalse(pm.is_running(proj.id))
        self.assertEqual(exited_info.get("pid"), proj.id)
        self.assertEqual(proj.meta.get("launch_count"), 1)
        self.assertGreaterEqual(int(proj.meta.get("play_seconds") or 0), 0)

    # ── 5) 统一任务中心：列表、分类、取消 API ──
    def test_unified_task_center_list_and_cancel_api(self):
        gate = threading.Event()

        def long_task(cb, stop_ev):
            cb({"pct": 50})
            while not stop_ev.is_set():
                if gate.wait(timeout=0.05):
                    break
            return {"ok": True}

        tid = tasks_mod.start_bg_task(long_task, task_type="scan", project_id="p_demo", title="扫描目录")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # GET /api/tasks
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/tasks", headers={"X-NT-Token": server_app.API_TOKEN})
            r = conn.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertEqual(len(data["tasks"]), 1)
            self.assertEqual(data["tasks"][0]["id"], tid)
            self.assertEqual(data["tasks"][0]["type"], "scan")
            self.assertEqual(data["tasks"][0]["project_id"], "p_demo")
            conn.close()

            # POST /api/tasks/<tid>/cancel
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", f"/api/tasks/{tid}/cancel", body="{}", headers={"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN})
            r = conn.getresponse()
            res = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertTrue(res["ok"])
            conn.close()

            for _ in range(30):
                st = tasks_mod.get_task(tid)
                if st and st["status"] == "cancelled":
                    break
                time.sleep(0.05)
            self.assertEqual(tasks_mod.get_task(tid)["status"], "cancelled")
        finally:
            gate.set()
            srv.shutdown()
            srv.server_close()

    # ── 6) 全局热键解析 + 高阶设置持久化 + 本地模型探测 API ──
    def test_desktop_hotkey_parser_and_strategy_settings(self):
        from core.desktop_native import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, WinHotkeyManager, parse_hotkey
        from server.settings_store import load_settings, save_settings

        self.assertEqual(parse_hotkey("Alt+Q"), (MOD_ALT | MOD_NOREPEAT, ord("Q")))
        self.assertEqual(parse_hotkey("Ctrl+Shift+F9"), (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, 0x78))
        self.assertIsNone(parse_hotkey(""))
        self.assertIsNone(parse_hotkey("BadMod+Q"))
        self.assertIsNone(parse_hotkey("Alt+F99"))

        hk = WinHotkeyManager()
        self.assertIsNotNone(hk.register("Alt+Q", lambda: None))
        self.assertIsNone(hk.register("InvalidKey", lambda: None))

        sp = os.path.join(self.tmp, "_test_settings.json")
        saved = save_settings({"context_mode": "hybrid", "fallback_profile_id": "p2", "hotkey_ocr": "Ctrl+Alt+O"}, settings_path=sp)
        self.assertEqual(saved["context_mode"], "hybrid")
        self.assertEqual(saved["fallback_profile_id"], "p2")
        self.assertEqual(saved["hotkey_ocr"], "Ctrl+Alt+O")
        reloaded = load_settings(settings_path=sp)
        self.assertEqual(reloaded["context_mode"], "hybrid")

    # ── 7) 通用本地游戏自动入库 + 官中免翻模式 + 游玩状态切换 ──
    def test_generic_game_import_and_official_zh_play_status(self):
        pc_dir = os.path.join(self.tmp, "NormalPCGame")
        os.makedirs(pc_dir, exist_ok=True)
        pc_exe = os.path.join(pc_dir, "MyGame.exe")
        with open(pc_exe, "wb") as f:
            f.write(b"MZ")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1) 打开无中文实据的普通单机 .exe 自动归类为 generic + auto（有实据才标 official_zh）
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/projects/open",
                body=json.dumps({"path": pc_exe}),
                headers={"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            proj_info = data["project"]
            self.assertEqual(proj_info["engine"], "generic")
            self.assertEqual(proj_info["translation_mode"], "auto")
            self.assertEqual(proj_info["play_status"], "unplayed")
            conn.close()

            # 2) 更新游玩状态为 completed
            pid = proj_info["id"]
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                f"/api/projects/{pid}/update-meta",
                body=json.dumps({"play_status": "completed", "favorite": True}),
                headers={"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            upd = json.loads(r.read().decode("utf-8"))
            self.assertEqual(r.status, 200)
            self.assertEqual(upd["project"]["play_status"], "completed")
            self.assertTrue(upd["project"]["favorite"])
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
