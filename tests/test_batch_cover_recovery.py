"""回放封面提交与批量撤销竞态。隔离 HTTP 服务控制图片响应顺序。"""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from core import common
from core.library import batch_scrape, batch_scrape_history, cover_extractor, metadata_scraper, project
from core.library.batch_scrape_helpers import apply_safe_meta_patch
from core.library.dlsite_cover_upgrader import cover_upgrade_flags, upgrade_jp_covers_from_dlsite
from core.library.http_client import source_circuit
from server import app
from tests.test_scraper_title_provenance import _DLSITE_CODE, _DLSITE_NAMES

_BATCH = "/api/library/batch-scrape"


class BatchCoverRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / "game"
        self.game.mkdir()
        for module in (common, project):
            self.enterContext(patch.object(module, "PROJECTS_DIR", str(self.root / "projects")))
        self.proj = project.Project("rabbit")
        self.icon = Path(self.proj.dir) / "cover.png"
        self.icon_bytes = (Path(__file__).resolve().parents[1] / "assets/icon-256.png").read_bytes()
        self.icon.write_bytes(self.icon_bytes)
        self.proj.save_meta(
            name=_DLSITE_NAMES[""], engine="generic", game_dir=str(self.game), rj_code=_DLSITE_CODE,
            cover=self.icon.name, cover_source="icon", cover_is_icon=True, cover_url_remote="",
        )
        self.started = threading.Event()
        self.release = threading.Event()
        self.second_started = threading.Event()
        self.second_release = threading.Event()
        buf = io.BytesIO()
        Image.effect_noise((560, 420), 60).save(buf, format="JPEG")
        self.picture = buf.getvalue()
        fixture = self

        class Handler(app.Handler):
            def do_GET(self):
                if self.path not in ("/slow.jpg", "/main.jpg", "/second.jpg"):
                    return super().do_GET()
                if self.path == "/slow.jpg":
                    fixture.started.set()
                    if not fixture.release.wait(5):
                        self.send_error(408)
                        return
                if self.path == "/second.jpg":
                    fixture.second_started.set()
                    if not fixture.second_release.wait(5):
                        self.send_error(408)
                        return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(fixture.picture)))
                self.end_headers()
                self.wfile.write(fixture.picture)

        self.server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(self.server.shutdown)
        self.pool = self.enterContext(ThreadPoolExecutor(max_workers=2))
        self.addCleanup(self.release.set)
        self.addCleanup(self.second_release.set)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.media = f"/api/projects/{self.proj.id}/cover"
        self.enterContext(patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"}))

    def test_incremental_title_response_skips_unrelated_project_stats(self):
        other = project.Project('other')
        other.save_meta(name='Peeping Office Worker', engine='unity')
        request = dict(project_ids=[self.proj.id], use_online_db=False, fill_search_title_zh=False)
        route = '/api/library/translate-titles'
        self.assertEqual(len(self.request(route, request)['projects']), 2)
        with patch.object(project.Project, 'stats', autospec=True, side_effect=project.Project.stats) as stats:
            result = self.request(route, dict(request, only_requested_projects=True))
            self.assertEqual([p['id'] for p in result['projects']], [self.proj.id])
            self.assertEqual({c.args[0].id for c in stats.call_args_list}, {self.proj.id})

    def test_auto_fill_cleans_old_black_souls_title_and_respects_manual_confirmation(self):
        title = 'BLACK SOULS II 简体中文版--更多游戏，欢…'
        self.proj.save_meta(title_zh=title, title_zh_kind='local', title_zh_source='game_files')
        self.assertEqual(self.request('/api/library/auto-fill-covers', {})['result']['titles_fixed'], 1)
        self.assertEqual(self.proj.meta['title_zh'], '')
        self.proj.save_meta(title_zh=title, title_zh_confirmed=True)
        self.assertEqual(self.request('/api/library/auto-fill-covers', {})['result']['titles_fixed'], 0)
        self.assertEqual(self.proj.meta['title_zh'], title)

    def request(self, path, payload=None, status=200):
        headers = {"X-NT-Token": app.API_TOKEN, "Content-Type": "application/json"}
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)) as conn:
            if payload is None:
                conn.request("GET", path, headers=headers)
            else:
                conn.request("POST", path, json.dumps(payload), headers)
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data)
            return data

    def replay_dlsite(self, image):
        # RJ01055128 product.json 公开字段摘录。主图 URL 改为当前隔离服务器。
        def product_json(url, *, timeout):
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["workno"], [_DLSITE_CODE])
            name = _DLSITE_NAMES[query.get("locale", [""])[0]]
            return [{"workno": _DLSITE_CODE, "work_name": name, "image_main": {"url": self.url + image}}]

        source_circuit.reset("dlsite")
        self.enterContext(patch.object(metadata_scraper, "_DLSITE_GEO_BLOCKED_UNTIL", 0.0))
        self.enterContext(patch.object(metadata_scraper, "_http_get_json", side_effect=product_json))

    def apply(self, **candidate):
        data = self.request(_BATCH + "/apply", {"items": [{"project_id": self.proj.id, "candidate": candidate}]})
        self.assertEqual(data["result"]["updated"], 1, data)
        return data["result"]["batch_id"]

    def undo(self, batch_id):
        return self.request(_BATCH + "/undo", {"batch_id": batch_id})["result"]

    def test_legacy_http_task_manual_clear_during_download_survives_undo_and_refill(self):
        self.proj.save_meta(confirmed_store_ids={'dlsite': _DLSITE_CODE})
        self.replay_dlsite("/slow.jpg")
        task_id = self.request(_BATCH, {"sources": ["dlsite"]})["task_id"]
        self.assertTrue(self.started.wait(4))
        self.assertEqual(self.proj.meta["title_zh_kind"], "official")
        self.assertIn("退货兔子4", self.proj.meta["title_zh"])
        self.request("/api/projects/rabbit/update-meta", {"title_zh": "", "search_title_zh": "手工检索"})
        self.release.set()
        for _ in range(100):
            task = self.request(f"/api/tasks/{task_id}")
            if task["status"] in ("done", "error"):
                break
            time.sleep(0.02)
        self.assertEqual(task["status"], "done", task)
        published = Path(self.proj.cover_path())
        self.assertEqual(published.read_bytes(), self.picture)
        self.assertEqual(self.undo(task["result"]["batch_id"])["restored"], 1)
        self.assertFalse(published.exists())
        self.assertEqual(self.icon.read_bytes(), self.icon_bytes)
        self.assertEqual(self.proj.meta["cover_source"], "icon")
        apply_safe_meta_patch(self.proj, {"title_zh": "退货兔子4"})
        self.assertEqual(self.proj.meta["title_zh"], "")
        self.assertEqual(self.proj.meta["title_zh_kind"], "manual")
        self.assertEqual(self.proj.meta["title_zh_source"], "manual")
        self.assertEqual(self.proj.meta["search_title_zh"], "手工检索")

    def test_legacy_after_snapshot_containing_manual_clear(self):
        batch_id = self.apply(title_zh="退货兔子4", cover_url=self.url + "/main.jpg", source="dlsite")
        self.request("/api/projects/rabbit/update-meta", {"title_zh": ""})
        path = Path(batch_scrape_history._history_dir()) / f"{batch_id}.json"
        history = common.load_json(path)
        record = history["records"][0]
        del record["applied_at_ns"]
        record["after"] = batch_scrape_history._snapshot_project_meta(self.proj.meta)
        common.save_json(str(path), history)
        self.assertTrue(self.undo(batch_id)["ok"])
        self.assertEqual(self.proj.meta["title_zh_kind"], "manual")
        self.assertEqual(self.proj.meta["title_zh_source"], "manual")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.icon_bytes)

    def test_late_gallery_download_cannot_overwrite_paste(self):
        pending = self.pool.submit(self.request, self.media, {"cover_url": self.url + "/slow.jpg"}, 400)
        self.assertTrue(self.started.wait(3))
        self.request(self.media, {"data_b64": base64.b64encode(self.icon_bytes).decode()})
        newer = self.proj.meta
        self.release.set()
        self.assertIn("封面已更改", pending.result()["error"])
        self.assertEqual(self.proj.meta, newer)
        self.assertEqual(newer["cover_source"], "manual")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.icon_bytes)
        self.assertEqual(list(Path(self.proj.dir).glob("cover.*")), [Path(self.proj.cover_path())])

    def test_newer_gallery_request_wins_even_when_first_response_arrives_first(self):
        first = self.pool.submit(self.request, self.media, {"cover_url": self.url + "/slow.jpg"}, 400)
        self.assertTrue(self.started.wait(3))
        second = self.pool.submit(self.request, self.media, {"cover_url": self.url + "/second.jpg"})
        self.assertTrue(self.second_started.wait(3))
        self.release.set()
        self.assertIn("封面已更改", first.result()["error"])
        self.second_release.set()
        second_name = second.result()["result"]["cover"]
        self.assertEqual(self.proj.meta["cover"], second_name)
        self.assertEqual(self.proj.meta["cover_url_remote"], self.url + "/second.jpg")

    def test_missing_manual_recovers_online_but_reappearing_file_is_protected(self):
        self.proj.save_meta(cover_source="manual", cover_is_icon=False)
        self.icon.unlink()
        self.assertEqual(cover_upgrade_flags(self.proj), (True, False, True))
        slow = self.pool.submit(metadata_scraper.download_cover_to_project, self.proj, self.url + "/slow.jpg",
                                cover_source="steam")
        self.assertTrue(self.started.wait(3))
        self.icon.write_bytes(self.icon_bytes)
        self.release.set()
        with self.assertRaisesRegex(ValueError, "手动封面"):
            slow.result()
        self.assertEqual(self.icon.read_bytes(), self.icon_bytes)
        self.icon.unlink()
        self.replay_dlsite("/main.jpg")
        self.assertEqual(upgrade_jp_covers_from_dlsite([self.proj])["upgraded"], 0)
        self.proj.save_meta(confirmed_store_ids={'dlsite': _DLSITE_CODE})
        self.assertEqual(upgrade_jp_covers_from_dlsite([self.proj], force=True)["upgraded"], 1)
        self.assertEqual(self.proj.meta["cover_source"], "dlsite")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.picture)
        self.assertEqual(cover_upgrade_flags(self.proj), (False, False, False))

    def test_sample_only_falls_back_to_icon_and_manual_choice_remains_available(self):
        self.icon.unlink()
        (self.game / "icon.png").write_bytes(self.icon_bytes)
        for name in ("sample.jpg", "preview.jpg", "RJ318008_img_smp1.jpg", "TITLE_PREVIEW.jpg", "cover_screenshot.jpg"):
            with self.subTest(name=name):
                (self.game / name).write_bytes(self.picture)
                self.assertFalse(cover_extractor.find_plain_cover_image(str(self.game), "generic", include_icons=False))
        self.assertEqual(self.request("/api/library/auto-fill-covers", {})["result"]["filled"], 1)
        self.assertEqual(self.proj.meta["cover_source"], "icon")
        self.assertTrue(self.proj.meta["cover_is_icon"])
        self.request(self.media, {"path": str(self.game / "sample.jpg")})
        self.assertEqual(self.proj.meta["cover_source"], "manual")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.picture)

    def test_real_charlies_trial_menu_recovers_missing_manual_via_library(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        sample = root / "renpy8-charlies-trial"
        if not sample.is_dir():
            self.skipTest("需要 TheCharliesTrial 样本")
        menu = next(sample.glob("**/game/gui/main_menu.png"))
        self.proj.save_meta(cover_source="manual", cover_is_icon=False, engine="renpy")
        self.icon.unlink()
        shutil.copyfile(menu, self.game / "cover_sample.png")
        self.assertEqual(self.request("/api/library/auto-fill-covers", {})["result"]["filled"], 0)
        self.assertEqual(self.proj.meta["cover_source"], "manual")
        gui = self.game / "game/gui"
        gui.mkdir(parents=True)
        shutil.copyfile(menu, gui / "main_menu.png")
        self.assertEqual(self.request("/api/library/auto-fill-covers", {})["result"]["filled"], 1)
        self.assertEqual(self.proj.meta["cover_source"], "local")
        self.assertFalse(self.proj.meta["cover_is_icon"])
        with Image.open(self.proj.cover_path()) as image:
            image.load()
            self.assertEqual(image.size, (1200, 675))

    def test_out_of_order_alias_batches_can_retry_without_partial_undo(self):
        original = self.proj.meta["aliases"]
        a = self.apply(title_zh="退货兔子4", aliases=["甲"])
        pending = self.pool.submit(self.apply, aliases=["乙"], cover_url=self.url + "/slow.jpg")
        self.assertTrue(self.started.wait(3))
        self.assertFalse(self.undo(a)["ok"])
        self.assertEqual(self.proj.meta["title_zh"], "退货兔子4")
        self.release.set()
        b = pending.result()
        current = self.proj.meta
        self.assertEqual(current["aliases"], original + ["甲", "乙"])
        refused = self.undo(a)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["restored"], 0)
        self.assertEqual(self.proj.meta, current)
        history = self.request(_BATCH + "/history")["history"]
        self.assertEqual([row["batch_id"] for row in history if not row["undone"]], [b, a])
        self.assertEqual(self.undo("")["batch_id"], b)
        self.assertEqual(self.proj.meta["aliases"], original + ["甲"])
        self.assertTrue(self.undo(a)["ok"])
        self.assertEqual(self.proj.meta["aliases"], original)
        self.assertEqual(self.proj.meta["title_zh"], "")

    def test_alias_only_followup_in_same_second_is_undone_first(self):
        with patch.object(time, "time_ns", side_effect=[1890000000000000001, 1890000000000000002]):
            a = self.apply(title_zh="退货兔子4", aliases=["甲"])
            b = self.apply(aliases=["乙"])
        self.assertFalse(self.undo(a)["ok"])
        self.assertEqual(self.proj.meta["title_zh"], "退货兔子4")
        self.assertEqual(self.undo("")["batch_id"], b)
        self.assertEqual(self.proj.meta["aliases"], ["甲"])
        self.assertTrue(self.undo(a)["ok"])
        self.assertEqual(self.proj.meta["aliases"], [])

    def test_old_history_without_after_retry_after_replacing_missing_icon(self):
        batch_id = self.apply(cover_url=self.url + "/main.jpg", source="dlsite")
        published = Path(self.proj.cover_path())
        path = Path(batch_scrape_history._history_dir()) / f"{batch_id}.json"
        history = common.load_json(path)
        del history["records"][0]["after"]
        del history["created_at_ns"]
        common.save_json(str(path), history)
        self.icon.unlink()
        result = self.undo(batch_id)
        self.assertFalse(result["ok"])
        self.assertEqual(result["restored"], 0)
        self.assertFalse(common.load_json(path)["undone"])
        self.assertEqual(Path(self.proj.cover_path()), published)
        self.assertEqual(published.read_bytes(), self.picture)
        self.icon.write_bytes(self.icon_bytes)
        self.assertEqual(self.undo(batch_id)["restored"], 1)
        self.assertTrue(common.load_json(path)["undone"])
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.icon_bytes)
        self.assertFalse(published.exists())

    def test_partial_project_failure_retries_only_pending_records(self):
        other = project.Project("other")
        other.save_meta(name="HOME")
        data = self.request(_BATCH + "/apply", {"items": [
            {"project_id": self.proj.id, "candidate": {"title_zh": "退货兔子4", "cover_url": self.url + "/main.jpg"}},
            {"project_id": other.id, "candidate": {"aliases": ["首页"]}},
        ]})["result"]
        self.assertEqual(data["updated"], 2)
        self.icon.unlink()
        result = self.undo(data["batch_id"])
        self.assertEqual(result["restored"], 1)
        self.assertFalse(result["ok"])
        self.assertEqual(self.proj.meta["title_zh"], "退货兔子4")
        self.assertEqual(other.meta["aliases"], [])
        other.save_meta(aliases=["首页"])
        self.icon.write_bytes(self.icon_bytes)
        result = self.undo(data["batch_id"])
        self.assertEqual(result["restored"], 1)
        self.assertTrue(result["ok"])
        self.assertEqual(self.proj.meta["title_zh"], "")
        self.assertEqual(other.meta["aliases"], ["首页"])

    def test_undo_dual_ids_preserves_later_search_and_unrelated_store_id(self):
        # #43 项目快照的两个编号。直接保存跨版本批次，回放主分支新增字段。
        before = self.proj.save_meta(rj_code="", original_title="洗脳学園 ~呪人の壺~", steam_app_id="", external_ids={})
        ids = {"steam": "3773380", "dlsite": "RJ318008"}
        changes = {"steam_app_id": ids["steam"], "rj_code": ids["dlsite"], "external_ids": ids}
        self.proj.save_meta(**changes)
        record = batch_scrape_history._batch_record(self.proj, before, changes, "", time.time_ns(), True)
        batch_id = batch_scrape_history._save_batch_history([record])
        self.proj.save_meta(external_ids={**ids, "vndb": "v123"})
        self.request("/api/projects/rabbit/update-meta", {"search_title_zh": "手工检索"})
        self.assertTrue(batch_scrape.undo_batch_scrape(batch_id)["ok"])
        self.assertEqual(self.proj.meta["steam_app_id"], "")
        self.assertEqual(self.proj.meta["rj_code"], "")
        self.assertEqual(self.proj.meta["external_ids"], {"vndb": "v123"})
        self.assertEqual(self.proj.meta["search_title_zh"], "手工检索")
