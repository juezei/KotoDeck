"""Exercise trash and restoration through the HTTP API with isolated project storage."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from adapters import get_adapter
from core import common
from core.library import project
from core.library.cover_storage import publish_project_cover
from core.library.project_lifecycle import ProjectConflict
from core.library.runtime_sources import record
from core.runtime.process_manager import has_running_installation
from server import app
from server.tasks import get_task, start_bg_task


class ProjectTrashTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        projects = str(self.root / "projects")
        self.enterContext(mock.patch.object(common, "PROJECTS_DIR", projects))
        self.enterContext(mock.patch.object(project, "PROJECTS_DIR", projects))
        self.enterContext(mock.patch.object(app, "_save_settings"))
        self.enterContext(mock.patch("server.project_helpers.ensure_auto_cover"))
        self.server = self.enterContext(http.server.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, *, expected=200, auth=True):
        headers = {"X-NT-Token": app.API_TOKEN} if auth else {}
        data = None if body is None else json.dumps(body).encode()
        url = f"http://127.0.0.1:{self.server.server_port}/api/{path}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            payload = response.read()
            self.assertEqual(response.code, expected, payload)
            return json.loads(payload) if response.headers.get_content_type() == "application/json" else payload

    def game(self, name):
        game = self.root / "games" / name
        game.mkdir(parents=True)
        (game / "Game.exe").write_bytes(b"MZ")
        return game

    def test_real_butterfly_soup_round_trip(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        archive = next((root / "renpy-butterfly-soup").glob("**/game/archive.rpa"), None)
        if archive is None:
            self.skipTest("需要 Butterfly Soup 2.20 样本")
        game = self.root / "ButterflySoup-2.20-pc"
        (game / "game").mkdir(parents=True)
        copied = game / "game" / "archive.rpa"
        shutil.copyfile(archive, copied)
        with copied.open("rb") as stream:
            before = hashlib.file_digest(stream, "sha256").digest()
        p = project.open_or_create_project(str(game), "renpy")
        get_adapter("renpy").extract(p, str(game))
        from tests.extraction_counts import current_count
        self.assertEqual(p.stats()["total_unique"], current_count('renpy-butterfly-soup', 5202))
        p.update_cache({"Yes": "是"}, source="manual", status="locked")
        cover = b"\x89PNG\r\n\x1a\nretained cover"
        (Path(p.dir) / "cover.png").write_bytes(cover)
        p.save_meta(cover="cover.png", cover_source="manual", title_zh="蝴蝶汤", note="keep")
        original_cache, installs = p.load_cache(), p.get_installations()
        base = f"projects/{p.id}"
        deleted = self.request("POST", base + "/delete")["result"]
        self.assertEqual(self.request("POST", base + "/delete")["result"], deleted)
        self.assertFalse(self.request("GET", "projects")["projects"])
        self.request("GET", base + "/cover", expected=409)
        self.request("POST", base + "/update-meta", {"note": "late"}, expected=409)
        self.request("GET", base + "/trash-cover", expected=401, auth=False)
        token = urllib.parse.quote(app.API_TOKEN)
        self.assertEqual(self.request("GET", base + "/trash-cover?token=" + token, auth=False), cover)
        trash = self.request("GET", "projects/trash?q=" + urllib.parse.quote("蝴蝶汤"))["projects"]
        self.assertEqual([(row["id"], row["trashed_at"]) for row in trash], [(p.id, deleted["trashed_at"])])
        restored = self.request("POST", base + "/restore")["project"]
        self.assertEqual((restored["id"], restored["note"], restored["total_unique"]),
                         (p.id, "keep", current_count('renpy-butterfly-soup', 5202)))
        self.assertEqual(self.request("POST", base + "/restore")["project"]["id"], p.id)
        rebuilt = project.Project(p.id)
        self.assertEqual(rebuilt.get_installations(), installs)
        self.assertEqual(rebuilt.load_cache(), original_cache)
        self.assertIn("Yes", rebuilt.get_locked_keys())
        self.assertEqual(self.request("GET", base + "/cover"), cover)
        self.assertFalse(self.request("GET", "projects/trash")["projects"])
        with copied.open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").digest(), before)

    def test_exact_and_similar_installation_paths(self):
        old = self.game("Bright Garden v1.0")
        alternate = self.game("Bright Garden v1.1")
        newer = self.game("Bright Garden v2.0")
        (newer / "game.rgss3a").touch()
        other = project.open_or_create_project(str(self.game("Glass City")), "generic")
        p = project.open_or_create_project(str(old), "generic")
        p.add_or_update_installation(str(alternate), activate=False)
        base = f"projects/{p.id}"
        self.request("POST", base + "/delete")
        scan = self.request("POST", "projects/scan", {"root_dir": str(old.parent)})["games"]
        by_path = {Path(row["game_dir"]): row for row in scan}
        self.assertEqual(by_path[alternate]["status"], "trashed")
        self.assertEqual(by_path[alternate]["matched_project_id"], p.id)
        self.assertEqual(by_path[newer]["trash_match"], "similar")
        identify = self.request("POST", "projects/identify", {"game_dir": str(alternate)})
        self.assertEqual(identify["trash_match"], "exact")
        for extra in ({}, {"force_new": True}, {"attach_to_project_id": other.id}, {"relocate_project_id": other.id}):
            hit = self.request("POST", "projects/open", {"game_dir": str(alternate / "Game.exe"), **extra}, expected=409)
            self.assertEqual((hit["code"], hit["trashed_project_id"]), ("project_in_trash", p.id))
        report = self.request("POST", "library/batch-open", {"items": [
            {"game_dir": str(alternate), "force_new": True}, {"game_dir": str(newer), "force_new": True},
        ]})
        self.assertEqual((report["imported"], report["failed"]), (1, 1))
        self.assertEqual(report["errors"][0]["trashed_project_id"], p.id)
        self.assertEqual(report["trash_hints"][0]["trash_match"], "similar")
        similar = self.request("POST", base + "/restore", expected=409)
        self.assertEqual(similar["code"], "restore_similar_conflict")
        self.assertEqual(self.request("POST", base + "/restore", {"confirm_similar": True})["project"]["id"], p.id)
        self.assertEqual(len(self.request("GET", "projects")["projects"]), 3)

    def test_path_conflict_preserves_both_projects(self):
        game = self.game("Same Path")
        p = project.open_or_create_project(str(game), "generic")
        duplicate = project.Project("legacy_duplicate")
        duplicate.save_meta(engine="generic", name="Legacy duplicate", game_dir=str(game))
        base = f"projects/{p.id}"
        self.request("POST", base + "/delete")
        result = self.request("POST", base + "/restore", {"confirm_similar": True}, expected=409)
        self.assertEqual(result["code"], "restore_path_conflict")
        self.assertEqual(result["conflicting_project_id"], duplicate.id)
        self.assertTrue(p.meta["trashed_at"])
        self.assertEqual(duplicate.meta["game_dir"], str(game))

    def test_running_task_game_and_stale_publications(self):
        p = project.open_or_create_project(str(self.game("Busy Game")), "generic")
        base = f"projects/{p.id}"
        release = threading.Event()
        self.addCleanup(release.set)
        tid = start_bg_task(lambda _cb, _stop: release.wait(5), project_id=p.id, project=p)
        self.assertEqual(self.request("POST", base + "/delete", expected=409)["code"], "project_busy")
        release.set()
        for _ in range(150):
            if get_task(tid)["status"] == "done":
                break
            time.sleep(0.01)
        self.assertEqual(get_task(tid)["status"], "done")
        with mock.patch("server.routes_trash.GAME_PROCESSES.is_running", return_value=True):
            self.assertEqual(self.request("POST", base + "/delete", expected=409)["code"], "project_busy")
        self.request("POST", base + "/delete")
        with self.assertRaises(ProjectConflict):
            start_bg_task(lambda *_: None, project_id=p.id)
        self.request("POST", base + "/restore")
        for late_write in (
            lambda: start_bg_task(lambda *_: None, project_id=p.id, project=p),
            lambda: p.save_meta(note="late"),
            lambda: p.cache_store.replace_all({"late": "stale"}),
            lambda: publish_project_cover(p, b"late", ".png", source="manual"),
            lambda: record(p, ["late"], "runtime_missed", once=True),
        ):
            with self.assertRaises(ProjectConflict) as err:
                late_write()
            self.assertEqual(err.exception.data["code"], "project_lifecycle_changed")
        self.assertFalse((Path(p.dir) / "cover.png").exists())
        self.assertIsNone(project.Project(p.id).get_cached("late"))

    @unittest.skipUnless(sys.platform == "win32", "需要 Windows 进程枚举")
    def test_external_process_requires_matching_executable_path(self):
        other = self.root / Path(sys.executable).name
        self.assertFalse(has_running_installation({"exe_path": str(other)}))
        self.assertTrue(has_running_installation({"installations": [{"exe_path": sys.executable}]}))
