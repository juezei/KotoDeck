"""C3 游戏库与启动验收测试：智能集合、批量整理、目录迁移、每游戏启动参数、原版启动、退出备份与存档时间线。"""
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
from core.library.collections import (
    batch_organize_projects,
    build_save_timeline,
    delete_custom_collection,
    list_smart_collections,
    migrate_project_directory,
    save_custom_collection,
)
import core.library.project as project_mod
from core.library.saves import create_backup, list_backups
from core.runtime.launch_service import launch_game_project, parse_launch_args
from core.runtime.process_manager import GameProcessManager
from server import app as server_app


class _FakeProc:
    def __init__(self, pid=9001):
        self.pid = pid
        self._done = threading.Event()

    def poll(self):
        return 0 if self._done.is_set() else None

    def finish(self):
        self._done.set()


class C3LibraryAndLaunchTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))

        self.game1_dir = self.tmp / "GameOne"
        (self.game1_dir / "game").mkdir(parents=True)
        (self.game1_dir / "GameOne.exe").write_bytes(b"MZ")
        (self.game1_dir / "game" / "script.rpy").write_text('label start:\n    "Hello"\n', encoding="utf-8")

        self.game2_dir = self.tmp / "GameTwo"
        self.game2_dir.mkdir(parents=True)
        (self.game2_dir / "GameTwo.exe").write_bytes(b"MZ")

        self.p1 = project_mod.open_or_create_project(str(self.game1_dir), "renpy", exe_path=str(self.game1_dir / "GameOne.exe"))
        self.p1.save_meta(favorite=True, tags=["纯爱", "校园"], play_status="playing", last_launched_at=int(time.time()))
        self.p2 = project_mod.open_or_create_project(str(self.game2_dir), "unity", exe_path=str(self.game2_dir / "GameTwo.exe"))
        self.p2.save_meta(favorite=False, tags=["悬疑"], play_status="unplayed")

    def test_game_launch_breaks_away_from_sidecar_job(self):
        with (
            patch.dict("os.environ", {"KOTODECK_SIDECAR_JOB": "1"}),
            patch("sys.platform", "win32"),
            patch("subprocess.CREATE_BREAKAWAY_FROM_JOB", 0x01000000, create=True),
            patch("subprocess.Popen", return_value=_FakeProc()) as popen,
            patch("core.runtime.process_manager.get_logs_dir", return_value=self.root),
            patch("threading.Thread"),
        ):
            GameProcessManager().launch(self.p1, self.p1.meta["exe_path"], startup_probe_sec=0)
            self.assertEqual(popen.call_args.kwargs["creationflags"], 0x01000000)
            self.assertNotIn("KOTODECK_SIDECAR_JOB", popen.call_args.kwargs["env"])

    def test_smart_collections_and_batch_organize(self):
        """内置与自定义智能集合动态命中，批量整理可增删标签、设收藏与游玩状态。"""
        cols = list_smart_collections([self.p1.stats(), self.p2.stats()])
        by_id = {c["id"]: c for c in cols}
        self.assertEqual(by_id["builtin:all"]["count"], 2)
        self.assertEqual(by_id["builtin:favorite"]["project_ids"], [self.p1.id])
        self.assertEqual(by_id["builtin:playing"]["project_ids"], [self.p1.id])

        custom = save_custom_collection("校园纯爱", {"favorite": True, "tags": ["校园"]})
        cols2 = list_smart_collections([self.p1.stats(), self.p2.stats()])
        hit_custom = next(c for c in cols2 if c["id"] == custom["id"])
        self.assertEqual(hit_custom["project_ids"], [self.p1.id])

        # 批量整理 p2 加入「校园」标签并设为收藏 -> 自动命中自定义集合
        org = batch_organize_projects(
            {self.p1.id: self.p1, self.p2.id: self.p2},
            [self.p2.id],
            add_tags=["校园"],
            remove_tags=["悬疑"],
            favorite=True,
            play_status="playing",
        )
        self.assertEqual(org["updated"], 1)
        self.assertEqual(self.p2.meta["tags"], ["校园"])
        self.assertTrue(self.p2.meta["favorite"])

        cols3 = list_smart_collections([self.p1.stats(), self.p2.stats()])
        hit_custom3 = next(c for c in cols3 if c["id"] == custom["id"])
        self.assertEqual(set(hit_custom3["project_ids"]), {self.p1.id, self.p2.id})

        delete_custom_collection(custom["id"])
        self.assertFalse(any(c["id"] == custom["id"] for c in list_smart_collections([self.p1.stats()])))

    def test_directory_migration_move_and_relocate(self):
        """目录迁移：物理移动 move 迁移文件并同步 game_dir/exe_path；relocate 仅重绑路径。"""
        moved_target = self.tmp / "MovedGames" / "GameTwo"
        res_move = migrate_project_directory(self.p2, str(moved_target), mode="move")
        self.assertTrue(res_move["ok"])
        self.assertFalse(self.game2_dir.exists())
        self.assertTrue((moved_target / "GameTwo.exe").is_file())
        self.assertEqual(Path(self.p2.meta["game_dir"]).resolve(), moved_target.resolve())
        self.assertEqual(Path(self.p2.meta["exe_path"]).resolve(), (moved_target / "GameTwo.exe").resolve())

        # relocate 模式重绑到另一个已存在目录
        reloc_dir = self.tmp / "RelocatedTwo"
        reloc_dir.mkdir()
        (reloc_dir / "GameTwo.exe").write_bytes(b"MZ")
        res_rel = migrate_project_directory(self.p2, str(reloc_dir), mode="relocate")
        self.assertEqual(Path(res_rel["new_dir"]).resolve(), reloc_dir.resolve())
        self.assertEqual(Path(self.p2.meta["game_dir"]).resolve(), reloc_dir.resolve())

    def test_launch_args_vanilla_temp_unmount_and_exit_backup_timeline(self):
        """验证每游戏启动参数、原版启动临时卸载并在退出后恢复挂载、退出自动备份及存档时间线。"""
        self.assertEqual(parse_launch_args('--windowed -lang "ja JP"'), ["--windowed", "-lang", "ja JP"])

        # 准备存档目录、词库并挂载 Ren'Py 补丁
        save_dir = self.tmp / "game1_saves"
        save_dir.mkdir()
        (save_dir / "slot1.save").write_bytes(b"SAVE_DATA_V1")
        vault = str(self.tmp / "vault")

        self.p1.update_cache({"Hello": "你好"}, source="manual", status="locked")
        get_adapter("renpy").install_hook(self.p1, str(self.game1_dir))
        self.assertTrue(self.p1.meta["hook_installed"])

        self.p1.save_meta(
            save_dir=str(save_dir),
            launch_args='--windowed -title "My VN"',
            backup_on_exit=True,
        )

        # 创建一条手动基线快照，便于后续对比时间线增量
        create_backup(self.p1, vault, save_dir=str(save_dir), note="手动基线")
        (save_dir / "slot2.save").write_bytes(b"SAVE_DATA_V2_EXTRA_BYTES")

        pm = GameProcessManager(poll_interval=0.05)
        spawned_cmds = []
        fake_proc = _FakeProc(pid=5566)

        def fake_popen(cmd, cwd=None):
            spawned_cmds.append(cmd)
            return fake_proc

        # 原版启动：启动前应临时卸载挂载，传递每游戏 launch_args
        res = launch_game_project(
            self.p1,
            settings={"save_backup_dir": vault, "auto_backup_on_launch": False},
            body={"vanilla": True},
            process_manager=pm,
            popen_fn=fake_popen,
            min_exit_backup_sec=0,
        )
        self.assertTrue(res["vanilla"])
        self.assertTrue(res["temporarily_unmounted"])
        self.assertEqual(res["args"], ["--windowed", "-title", "My VN"])
        self.assertEqual(spawned_cmds[0][1:], ["--windowed", "-title", "My VN"])
        self.assertFalse(self.p1.meta["hook_installed"])

        # 模拟游戏退出 -> 自动恢复挂载 + 触发退出后自动备份
        fake_proc.finish()
        for _ in range(40):
            if not pm.is_running(self.p1.id) and len(list_backups(vault, project_id=self.p1.id)) >= 2:
                break
            time.sleep(0.05)

        self.assertTrue(self.p1.meta["hook_installed"])
        snaps = list_backups(vault, project_id=self.p1.id)
        self.assertEqual(len(snaps), 2)

        # 验证存档时间线按日期分组、标注 auto_exit 与正向大小差
        tl = build_save_timeline(vault, project_id=self.p1.id)
        self.assertEqual(tl["total"], 2)
        self.assertGreaterEqual(len(tl["groups"]), 1)
        items = [it for g in tl["groups"] for it in g["items"]]
        self.assertEqual(items[0]["kind"], "auto_exit")
        self.assertGreater(items[0]["delta_bytes"], 0)

    def test_http_c3_endpoints(self):
        """验证 HTTP 路由：collections / batch-organize / migrate-dir / saves timeline。"""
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

        st, cdata = req("GET", "/api/library/collections")
        self.assertEqual(st, 200)
        self.assertTrue(any(c["id"] == "builtin:favorite" for c in cdata["collections"]))

        url = "/api/library/collections"
        for rules in ({}, None, {"unknown": 1}, {"project_ids": []}, {"tags": [" "]},
                      {"keyword": " "}, {"recent_days": 0}, {"engine": "renpy", "min_versions": [1]}):
            with self.subTest(rules=rules):
                self.assertEqual(req("POST", url, {"name": "空集合测试", "rules": rules})[0], 400)
        self.assertEqual(req("POST", url, {"name": "未指定规则"})[0], 400)
        self.assertIn("集合操作", req("POST", url, {"action": "bad"})[1]["error"])
        status, saved = req("POST", url, {"name": "未收藏", "rules": {"favorite": False}})
        self.assertEqual(status, 200)
        self.assertEqual(len(saved["collections"]), len(cdata["collections"]) + 1)
        self.assertEqual(req("POST", url, {**saved["collection"], "rules": {}})[0], 400)
        self.assertEqual(req("GET", url)[1]["collections"], saved["collections"])

        st, bdata = req("POST", "/api/library/batch-organize", {
            "project_ids": [self.p2.id], "add_tags": ["已整理"], "favorite": True,
        })
        self.assertEqual(st, 200)
        self.assertEqual(bdata["result"]["updated"], 1)

        with patch.object(server_app, "_load_settings", return_value={"save_backup_dir": str(self.tmp / "vault")}):
            st_tl, tl_data = req("GET", "/api/saves/timeline")
            self.assertEqual(st_tl, 200)
            self.assertEqual(tl_data["total"], 0)

    def test_launch_immediate_exit_reports_error_never_fakes_playing_and_exposes_logs(self):
        """回归问题 59：游戏进程秒退或异常退出必须抛中文报错并带日志路径，禁止静默假报「在玩」。"""
        from core.runtime.process_manager import GameLaunchError, _build_clean_launch_env

        # 1. 启动环境应清理 ELECTRON_RUN_AS_NODE 等危险变量，防止 Electron 无窗口秒退
        with patch.dict("os.environ", {"ELECTRON_RUN_AS_NODE": "1", "NODE_OPTIONS": "--inspect"}):
            cleaned = _build_clean_launch_env()
            self.assertNotIn("ELECTRON_RUN_AS_NODE", cleaned)
            self.assertNotIn("NODE_OPTIONS", cleaned)

        # 2. 进程秒退（退出码 1 与 退出码 0）均抛 GameLaunchError，play_status 保持 unplayed 且自动挂载回滚
        ty_dir = self.tmp / "SkyAbove"
        (ty_dir / "tyrano").mkdir(parents=True)
        (ty_dir / "data" / "scenario").mkdir(parents=True)
        (ty_dir / "index.html").write_text("<html><BODY><div>ok</div></BODY></html>", encoding="utf-8")
        (ty_dir / "SkyAbove.exe").write_bytes(b"MZ")
        p_ty = project_mod.open_or_create_project(str(ty_dir), "tyrano", exe_path=str(ty_dir / "SkyAbove.exe"))
        p_ty.save_meta(play_status="unplayed")
        p_ty.update_cache({"Hello": "你好"}, source="manual", status="locked")

        class _CrashProc:
            def __init__(self, rc, stderr_text=""):
                self.pid = 7788
                self._rc = rc
                self.stderr_text = stderr_text

            def poll(self):
                return self._rc

        pm = GameProcessManager(poll_interval=0.05)
        with self.assertRaises(GameLaunchError) as ctx:
            launch_game_project(
                p_ty,
                settings={"auto_mount_on_launch": True},
                body={"startup_probe_sec": 0.05},
                process_manager=pm,
                popen_fn=lambda cmd, cwd=None: _CrashProc(1, "SyntaxError: unexpected token"),
            )
        self.assertIn("异常退出（退出码 1）", str(ctx.exception))
        self.assertIn("SyntaxError", str(ctx.exception))
        self.assertEqual(p_ty.meta["play_status"], "unplayed")
        self.assertFalse(p_ty.meta.get("hook_installed"))
        self.assertEqual(int(p_ty.meta.get("launch_count") or 0), 0)
        self.assertFalse(pm.is_running(p_ty.id))

        # 退出码 0 但立刻秒退同样报错，绝不静默假报在玩
        with self.assertRaises(GameLaunchError) as ctx0:
            launch_game_project(
                p_ty,
                settings={"auto_mount_on_launch": False},
                body={"startup_probe_sec": 0.05},
                process_manager=pm,
                popen_fn=lambda cmd, cwd=None: _CrashProc(0),
            )
        self.assertIn("立即退出", str(ctx0.exception))
        self.assertEqual(p_ty.meta["play_status"], "unplayed")

        # Electron 缺失 resources/app/package.json 且标准输出为空时给出明确中文诊断（回归问题 59）
        sky_dir = self.tmp / "SkyMissingPkg"
        (sky_dir / "resources" / "app").mkdir(parents=True)
        (sky_dir / "resources" / "app" / "main.js").write_text(
            "const pkg = JSON.parse(fs.readFileSync(__dirname + '/package.json'));",
            encoding="utf-8",
        )
        (sky_dir / "The_Sky_Above.exe").write_bytes(b"MZ")
        p_sky = project_mod.open_or_create_project(str(sky_dir), "tyrano", exe_path=str(sky_dir / "The_Sky_Above.exe"))
        with self.assertRaises(GameLaunchError) as ctx_sky:
            launch_game_project(
                p_sky,
                settings={"auto_mount_on_launch": False},
                body={"startup_probe_sec": 0.05},
                process_manager=pm,
                popen_fn=lambda cmd, cwd=None: _CrashProc(1, ""),
            )
        self.assertIn("resources/app/package.json", str(ctx_sky.exception))

        # 3. 探活通过后 5 秒内异步崩溃：写入 recent_failures 并回滚 play_status 为 unplayed
        class _DelayedCrashProc:
            def __init__(self):
                self.pid = 8899
                self.crashed = False
                self.stderr_text = "Fatal GPU error"

            def poll(self):
                return 2 if self.crashed else None

        delayed = _DelayedCrashProc()
        res_ok = launch_game_project(
            p_ty,
            settings={"auto_mount_on_launch": False},
            body={"startup_probe_sec": 0.02},
            process_manager=pm,
            popen_fn=lambda cmd, cwd=None: delayed,
        )
        self.assertEqual(res_ok["pid"], 8899)
        self.assertEqual(p_ty.meta["play_status"], "playing")
        delayed.crashed = True
        for _ in range(40):
            if not pm.is_running(p_ty.id):
                break
            time.sleep(0.05)
        self.assertEqual(p_ty.meta["play_status"], "unplayed")
        recent = pm.list_recent_failures()
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["project_id"], p_ty.id)
        self.assertIn("Fatal GPU error", recent[0]["message"])

        # 4. HTTP 端到端：POST /launch 返回 422 + log_path，POST /api/diagnostics/open-logs 可用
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

        with patch("core.runtime.launch_service.launch_game_project", side_effect=GameLaunchError(
            "游戏启动后异常退出（退出码 1）", exit_code=1, log_path=str(self.tmp / "logs" / "launch_x.log"),
        )):
            st_l, d_l = req("POST", f"/api/projects/{p_ty.id}/launch", {})
        self.assertEqual(st_l, 422)
        self.assertTrue(d_l["launch_failed"])
        self.assertEqual(d_l["exit_code"], 1)
        self.assertTrue(d_l["log_path"].endswith("launch_x.log"))

        with patch("os.startfile", create=True), patch("server.routes_system.subprocess.Popen"):
            st_log, d_log = req("POST", "/api/diagnostics/open-logs", {})
        self.assertEqual(st_log, 200)
        self.assertTrue(d_log["ok"])

    def test_launch_auto_refreshes_stale_mounted_dict_across_engines(self):
        """P2：已挂载游戏启动前自动比对词库指纹——未变化跳过写盘，有变化静默刷新挂载词典。"""
        import zlib
        from core.runtime.mount_sync import install_hook_with_digest

        pm = GameProcessManager(poll_interval=0.02)

        # 1) Ren'Py：首次挂载后未修改词库直接启动 -> mount_refreshed=False 且不重复 install_hook
        self.p1.update_cache({"Hello": "初版你好"}, source="llm", status="auto")
        ad_rp = get_adapter("renpy")
        install_hook_with_digest(ad_rp, self.p1, str(self.game1_dir))

        proc1 = _FakeProc(pid=9101)
        with patch.object(ad_rp, "install_hook", wraps=ad_rp.install_hook) as spy_rp:
            res1 = launch_game_project(
                self.p1,
                settings={"auto_mount_on_launch": True},
                body={},
                process_manager=pm,
                popen_fn=lambda cmd, cwd=None: proc1,
            )
            self.assertFalse(res1["mount_refreshed"])
            spy_rp.assert_not_called()
        proc1.finish()
        time.sleep(0.06)

        # 修改词库后再启动 -> mount_refreshed=True 且游戏目录 nexttrans_dict.zlib 自动更新为新版译文
        self.p1.update_cache({"Hello": "校对新版你好"}, source="manual", status="locked")
        proc2 = _FakeProc(pid=9102)
        res2 = launch_game_project(
            self.p1,
            settings={"auto_mount_on_launch": True},
            body={},
            process_manager=pm,
            popen_fn=lambda cmd, cwd=None: proc2,
        )
        self.assertTrue(res2["mount_refreshed"])
        rp_dict = json.loads(
            zlib.decompress((self.game1_dir / "game" / "nexttrans_dict.zlib").read_bytes()).decode("utf-8")
        )
        self.assertEqual(rp_dict.get("Hello"), "校对新版你好")
        proc2.finish()
        time.sleep(0.06)

        # 2) RPG Maker MZ：同样支持启动前词库变化自动静默重刷 data/nexttrans_dict.json
        rm_dir = self.tmp / "LaunchRMZ"
        (rm_dir / "data").mkdir(parents=True)
        (rm_dir / "js" / "plugins").mkdir(parents=True)
        (rm_dir / "data" / "System.json").write_text('{"gameTitle":"RMZ"}', encoding="utf-8")
        (rm_dir / "js" / "plugins.js").write_text("var $plugins = [];\n", encoding="utf-8")
        (rm_dir / "Game.exe").write_bytes(b"MZ")
        p_rm = project_mod.open_or_create_project(str(rm_dir), "rpgmaker", exe_path=str(rm_dir / "Game.exe"))
        p_rm.update_cache({"Start": "旧开始"}, source="llm", status="auto")
        install_hook_with_digest(get_adapter("rpgmaker"), p_rm, str(rm_dir))

        p_rm.update_cache({"Start": "新开始"}, source="manual", status="locked")
        proc3 = _FakeProc(pid=9103)
        res3 = launch_game_project(
            p_rm,
            settings={"auto_mount_on_launch": True},
            body={},
            process_manager=pm,
            popen_fn=lambda cmd, cwd=None: proc3,
        )
        self.assertTrue(res3["mount_refreshed"])
        rm_dict = json.loads((rm_dir / "data" / "nexttrans_dict.json").read_text(encoding="utf-8"))
        self.assertEqual(rm_dict.get("Start"), "新开始")
        proc3.finish()
        time.sleep(0.06)

