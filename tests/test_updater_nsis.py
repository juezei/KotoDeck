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
