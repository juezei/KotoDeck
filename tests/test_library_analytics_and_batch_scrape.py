"""专项 E 单元测试：每日游玩时长记录、游玩数据看板（排行/热力图/分布）与批量元数据刮削。"""
import http.client
import http.server
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

from PIL import Image

import core.common as common_mod
import core.library.analytics as analytics_mod
import core.project as project_mod
import server.app as server_app


class TestLibraryAnalyticsAndBatchScrape(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_analytics_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_record_play_session_and_compute_analytics_heatmap(self):
        p1 = project_mod.Project("game_alpha")
        p1.save_meta(name="Alpha", title_zh="阿尔法", engine="renpy", play_status="playing", launch_count=3)
        p2 = project_mod.Project("game_beta")
        p2.save_meta(
            name="Beta",
            engine="rpgmaker_mz",
            play_status="completed",
            play_seconds=7200,
            launch_count=2,
            last_played_at=int(datetime(2026, 6, 15, 20, 0, 0).timestamp()),
        )

        # 为 p1 记录连续两天游玩
        analytics_mod.record_play_session(p1, 1800, ended_at=datetime(2026, 6, 14, 21, 0, 0).timestamp())
        analytics_mod.record_play_session(p1, 3600, ended_at=datetime(2026, 6, 15, 22, 0, 0).timestamp())
        self.assertEqual(p1.meta["play_seconds"], 5400)
        self.assertEqual(p1.meta["play_daily"]["2026-06-14"], 1800)
        self.assertEqual(p1.meta["play_daily"]["2026-06-15"], 3600)

        rep = analytics_mod.compute_library_analytics([p1, p2], year=2026)
        ov = rep["overview"]
        self.assertEqual(ov["total_games"], 2)
        self.assertEqual(ov["total_play_seconds"], 5400 + 7200)
        self.assertEqual(ov["active_days"], 2)
        self.assertEqual(ov["longest_streak"], 2)
        self.assertEqual(ov["peak_day"], "2026-06-15")
        self.assertEqual(ov["peak_day_seconds"], 3600 + 7200)
        # 排行应按时长降序（Beta 7200 > Alpha 5400）
        self.assertEqual(rep["top_played"][0]["id"], "game_beta")
        self.assertEqual(rep["top_played"][1]["id"], "game_alpha")
        self.assertEqual(rep["engine_counts"]["rpgmaker"], 1)
        self.assertEqual(rep["engine_counts"]["renpy"], 1)
        self.assertEqual(len(rep["heatmap"]), 365)

    def test_translated_games_count_hits_and_mounts_independently_of_labels(self):
        official = project_mod.Project("official")
        official_dir = os.path.join(self.tmp, "official_install")
        official.save_meta(installations=[{
            "id": "official_copy", "game_dir": official_dir, "engine": "renpy",
            "chinese_localization": {"has_chinese": True, "source": "official", "verified": True},
        }], game_dir=official_dir, hook_installed=True)
        mounted = project_mod.Project("mounted")
        mounted.save_meta(hook_installed=True)
        imported = project_mod.Project("imported")
        imported.update_cache({"Save": "保存", "Skip": "   "})
        games = [official, mounted, imported]
        self.assertEqual(analytics_mod.compute_library_analytics(games)["overview"]["translated_games"], 2)
        common_mod.save_json(imported.ui_path, {"items": [{"text": "Skip"}]})
        overview = analytics_mod.compute_library_analytics(games)["overview"]
        self.assertEqual(overview["translated_games"], 2)
        self.assertEqual(overview["chinese_games"], 0)
        self.assertEqual(overview["mounted_games"], 2)
        self.assertEqual(overview["dict_translated_games"], 0)
        common_mod.save_json(imported.contexts_path, {"scenes": [{"entries": [{"text": "Save"}]}]})
        overview = analytics_mod.compute_library_analytics(games)["overview"]
        self.assertEqual(overview["translated_games"], 3)
        self.assertEqual(overview["chinese_games"], 1)
        self.assertEqual(overview["dict_translated_games"], 1)

    def test_batch_scrape_only_missing_and_cancel(self):
        p1 = project_mod.Project("need_meta")
        p1.save_meta(name="Scarlet Law", original_title="Scarlet Law", steam_app_id="1001", engine="renpy")
        p2 = project_mod.Project("already_done")
        p2.save_meta(name="Done", title_zh="已完成", engine="renpy", cover="cover.png")
        with open(os.path.join(p2.dir, "cover.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        fake_search = {
            "results": [
                {
                    "source": "steam",
                    "external_id": "1001",
                    "title_zh": "猩红法则",
                    "title_zh_kind": "official",
                    "title_zh_locale": "zh-CN",
                    "original_title": "Scarlet Law",
                    "developer": "jypgames",
                    "aliases": ["ScarletLaw"],
                    "cover_url": "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1001/header.jpg",
                }
            ],
            "errors": {},
        }

        raw = io.BytesIO()
        Image.effect_noise((460, 215), 60).save(raw, format="PNG")
        response = (raw.getvalue(), "image/png", fake_search["results"][0]["cover_url"])
        events = []
        with (
            mock.patch.object(analytics_mod, "search_metadata", return_value=fake_search) as m_search,
            mock.patch("core.library.metadata_scraper._urlopen_read", return_value=response),
        ):
            res = analytics_mod.batch_scrape_projects(
                [p1, p2],
                only_missing=True,
                apply_cover=True,
                progress_cb=events.append,
            )

        # p2 已有译名与封面，应被过滤，只刮削 p1
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["updated"], 1)
        self.assertEqual(m_search.call_count, 1)
        self.assertEqual(p1.meta["title_zh"], "猩红法则")
        self.assertEqual(p1.meta["title_zh_kind"], "official")
        self.assertEqual(p1.meta["developer"], "jypgames")
        self.assertTrue(bool(p1.cover_path()))
        self.assertEqual(p1.meta["cover_source"], "steam")
        self.assertTrue(any(e.get("percent") == 100 for e in events))

    def test_http_library_analytics_and_batch_scrape(self):
        p1 = project_mod.Project("http_lib_g1")
        p1.save_meta(name="Hero Quest", engine="unity", play_seconds=1200, launch_count=1)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            headers = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/library/analytics?year=2026", headers=headers)
            r1 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(r1["year"], 2026)
            self.assertEqual(r1["overview"]["total_games"], 1)
            self.assertEqual(r1["overview"]["total_play_seconds"], 1200)

            with mock.patch.object(analytics_mod, "search_metadata", return_value={"results": [], "errors": {}}):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("POST", "/api/library/batch-scrape", body=json.dumps({"only_missing": True}), headers=headers)
                r2 = json.loads(conn.getresponse().read().decode("utf-8"))
                conn.close()
                tid = r2["task_id"]
                self.assertTrue(bool(tid))
                for _ in range(30):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", f"/api/tasks/{tid}", headers=headers)
                    tv = json.loads(conn.getresponse().read().decode("utf-8"))
                    conn.close()
                    if tv.get("status") in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.1)
                self.assertEqual(tv["status"], "done")
                self.assertEqual(tv["result"]["total"], 1)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
