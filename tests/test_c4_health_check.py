"""C4 游戏健康检查、安全修复动作与脱敏诊断报告导出验收测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import core.common as common_mod
import core.library.project as project_mod
from core.runtime.health_check import (
    export_project_diagnostic_report,
    repair_project_health,
    run_project_health_check,
)
from server import app as server_app


class C4HealthCheckTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        pdir = str(self.tmp / "projects")
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", pdir))
        self.enterContext(patch.object(common_mod, "PROJECTS_DIR", pdir))

        self.gdir = self.tmp / "RenPySample"
        (self.gdir / "game").mkdir(parents=True)
        (self.gdir / "RenPySample.exe").write_bytes(b"MZ_FAKE")
        (self.gdir / "game" / "script.rpy").write_text('label start:\n    "SecretDialogueText"\n', encoding="utf-8")

        self.save_dir = self.tmp / "saves"
        self.save_dir.mkdir()
        (self.save_dir / "slot1.save").write_bytes(b"SAVE_1")
        self.vault = str(self.tmp / "vault")

        import core.runtime.health_check as health_mod

        fake_font = self.tmp / "FakeCJK.ttc"
        fake_font.write_bytes(b"FONT")
        if not any(Path(p).is_file() for p in health_mod._FONT_CANDIDATES):
            self.enterContext(patch.object(health_mod, "_FONT_CANDIDATES", (str(fake_font),)))

        self.proj = project_mod.open_or_create_project(
            str(self.gdir), "renpy", exe_path=str(self.gdir / "RenPySample.exe")
        )
        self.proj.save_meta(save_dir=str(self.save_dir))
        self.proj.update_cache({"SecretDialogueText": "绝密游戏正文译文"}, source="manual", status="locked")

    def test_true_remembrance_only_scores_applicable_checks(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        exe = root / "kirikiri-true-remembrance" / "game" / "true.exe"
        if not exe.is_file():
            self.skipTest("需要 True Remembrance 样本")
        project = project_mod.open_or_create_project(str(exe.parent), "kirikiri", exe_path=str(exe))
        empty = self.tmp / "empty"
        empty.mkdir()
        with patch.dict(os.environ, {"APPDATA": str(empty), "LOCALAPPDATA": str(empty)}):
            first = run_project_health_check(project, vault_dir=self.vault)
        self.assertEqual(first["applicable"], 2)
        self.assertEqual(first["counts"]["na"], 4)
        self.assertEqual(first["score"], 100)
        project.save_meta(save_dir=str(self.save_dir))
        needs_backup = run_project_health_check(project, vault_dir=self.vault)
        self.assertEqual(needs_backup["applicable"], 3)
        self.assertEqual(needs_backup["score"], 83)
        self.assertEqual(needs_backup["checks"][-1]["repair_action"], "backup_now")

    def test_six_checks_detect_issues_and_repairs_resolve_them(self):
        """检查主程序、版本、挂载依赖、残留、字体和备份，并验证自动修复动作逐项修复。"""
        # 1. 制造故障态：失效 exe_path、未挂载却残留 hook 文件、auto_font=False、无存档备份
        self.proj.save_meta(exe_path=str(self.gdir / "Missing.exe"), hook_installed=False)
        (self.gdir / "game" / "00_nexttrans_loader.rpy").write_text("# residue", encoding="utf-8")
        st = {"auto_font": False, "save_backup_dir": self.vault}

        rep = run_project_health_check(self.proj, settings=st)
        self.assertEqual(len(rep["checks"]), 6)
        by_key = {c["key"]: c for c in rep["checks"]}
        self.assertEqual(by_key["executable"]["repair_action"], "redetect_exe")
        self.assertEqual(by_key["residue"]["status"], "warn")
        self.assertEqual(by_key["residue"]["repair_action"], "clean_residue")
        self.assertEqual(by_key["font"]["status"], "warn")
        self.assertEqual(by_key["font"]["repair_action"], "enable_auto_font")
        self.assertEqual(by_key["backup"]["status"], "warn")
        self.assertEqual(by_key["backup"]["repair_action"], "backup_now")

        # 2. 逐项执行安全修复
        r_exe = repair_project_health(self.proj, "redetect_exe", settings=st)
        self.assertTrue(r_exe["ok"])
        self.assertTrue(self.proj.meta["exe_path"].endswith("RenPySample.exe"))

        r_res = repair_project_health(self.proj, "clean_residue", settings=st)
        self.assertTrue(r_res["ok"])
        self.assertFalse((self.gdir / "game" / "00_nexttrans_loader.rpy").exists())

        saved_patches = []
        r_font = repair_project_health(
            self.proj, "enable_auto_font", settings=st, save_settings_fn=saved_patches.append
        )
        self.assertEqual(saved_patches, [{"auto_font": True}])
        self.assertEqual(
            {c["key"]: c["status"] for c in r_font["health"]["checks"]}["font"],
            "ok",
        )

        st["auto_font"] = True
        r_bk = repair_project_health(self.proj, "backup_now", settings=st)
        self.assertTrue(r_bk["ok"])

        final_by_key = {c["key"]: c for c in r_bk["health"]["checks"]}
        for k in ("executable", "versions", "mount_deps", "residue", "font", "backup"):
            self.assertEqual(final_by_key[k]["status"], "ok", f"{k} should be ok: {final_by_key[k]}")
        self.assertEqual(r_bk["health"]["overall"], "ok")
        self.assertEqual(r_bk["health"]["score"], 100)

    def test_unity_missing_deps_and_renpy_missing_hook_remount_repair(self):
        """检查 Unity 缺少 BepInEx/XUnity 告警，以及 Ren'Py 挂载文件缺失后一键重新挂载修复。"""
        udir = self.tmp / "UnityGame"
        udir.mkdir()
        (udir / "UnityGame.exe").write_bytes(b"MZ")
        uproj = project_mod.open_or_create_project(str(udir), "unity", exe_path=str(udir / "UnityGame.exe"))
        urep = run_project_health_check(uproj, settings={"save_backup_dir": self.vault})
        umount = next(c for c in urep["checks"] if c["key"] == "mount_deps")
        self.assertEqual(umount["status"], "warn")
        self.assertIn("BepInEx", umount["summary"])

        # Ren'Py 标记已挂载但缺失文件 -> 报 error，执行 remount 后恢复 ok
        self.proj.save_meta(hook_installed=True)
        rep = run_project_health_check(self.proj, settings={"save_backup_dir": self.vault})
        m_item = next(c for c in rep["checks"] if c["key"] == "mount_deps")
        self.assertEqual(m_item["status"], "error")
        self.assertEqual(m_item["repair_action"], "remount")

        fixed = repair_project_health(self.proj, "remount", settings={"save_backup_dir": self.vault, "auto_font": True})
        m_after = next(c for c in fixed["health"]["checks"] if c["key"] == "mount_deps")
        self.assertEqual(m_after["status"], "ok")
        self.assertTrue((self.gdir / "game" / "00_nexttrans_loader.rpy").is_file())

    def test_export_sanitized_diagnostics_and_http_endpoints(self):
        """脱敏诊断包包含 project_health.json 且绝不泄露 API Key、用户名路径或游戏正文；验证 HTTP 路由。"""
        secret_key = "sk-super-secret-key-99998888"
        out_zip = str(self.tmp / "diag_out.zip")
        st = {"api_key": secret_key, "webdav_pass": "my-secret-pass", "save_backup_dir": self.vault, "auto_font": True}

        res = export_project_diagnostic_report(
            self.proj,
            settings=st,
            out_zip_path=out_zip,
            projects_dir=str(self.tmp / "projects"),
        )
        self.assertTrue(Path(res["zip_path"]).is_file())
        with zipfile.ZipFile(res["zip_path"], "r") as zf:
            names = set(zf.namelist())
            self.assertIn("project_health.json", names)
            all_text = "\n".join(zf.read(n).decode("utf-8", errors="ignore") for n in names)
        self.assertNotIn(secret_key, all_text)
        self.assertNotIn("my-secret-pass", all_text)
        self.assertNotIn("SecretDialogueText", all_text)
        self.assertNotIn("绝密游戏正文译文", all_text)

        # HTTP 端到端测试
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

        with patch.object(server_app, "_load_settings", return_value=st):
            st_h, hdata = req("GET", f"/api/projects/{self.proj.id}/health")
            self.assertEqual(st_h, 200)
            self.assertEqual(len(hdata["health"]["checks"]), 6)

            st_r, rdata = req("POST", f"/api/projects/{self.proj.id}/health-repair", {"action": "backup_now"})
            self.assertEqual(st_r, 200)
            self.assertTrue(rdata["result"]["ok"])

            st_e, edata = req("POST", f"/api/projects/{self.proj.id}/health-export", {"out_path": str(self.tmp / "http_diag.zip")})
            self.assertEqual(st_e, 200)
            self.assertTrue(Path(edata["result"]["zip_path"]).is_file())

    def test_health_check_detects_and_repairs_legacy_game_subdir_path(self):
        """C4 体检识别历史遗留的 \\game 内部子目录，并支持 normalize_game_dir 一键归位至根目录。"""
        sub_game = str(self.gdir / "game")
        (self.gdir / "renpy").mkdir(exist_ok=True)
        insts = self.proj.get_installations()
        insts[0]["game_dir"] = sub_game
        insts[0]["exe_path"] = ""
        self.proj.save_meta(game_dir=sub_game, exe_path="", installations=insts)

        rep = run_project_health_check(self.proj, settings={"save_backup_dir": self.vault, "auto_font": True})
        exe_chk = next(c for c in rep["checks"] if c["key"] == "executable")
        self.assertEqual(exe_chk["status"], "warn")
        self.assertEqual(exe_chk["repair_action"], "normalize_game_dir")
        self.assertIn("内部子目录", exe_chk["summary"])

        repaired = repair_project_health(
            self.proj,
            "normalize_game_dir",
            settings={"save_backup_dir": self.vault, "auto_font": True},
        )
        self.assertTrue(repaired["ok"])
        self.assertEqual(Path(self.proj.meta["game_dir"]).resolve(), self.gdir.resolve())
        self.assertTrue(self.proj.meta["exe_path"].endswith("RenPySample.exe"))
        self.assertEqual(Path(self.proj.get_installations()[0]["game_dir"]).resolve(), self.gdir.resolve())
        after_chk = next(c for c in repaired["health"]["checks"] if c["key"] == "executable")
        self.assertEqual(after_chk["status"], "ok")

