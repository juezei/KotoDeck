"""NSIS 自动更新模块单元测试：预发布版本比较、资产筛选、安装包下载与静默原地升级脚本生成。"""
import hashlib
import http.server
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import core.runtime.updater as updater_mod


class TestUpdaterNsis(unittest.TestCase):
    def test_upgrade_scripts_break_away_only_from_managed_windows_job(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(updater_mod.sys, "platform", "win32"),
            mock.patch.object(updater_mod.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True),
            mock.patch.object(updater_mod.subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000, create=True),
            mock.patch.object(updater_mod.subprocess, "Popen") as popen,
            mock.patch.object(threading, "Thread"),
            mock.patch.dict(os.environ, {"KOTODECK_SIDECAR_JOB": "1"}),
        ):
            updater_mod.schedule_nsis_upgrade("setup.exe", tmp, target_dir=tmp)
            updater_mod.schedule_frozen_replace(tmp, tmp)
            self.assertEqual(popen.call_count, 2)
            for call in popen.call_args_list:
                self.assertEqual(call.kwargs["creationflags"], 0x09000000)
                self.assertNotIn("KOTODECK_SIDECAR_JOB", call.kwargs["env"])
            del os.environ["KOTODECK_SIDECAR_JOB"]
            updater_mod.schedule_nsis_upgrade("setup.exe", tmp, target_dir=tmp)
            self.assertEqual(popen.call_args.kwargs["creationflags"], 0x08000000)

    def test_semver_prerelease_comparison(self):
        self.assertTrue(updater_mod.is_newer("0.10.0-beta.1", "0.10.0-alpha.2"))
        self.assertTrue(updater_mod.is_newer("0.10.0-beta.2", "0.10.0-beta.1"))
        self.assertTrue(updater_mod.is_newer("0.10.0", "0.10.0-beta.1"))
        self.assertFalse(updater_mod.is_newer("0.10.0-beta.1", "0.10.0"))
        self.assertFalse(updater_mod.is_newer("0.10.0-beta.1", "0.10.0-beta.1"))
        self.assertTrue(updater_mod.is_newer("v0.10.1-alpha.1", "0.10.0"))

    def test_beta_channel_picks_highest_version_and_nsis_asset(self):
        gh = "https" + "://github.com/a/b/"
        proxy = "https" + "://mirror.local"
        releases = [
            {
                "tag_name": "v0.10.0-alpha.2",
                "draft": False,
                "prerelease": True,
                "body": "alpha notes",
                "assets": [
                    {"name": "KotoDeck_0.10.0-alpha.2_x64-setup.exe", "browser_download_url": gh + "alpha.exe"}
                ],
            },
            {
                "tag_name": "v0.10.0-beta.1",
                "draft": False,
                "prerelease": True,
                "body": "beta notes",
                "assets": [
                    {"name": "KotoDeck_0.10.0-beta.1_x64_en-US.msi", "browser_download_url": gh + "beta.msi"},
                    {"name": "KotoDeck_0.10.0-beta.1_x64-setup.exe", "browser_download_url": gh + "beta-setup.exe"},
                ],
            },
        ]
        with mock.patch.object(updater_mod, "_http_get_json", return_value=releases):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": "juezei/KotoDeck",
                "update_channel": "beta",
                "current_version": "0.10.0-alpha.2",
                "update_proxy_prefix": proxy,
            })
        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.10.0-beta.1")
        self.assertEqual(res["asset_kind"], "nsis_installer")
        self.assertEqual(res["asset_name"], "KotoDeck_0.10.0-beta.1_x64-setup.exe")
        self.assertEqual(res["download_url"], proxy + "/" + gh + "beta-setup.exe")

    def test_check_update_resolves_sha256_from_asset_digest_and_companion_file(self):
        """问题 17：check_update 优先读取资产 digest，缺失时拉取伴随 .sha256 校验文件，失败优雅降级。"""
        gh = "https" + "://github.com/juezei/KotoDeck/releases/download/v0.20.4/"
        proxy = "https" + "://mirror.local"
        digest_hex = "a" * 64
        file_hex = "b" * 64
        other_hex = "c" * 64
        exe_name = "KotoDeck_0.20.4_x64-setup.exe"

        # 1. 资产自带 GitHub API digest 字段（sha256:<64hex>）-> 零额外请求直接命中
        rel_digest = {
            "tag_name": "v0.20.4",
            "draft": False,
            "body": "release notes without sha",
            "assets": [
                {
                    "name": exe_name,
                    "browser_download_url": gh + exe_name,
                    "digest": f"sha256:{digest_hex.upper()}",
                },
                {
                    "name": exe_name + ".sha256",
                    "browser_download_url": gh + exe_name + ".sha256",
                },
            ],
        }
        with (
            mock.patch.object(updater_mod, "_http_get_json", return_value=rel_digest),
            mock.patch.object(updater_mod, "_http_get_text") as mock_txt,
        ):
            r1 = updater_mod.check_update({
                "update_source": "github",
                "update_repo": "juezei/KotoDeck",
                "update_channel": "stable",
                "current_version": "0.20.3",
            })
        self.assertEqual(r1["sha256"], digest_hex)
        mock_txt.assert_not_called()

        # 2. 无 digest 且正文无 sha256 -> 拉取伴随 .sha256 文件（自动套用代理前缀）
        rel_sidecar = {
            "tag_name": "v0.20.4",
            "draft": False,
            "body": "notes",
            "assets": [
                {"name": exe_name, "browser_download_url": gh + exe_name},
                {"name": exe_name + ".sha256", "browser_download_url": gh + exe_name + ".sha256"},
            ],
        }
        with (
            mock.patch.object(updater_mod, "_http_get_json", return_value=rel_sidecar),
            mock.patch.object(updater_mod, "_http_get_text", return_value=f"{file_hex}  {exe_name}\n") as mock_txt2,
        ):
            r2 = updater_mod.check_update({
                "update_source": "github",
                "update_repo": "juezei/KotoDeck",
                "update_channel": "stable",
                "current_version": "0.20.3",
                "update_proxy_prefix": proxy,
            })
        self.assertEqual(r2["sha256"], file_hex)
        mock_txt2.assert_called_once_with(proxy + "/" + gh + exe_name + ".sha256", timeout=8)

        # 3. 多行 SHA256SUMS.txt 按文件名精确匹配，且伴随文件网络异常时优雅降级为空串不崩溃
        sums_body = f"{other_hex}  other.zip\n{file_hex}  {exe_name}\n"
        self.assertEqual(updater_mod._parse_checksum_file(sums_body, exe_name), file_hex)
        with (
            mock.patch.object(updater_mod, "_http_get_json", return_value=rel_sidecar),
            mock.patch.object(updater_mod, "_http_get_text", side_effect=OSError("network down")),
        ):
            r3 = updater_mod.check_update({
                "update_source": "github",
                "update_repo": "juezei/KotoDeck",
                "update_channel": "stable",
                "current_version": "0.20.3",
            })
        self.assertTrue(r3["has_update"])
        self.assertEqual(r3["sha256"], "")

    def test_download_nsis_installer_and_schedule_silent_bat(self):
        fake_exe = b"MZ" + b"\x00" * 1024
        good_sha = hashlib.sha256(fake_exe).hexdigest()

        class _H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(fake_exe)))
                self.end_headers()
                self.wfile.write(fake_exe)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        tmp_install = tempfile.mkdtemp(prefix="kotodeck_inst_")
        pkg = None
        try:
            url = "http" + f"://127.0.0.1:{port}/KotoDeck_0.10.0-beta.1_x64-setup.exe"
            events = []
            pkg = updater_mod.download_update(url, progress_cb=events.append, expected_sha256=good_sha)
            self.assertEqual(pkg["kind"], "nsis_installer")
            self.assertTrue(os.path.isfile(pkg["installer_path"]))
            self.assertTrue(any(e.get("percent") == 100 for e in events))

            sched = updater_mod.schedule_nsis_upgrade(
                pkg["installer_path"],
                pkg["tmp_root"],
                target_dir=tmp_install,
                exit_process=False,
            )
            self.assertEqual(sched["mode"], "nsis_silent_upgrade")
            with open(sched["bat_path"], "r", encoding="utf-8") as f:
                bat_text = f.read()
            self.assertIn(f"/S /D={os.path.abspath(tmp_install)}", bat_text)
            self.assertIn("kotodeck-desktop.exe", bat_text)
        finally:
            srv.shutdown()
            srv.server_close()
            if pkg:
                shutil.rmtree(pkg["tmp_root"], ignore_errors=True)
            shutil.rmtree(tmp_install, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
