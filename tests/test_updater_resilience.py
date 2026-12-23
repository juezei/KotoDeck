"""更新器防 GitHub 403 限流三层容错与 CI latest.json 契约单元测试。"""
import email.message
import http.server
import io
import json
import os
import threading
import unittest
import urllib.error
from unittest import mock

import core.runtime.updater as updater_mod
from server.routes_system import handle_system_post

GH_HOST = "https" + "://github.com"
API_HOST = "https" + "://api.github.com"
PROXY_HOST = "https" + "://mirror.local"
ATOM_NS = "http" + "://www.w3.org/2005/Atom"
REPO = "juezei/KotoDeck"


def _make_http_error(url: str, code: int, msg: str = "Forbidden", headers: dict | None = None):
    hdrs = email.message.Message()
    for k, v in (headers or {}).items():
        hdrs[k] = str(v)
    return urllib.error.HTTPError(url, code, msg, hdrs, io.BytesIO(b""))


class _FakeHandler:
    def __init__(self):
        self.status = None
        self.payload = None

    def _send_json(self, status: int, payload: dict):
        self.status = status
        self.payload = payload


class TestUpdaterResilience(unittest.TestCase):
    def setUp(self):
        updater_mod.clear_etag_cache()

    def tearDown(self):
        updater_mod.clear_etag_cache()

    def test_stable_prefers_cdn_latest_json_and_skips_api(self):
        sha = "a" * 64
        exe = "KotoDeck_0.20.8_x64-setup.exe"
        manifest = {
            "schema_version": 1,
            "version": "0.20.8",
            "tag_name": "v0.20.8",
            "channel": "stable",
            "asset_name": exe,
            "asset_kind": "nsis_installer",
            "download_url": f"{GH_HOST}/{REPO}/releases/download/v0.20.8/{exe}",
            "sha256": sha,
            "release_url": f"{GH_HOST}/{REPO}/releases/tag/v0.20.8",
            "published_at": "2026-12-23T12:00:00Z",
            "notes": "- fix updater rate limit",
        }
        calls = []

        def fake_get_json(url, timeout=15):
            calls.append(url)
            if url.endswith("/releases/latest/download/latest.json"):
                return manifest
            raise AssertionError(f"Should not hit API when latest.json succeeds: {url}")

        with mock.patch.object(updater_mod, "_http_get_json", side_effect=fake_get_json):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": REPO,
                "update_channel": "stable",
                "current_version": "0.20.7",
                "update_proxy_prefix": PROXY_HOST,
            })

        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith(PROXY_HOST + "/"))
        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.20.8")
        self.assertEqual(res["check_source"], "github_latest_json")
        self.assertEqual(res["sha256"], sha)
        self.assertEqual(res["download_url"], f"{PROXY_HOST}/{GH_HOST}/{REPO}/releases/download/v0.20.8/{exe}")

    def test_stable_falls_back_to_api_when_latest_json_missing(self):
        exe = "KotoDeck_0.20.7_x64-setup.exe"
        sha = "d" * 64
        api_rel = {
            "tag_name": "v0.20.7",
            "body": "notes",
            "html_url": f"{GH_HOST}/{REPO}/releases/tag/v0.20.7",
            "assets": [{
                "name": exe,
                "browser_download_url": f"{GH_HOST}/{REPO}/releases/download/v0.20.7/{exe}",
                "digest": f"sha256:{sha}",
            }],
        }

        def fake_get_json(url, timeout=15):
            if url.endswith("/latest.json"):
                raise _make_http_error(url, 404, "Not Found")
            if url == f"{API_HOST}/repos/{REPO}/releases/latest":
                return api_rel
            raise AssertionError(f"Unexpected url: {url}")

        with mock.patch.object(updater_mod, "_http_get_json", side_effect=fake_get_json):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": REPO,
                "update_channel": "stable",
                "current_version": "0.20.6",
            })

        self.assertTrue(res["has_update"])
        self.assertEqual(res["check_source"], "github_api")
        self.assertEqual(res["sha256"], sha)

    def test_http_get_json_etag_304_reuses_cache(self):
        seen_if_none_match = []
        payload = {"tag_name": "v0.20.8", "assets": []}

        class _EtagHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                inm = self.headers.get("If-None-Match")
                seen_if_none_match.append(inm)
                if inm == '"etag-v0208"':
                    self.send_response(304)
                    self.end_headers()
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("ETag", '"etag-v0208"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _EtagHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = "http" + f"://127.0.0.1:{port}/latest"
            first = updater_mod._http_get_json(url)
            first["mutated"] = True
            second = updater_mod._http_get_json(url)
            self.assertEqual(seen_if_none_match, [None, '"etag-v0208"'])
            self.assertEqual(second["tag_name"], "v0.20.8")
            self.assertNotIn("mutated", second)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_stable_api_403_falls_back_to_redirect_and_expanded_assets(self):
        exe = "KotoDeck_0.20.8_x64-setup.exe"
        sha = "e" * 64
        expanded_html = (
            f'<div><a href="/{REPO}/releases/download/v0.20.8/{exe}">{exe}</a>'
            f'<a href="/{REPO}/releases/download/v0.20.8/{exe}.sha256">{exe}.sha256</a></div>'
        )

        def fake_get_json(url, timeout=15):
            if url.endswith("/latest.json"):
                raise _make_http_error(url, 404, "Not Found")
            raise _make_http_error(url, 403, "rate limit exceeded", {"X-RateLimit-Remaining": "0"})

        def fake_get_text(url, timeout=10, max_bytes=262144):
            if url.endswith("/releases/expanded_assets/v0.20.8"):
                return expanded_html
            if url.endswith(f"/{exe}.sha256"):
                return f"{sha}  {exe}\n"
            raise AssertionError(f"Unexpected text url: {url}")

        with (
            mock.patch.object(updater_mod, "_http_get_json", side_effect=fake_get_json),
            mock.patch.object(updater_mod, "_http_get_text", side_effect=fake_get_text),
            mock.patch.object(
                updater_mod,
                "_http_resolve_redirect",
                return_value=f"{GH_HOST}/{REPO}/releases/tag/v0.20.8",
            ),
        ):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": REPO,
                "update_channel": "stable",
                "current_version": "0.20.3",
                "update_proxy_prefix": PROXY_HOST,
            })

        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.20.8")
        self.assertEqual(res["check_source"], "github_web_fallback")
        self.assertEqual(res["asset_name"], exe)
        self.assertEqual(res["asset_kind"], "nsis_installer")
        self.assertEqual(res["sha256"], sha)
        self.assertEqual(res["download_url"], f"{PROXY_HOST}/{GH_HOST}/{REPO}/releases/download/v0.20.8/{exe}")

    def test_stable_api_429_redirect_fail_uses_atom_excluding_prerelease_and_tag_manifest(self):
        sha = "f" * 64
        exe = "KotoDeck_0.20.8_x64-setup.exe"
        atom_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="{ATOM_NS}">
          <entry>
            <link rel="alternate" href="{GH_HOST}/{REPO}/releases/tag/v0.21.0-beta.1"/>
            <updated>2026-12-24T00:00:00Z</updated>
            <content type="html">&lt;p&gt;beta notes&lt;/p&gt;</content>
          </entry>
          <entry>
            <link rel="alternate" href="{GH_HOST}/{REPO}/releases/tag/v0.20.8"/>
            <updated>2026-12-23T12:00:00Z</updated>
            <content type="html">&lt;p&gt;stable notes&lt;/p&gt;</content>
          </entry>
        </feed>"""

        def fake_get_json(url, timeout=15):
            if url.endswith("/releases/latest/download/latest.json"):
                raise _make_http_error(url, 404, "Not Found")
            if url.endswith("/releases/download/v0.20.8/latest.json"):
                return {
                    "version": "0.20.8",
                    "asset_name": exe,
                    "download_url": f"{GH_HOST}/{REPO}/releases/download/v0.20.8/{exe}",
                    "sha256": sha,
                }
            raise _make_http_error(url, 429, "Too Many Requests", {"Retry-After": "120"})

        with (
            mock.patch.object(updater_mod, "_http_get_json", side_effect=fake_get_json),
            mock.patch.object(updater_mod, "_http_resolve_redirect", side_effect=OSError("redirect failed")),
            mock.patch.object(updater_mod, "_http_get_text", return_value=atom_xml),
        ):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": REPO,
                "update_channel": "stable",
                "current_version": "0.20.3",
            })

        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.20.8")
        self.assertEqual(res["check_source"], "github_tag_manifest")
        self.assertEqual(res["notes"], "stable notes")
        self.assertEqual(res["sha256"], sha)

    def test_beta_api_403_falls_back_to_atom_highest_semver(self):
        exe = "KotoDeck_0.21.0-beta.2_x64-setup.exe"
        sha = "1" * 64
        atom_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="{ATOM_NS}">
          <entry>
            <link rel="alternate" href="{GH_HOST}/{REPO}/releases/tag/v0.20.8"/>
            <updated>2026-12-24T01:00:00Z</updated>
            <content type="html">&lt;p&gt;hotfix&lt;/p&gt;</content>
          </entry>
          <entry>
            <link rel="alternate" href="{GH_HOST}/{REPO}/releases/tag/v0.21.0-beta.2"/>
            <updated>2026-12-23T12:00:00Z</updated>
            <content type="html">&lt;ul&gt;&lt;li&gt;beta feature&lt;/li&gt;&lt;/ul&gt;</content>
          </entry>
        </feed>"""
        expanded_html = (
            f'<a href="/{REPO}/releases/download/v0.21.0-beta.2/{exe}">setup</a>'
            f'<a href="/{REPO}/releases/download/v0.21.0-beta.2/{exe}.sha256">sha</a>'
        )

        def fake_get_json(url, timeout=15):
            if url.endswith("/latest.json"):
                raise _make_http_error(url, 404, "Not Found")
            raise _make_http_error(url, 403, "rate limit exceeded", {"X-RateLimit-Remaining": "0"})

        def fake_get_text(url, timeout=10, max_bytes=262144):
            if url.endswith("/releases.atom"):
                return atom_xml
            if url.endswith("/releases/expanded_assets/v0.21.0-beta.2"):
                return expanded_html
            if url.endswith(f"/{exe}.sha256"):
                return f"{sha}  {exe}"
            raise AssertionError(f"Unexpected text url: {url}")

        with (
            mock.patch.object(updater_mod, "_http_get_json", side_effect=fake_get_json),
            mock.patch.object(updater_mod, "_http_get_text", side_effect=fake_get_text),
        ):
            res = updater_mod.check_update({
                "update_source": "github",
                "update_repo": REPO,
                "update_channel": "beta",
                "current_version": "0.21.0-beta.1",
            })

        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.21.0-beta.2")
        self.assertEqual(res["notes"], "beta feature")
        self.assertEqual(res["sha256"], sha)
        self.assertEqual(res["check_source"], "github_web_fallback")

    def test_format_rate_limit_error_and_update_route_message(self):
        err_403 = _make_http_error(
            f"{API_HOST}/repos/{REPO}/releases/latest",
            403,
            "rate limit exceeded",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000900"},
        )
        msg_403 = updater_mod.format_github_http_error(err_403, now=1700000000)
        self.assertIn("限流", msg_403)
        self.assertIn("15 分钟", msg_403)
        self.assertNotIn("切换更新通道", msg_403)

        err_429 = _make_http_error(
            f"{API_HOST}/repos/{REPO}/releases/latest",
            429,
            "Too Many Requests",
            {"Retry-After": "180"},
        )
        msg_429 = updater_mod.format_github_http_error(err_429)
        self.assertIn("3 分钟", msg_429)
        self.assertNotIn("切换更新通道", msg_429)

        handler = _FakeHandler()
        with mock.patch("server.routes_system.check_update", side_effect=err_403):
            handled = handle_system_post(
                handler,
                "/api/update/check",
                {"current_version": "0.20.3"},
                load_settings_fn=lambda: {"update_repo": REPO, "update_channel": "stable"},
            )
        self.assertTrue(handled)
        self.assertEqual(handler.status, 200)
        self.assertFalse(handler.payload["has_update"])
        self.assertIn("限流", handler.payload["error"])
        self.assertNotIn("切换更新通道", handler.payload["error"])

    def test_release_workflow_generates_and_publishes_latest_json(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        wf_path = os.path.join(repo_root, ".github", "workflows", "release.yml")
        script_path = os.path.join(repo_root, "scripts", "release_manifest.py")
        with open(wf_path, "r", encoding="utf-8") as f:
            wf_text = f.read()
        with open(script_path, "r", encoding="utf-8") as f:
            script_text = f.read()
        self.assertIn("python scripts/release_manifest.py", wf_text)
        self.assertIn("desktop/src-tauri/target/release/bundle/nsis/latest.json", wf_text)
        self.assertIn("latest.json", script_text)
        self.assertIn("schema_version", script_text)
        self.assertIn("download_url", script_text)
        self.assertIn("sha256", script_text)


if __name__ == "__main__":
    unittest.main()
