"""Batch trash operations through the real HTTP server and isolated data roots."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import unittest
from unittest import mock

from adapters import get_adapter
from core.common import load_json, save_json
from core.library import project, project_purge
from core.library.batch_scrape_history import _save_batch_history
from core.library.catalog import get_default_catalog
from core.library.collections import list_smart_collections, save_custom_collection
from core.library.packaging import export_ntpack
from core.library.project_cache import get_cache_lock
from core.library.project_lifecycle import ProjectConflict, trash_revision
from core.storage_paths import get_batch_scrape_history_dir, get_catalog_db_path, get_saves_dir, get_settings_path
from core.translation.task_queue import DEFAULT_TASK_QUEUE
from server import app, settings_store, tasks
import test_project_trash


class TrashBatchTests(unittest.TestCase):
    request = test_project_trash.ProjectTrashTests.request
    game = test_project_trash.ProjectTrashTests.game

    def setUp(self):
        self.save_settings = app._save_settings
        test_project_trash.ProjectTrashTests.setUp(self)
        self.enterContext(mock.patch.object(app, "SETTINGS_PATH", get_settings_path(project.PROJECTS_DIR)))

    def trash(self, p):
        self.request("POST", f"projects/{p.id}/delete")
        return {"project_id": p.id, "trash_revision": trash_revision(p.meta)}

    def purge(self, *items, confirmed=True, expected=200):
        return self.request("POST", "projects/trash/permanent-delete", {
            "items": list(items), "confirm_permanent_delete": confirmed,
        }, expected=expected)

    def restore(self, *items):
        return self.request("POST", "projects/trash/batch-restore", {"items": list(items)})

    def test_batch_validation_and_auth_leave_trash_unchanged(self):
        p = project.open_or_create_project(str(self.game("Validation")), "generic")
        item = self.trash(p)
        self.request("POST", "projects/trash/permanent-delete", {
            "items": [item], "confirm_permanent_delete": True,
        }, expected=401, auth=False)
        self.purge(item, confirmed="true", expected=400)
        self.purge(item, confirmed=1, expected=400)
        self.purge(*([item] * 101), expected=400)
        self.purge(expected=400)
        self.assertEqual(self.request("GET", "projects/trash")["projects"][0]["trash_revision"], item["trash_revision"])
        report = self.purge(None, item, item, {"project_id": p.id})
        self.assertEqual((report["succeeded"], report["failed"]), (1, 3))
        self.assertEqual([(r["project_id"], r.get("code")) for r in report["results"]], [
            ("", "trash_invalid_record"), (p.id, None), (p.id, "trash_duplicate_item"), (p.id, "trash_invalid_record"),
        ])

    def test_settings_post_and_purge_preserve_steamgriddb_secret(self):
        p = project.open_or_create_project(str(self.game("Last Project")), "generic")
        with mock.patch.object(app, "_save_settings", self.save_settings):
            response = self.request("POST", "settings", {"last_project_id": p.id, "steamgriddb_api_key": "fixture-key"})
        self.assertEqual(response["settings"]["steamgriddb_api_key"], "****")
        raw = {**load_json(app.SETTINGS_PATH), "unknown_extension": {"enabled": True}}
        save_json(app.SETTINGS_PATH, raw)
        self.assertTrue(self.purge(self.trash(p))["results"][0]["ok"])
        self.assertEqual(load_json(app.SETTINGS_PATH), {key: value for key, value in raw.items() if key != "last_project_id"})
        self.assertEqual(self.request("GET", "settings")["settings"]["steamgriddb_api_key"], "****")

    def test_higher_version_trash_record_is_never_written(self):
        p = project.open_or_create_project(str(self.game("Future Project")), "generic")
        item = self.trash(p)
        path = Path(p.meta_path)
        save_json(path, {**p.meta, "schema_version": 999})
        before = path.read_bytes()
        for report in (self.restore(item), self.purge(item)):
            result = report["results"][0]
            self.assertEqual((result["ok"], result["code"], result["retryable"]),
                             (False, "trash_unsupported_version", False))
        self.assertEqual(path.read_bytes(), before)

    def test_settings_post_waits_for_purge_to_release_backup_dir(self):
        p = project.open_or_create_project(str(self.game("Backup Settings")), "generic")
        item = self.trash(p)
        old_vault = str(self.root / "old-vault")
        new_vault = str(self.root / "new-vault")
        save_json(app.SETTINGS_PATH, {"save_backup_dir": old_vault, "steamgriddb_api_key": "fixture-key"})
        purge_entered = threading.Event()
        settings_entered = threading.Event()
        finish_purge = threading.Event()
        remove_files = project_purge._remove_project_files

        def block_purge(*args):
            purge_entered.set()
            if not finish_purge.wait(5):
                raise AssertionError("purge was not released")
            return remove_files(*args)

        def save_settings(patch):
            lock = settings_store._SETTINGS_WRITE_LOCK
            if lock.acquire(blocking=False):
                lock.release()
                raise AssertionError("purge did not hold the settings lock")
            settings_entered.set()
            return self.save_settings(patch)

        with (
            mock.patch.object(project_purge, "_remove_project_files", side_effect=block_purge),
            mock.patch.object(app, "_save_settings", side_effect=save_settings),
            ThreadPoolExecutor(2) as work,
        ):
            purge = work.submit(self.purge, item)
            try:
                self.assertTrue(purge_entered.wait(5))
                settings = work.submit(self.request, "POST", "settings", {"save_backup_dir": new_vault})
                self.assertTrue(settings_entered.wait(5))
                self.assertFalse(settings.done())
                self.assertEqual(load_json(app.SETTINGS_PATH)["save_backup_dir"], old_vault)
            finally:
                finish_purge.set()
            self.assertTrue(purge.result()["results"][0]["ok"])
            self.assertEqual(settings.result()["settings"]["save_backup_dir"], new_vault)
        self.assertEqual(load_json(app.SETTINGS_PATH)["steamgriddb_api_key"], "fixture-key")

    def test_restore_competing_with_purge_cannot_restore_partial_project(self):
        p = project.open_or_create_project(str(self.game("Concurrent Project")), "generic")
        p.update_cache({"Hello": "你好"})
        item = self.trash(p)
        purge_entered = threading.Event()
        restore_entered = threading.Event()
        finish_purge = threading.Event()

        def block_purge(*args, **kwargs):
            purge_entered.set()
            if not finish_purge.wait(5):
                raise AssertionError("purge was not released")
            raise PermissionError("project files locked")

        def restore_lock(pid):
            restore_entered.set()
            return get_cache_lock(pid)

        with (
            mock.patch("core.library.project_purge._remove_project_files", side_effect=block_purge),
            mock.patch("server.routes_trash.get_cache_lock", side_effect=restore_lock),
            ThreadPoolExecutor(2) as work,
        ):
            purge = work.submit(self.purge, item)
            try:
                self.assertTrue(purge_entered.wait(5))
                restore = work.submit(self.restore, item)
                self.assertTrue(restore_entered.wait(5))
                self.assertFalse(restore.done())
            finally:
                finish_purge.set()
            self.assertEqual(purge.result()["results"][0]["code"], "trash_io_error")
            self.assertEqual(restore.result()["results"][0]["code"], "purge_in_progress")
        self.assertTrue(self.purge(item)["results"][0]["ok"])

    def test_running_task_blocks_purge_and_only_project_task_history_is_removed(self):
        p = project.open_or_create_project(str(self.game("Task Project")), "generic")
        item = self.trash(p)
        pid = p.id.upper() if sys.platform == "win32" else p.id
        rows = {"project-task": {"project_id": pid, "status": "running"},
                "other-task": {"project_id": "other", "status": "completed"}}
        with mock.patch.object(tasks, "TASKS", rows):
            self.assertEqual(self.purge(item)["results"][0]["code"], "project_busy")
            self.assertFalse(p.meta.get("purge_started"))
            rows["project-task"]["status"] = "completed"
            self.assertTrue(self.purge(item)["results"][0]["ok"])
            self.assertEqual(list(rows), ["other-task"])

    def test_mixed_restore_and_conflict_retry(self):
        ready = project.open_or_create_project(str(self.game("Orchard Town")), "generic")
        base = project.open_or_create_project(str(self.game("Lake Village v1.0")), "generic")
        similar = project.open_or_create_project(str(self.game("Lake Village v2.0")), "generic")
        base.save_meta(steam_app_id="2300")
        similar.save_meta(steam_app_id="2300")
        ready_item, similar_item = self.trash(ready), self.trash(similar)
        report = self.restore(ready_item, similar_item, {"project_id": "../bad", "trash_revision": "0"})
        self.assertEqual((report["succeeded"], report["failed"]), (1, 2))
        self.assertEqual(report["results"][0]["project"]["id"], ready.id)
        self.assertEqual(report["results"][1]["code"], "restore_similar_conflict")
        self.assertTrue(report["results"][1]["retryable"])
        self.assertEqual(report["results"][1]["conflicting_projects"][0]["id"], base.id)
        self.assertFalse(report["results"][2]["retryable"])
        self.assertTrue(self.restore({**similar_item, "confirm_similar": True})["results"][0]["ok"])
        new_item = self.trash(similar)
        self.assertNotEqual(new_item["trash_revision"], similar_item["trash_revision"])
        self.assertEqual(self.purge(similar_item)["results"][0]["code"], "trash_record_changed")
        self.assertTrue(Path(similar.dir).is_dir())

    def test_real_sample_purge_preserves_external_files_and_unrelated_references(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        archive = next((root / "renpy-butterfly-soup").glob("**/game/archive.rpa"), None)
        if archive is None:
            self.skipTest("需要 Butterfly Soup 2.20 样本")
        game = self.root / "ButterflySoup-2.20-pc"
        copied = game / "game" / "archive.rpa"
        copied.parent.mkdir(parents=True)
        shutil.copyfile(archive, copied)
        with copied.open("rb") as stream:
            before = hashlib.file_digest(stream, "sha256").hexdigest()
        p = project.open_or_create_project(str(game), "renpy")
        get_adapter("renpy").extract(p, str(game))
        from tests.extraction_counts import current_count
        self.assertEqual(p.stats()["total_unique"], current_count('renpy-butterfly-soup', 5202))
        p.update_cache({"Yes": "是"}, source="manual", status="locked")
        p.save_meta(title_zh="蝴蝶汤", title_zh_kind="manual", favorite=True, play_seconds=600)
        (Path(p.dir) / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\ncover")
        p.save_meta(cover="cover.png")
        alternate = self.root / "Elsewhere.ntpack"
        export_ntpack(p, out_path=str(alternate))
        other = project.open_or_create_project(str(self.game("Other Project")), "generic")
        vault = Path(get_saves_dir(project.PROJECTS_DIR)) / p.id / "saved.zip"
        vault.parent.mkdir(parents=True)
        vault.write_bytes(b"external save backup")
        names = get_default_catalog()
        names.record_from_project(p)
        self.assertGreater(names.count(), 0)
        catalog = Path(get_catalog_db_path(project.PROJECTS_DIR))
        retained = {path: path.read_bytes() for path in (alternate, catalog, vault)}
        settings = get_settings_path(project.PROJECTS_DIR)
        save_json(settings, {"last_project_id": p.id, "unrelated": "retain", "steamgriddb_api_key": "test-setting"})
        for pid in (p.id, other.id):
            DEFAULT_TASK_QUEUE.enqueue(project_id=pid, action="translate", title="Test")
        collection = save_custom_collection("One project", {"project_ids": [p.id]})
        batch = _save_batch_history([{"project_id": p.id}, {"project_id": other.id}])
        history = Path(get_batch_scrape_history_dir(project.PROJECTS_DIR)) / (batch + ".json")
        app.LIVE_RECENT[p.id] = [{"src": "Yes"}]
        self.addCleanup(app.LIVE_RECENT.pop, p.id, None)
        item = self.trash(p)
        self.purge(item, confirmed=False, expected=400)
        self.assertTrue(alternate.exists())
        report = self.purge(item, {"project_id": other.id, "trash_revision": item["trash_revision"]})
        self.assertEqual((report["succeeded"], report["failed"]), (1, 1))
        self.assertFalse(Path(p.dir).exists())
        self.assertTrue(Path(other.dir).exists())
        self.assertEqual([x["project_id"] for x in DEFAULT_TASK_QUEUE.list_items()], [other.id])
        self.assertEqual(load_json(history)["records"], [{"project_id": other.id}])
        self.assertEqual(load_json(settings), {"unrelated": "retain", "steamgriddb_api_key": "test-setting"})
        self.assertNotIn(p.id, app.LIVE_RECENT)
        rules = next(c for c in list_smart_collections([other.stats()]) if c["id"] == collection["id"])
        self.assertEqual(rules["project_ids"], [])
        self.assertEqual(retained, {path: path.read_bytes() for path in retained})
        with copied.open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), before)
        self.request("GET", f"runtime/dict?project_id={p.id}", expected=409)
        self.assertFalse(Path(p.dir).exists())
        reopened = project.open_or_create_project(str(game), "renpy")
        self.assertEqual(reopened.id, p.id)
        with self.assertRaises(ProjectConflict):
            p.save_meta(note="late stale write")

    def test_interrupted_purge_can_retry_but_cannot_restore_partial_record(self):
        p = project.open_or_create_project(str(self.game("A Game")), "generic")
        p.update_cache({"Hello": "你好"})
        item = self.trash(p)
        actual_unlink = Path.unlink

        def block_cache(path, *args, **kwargs):
            if path.name == "cache.db":
                raise PermissionError("locked")
            return actual_unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", block_cache):
            result = self.purge(item)["results"][0]
        self.assertEqual((result["code"], result["purge_started"], result["retryable"]), ("trash_io_error", True, True))
        self.assertEqual(self.restore(item)["results"][0]["code"], "purge_in_progress")
        self.assertTrue(self.request("GET", "projects/trash")["projects"][0]["purge_started"])
        self.assertTrue(self.purge(item)["results"][0]["ok"])

    def test_project_directory_removal_failure_preserves_trash_revision(self):
        p = project.open_or_create_project(str(self.game("Locked Directory")), "generic")
        item = self.trash(p)
        directory = Path(p.dir)
        actual_rmdir = Path.rmdir

        def block_project_directory(path):
            if path == directory:
                raise PermissionError("project directory locked")
            return actual_rmdir(path)

        with mock.patch.object(Path, "rmdir", block_project_directory):
            result = self.purge(item)["results"][0]
        self.assertEqual((result["code"], result["purge_started"]), ("trash_io_error", True))
        record = self.request("GET", "projects/trash")["projects"][0]
        self.assertEqual(record["trash_revision"], item["trash_revision"])
        self.assertTrue(record["purge_started"])
        self.assertTrue(self.purge(item)["results"][0]["ok"])

    def test_batch_exact_conflict_does_not_overwrite_then_recovers(self):
        game = self.game("Path Conflict")
        p = project.open_or_create_project(str(game), "generic")
        old = project.Project("legacy_duplicate")
        old.save_meta(name="Legacy", game_dir=str(game), engine="generic", note="keep this note")
        item = self.trash(p)
        conflict = self.restore({**item, "confirm_similar": True})["results"][0]
        self.assertEqual((conflict["code"], conflict["conflicting_project_id"]), ("restore_path_conflict", old.id))
        self.assertEqual(old.meta["note"], "keep this note")
        self.assertTrue(self.purge(self.trash(old))["results"][0]["ok"])
        self.assertTrue(self.restore(item)["results"][0]["ok"])

    def test_protected_installation_and_unknown_saved_export(self):
        p = project.open_or_create_project(str(self.game("Outer Game")), "generic")
        inside = Path(p.dir) / "nested_game"
        inside.mkdir()
        (inside / "Game.exe").write_bytes(b"MZ")
        p.add_or_update_installation(str(inside), activate=False)
        item = self.trash(p)
        self.assertEqual(self.purge(item)["results"][0]["code"], "purge_protected_path")
        self.assertEqual((inside / "Game.exe").read_bytes(), b"MZ")
        q = project.open_or_create_project(str(self.game("Elsewhere")), "generic")
        q.update_cache({"Hello": "你好"})
        exported = Path(q.dir) / f"{q.id}.ntpack"
        export_ntpack(q, out_path=exported)
        item = self.trash(q)
        self.assertEqual(self.purge(item)["results"][0]["code"], "purge_unowned_file")
        saved = exported.read_bytes()
        target = self.root / exported.name
        exported.replace(target)
        self.assertTrue(self.purge(item)["results"][0]["ok"])
        self.assertEqual(target.read_bytes(), saved)

    def test_preserves_user_editable_review_csv_until_moved_outside_project(self):
        p = project.open_or_create_project(str(self.game("CSV Review")), "generic")
        p.update_cache({"Hello": "你好"})
        save_json(p.qa_path, {"issues": [{"src": "Hello", "dst": "你好"}]})
        response = self.request("POST", f"projects/{p.id}/export-csv", {})
        self.assertEqual(response["result"]["rows"], 1)
        exported = Path(response["result"]["csv"])
        self.assertEqual(exported, Path(p.dir) / "review.csv")
        edited = exported.read_text(encoding="utf-8-sig").replace("你好", "您好")
        exported.write_text(edited, encoding="utf-8-sig")
        item = self.trash(p)
        result = self.purge(item)["results"][0]
        self.assertEqual((result["code"], result["retryable"]), ("purge_unowned_file", True))
        self.assertFalse(self.request("GET", "projects/trash")["projects"][0]["purge_started"])
        self.assertEqual(exported.read_text(encoding="utf-8-sig"), edited)
        target = exported.replace(self.root / exported.name)
        self.assertTrue(self.purge(item)["results"][0]["ok"])
        self.assertEqual(target.read_text(encoding="utf-8-sig"), edited)

    @unittest.skipUnless(sys.platform == "win32", "需要 Windows 短路径")
    def test_short_parent_name_allows_restore_and_purge(self):
        import ctypes

        parent = self.root / "Long Runner Profile"
        parent.mkdir()
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(parent), buffer, len(buffer))
        self.assertTrue(0 < length < len(buffer))
        short = Path(buffer.value)
        if short.name == parent.name:
            self.skipTest("卷未启用 8.3 短文件名")
        root = str(short / "projects")
        with mock.patch.object(project, "PROJECTS_DIR", root), mock.patch("core.common.PROJECTS_DIR", root):
            p = project.open_or_create_project(str(self.game("Short Path")), "generic")
            self.assertEqual(str(project_purge.checked_path(Path(root) / p.id)), p.dir)
            self.assertTrue(self.restore(self.trash(p))["results"][0]["ok"])
            self.assertTrue(self.purge(self.trash(p))["results"][0]["ok"])
            self.assertFalse((parent / "projects" / p.id).exists())

    @unittest.skipUnless(sys.platform == "win32", "需要 Windows NTFS 联接点")
    def test_windows_junctions_never_followed_even_to_sibling_projects(self):
        p = project.open_or_create_project(str(self.game("Ordinary Game")), "generic")
        item = self.trash(p)
        directory = Path(p.dir)
        alias = directory.with_name("alias")
        nested = directory / "image_backups"
        target = self.game("Junction Target")
        for link, dest in ((alias, directory), (nested, target)):
            proc = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(dest)], capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.addCleanup(link.rmdir)
        result = self.purge({**item, "project_id": alias.name}, item)
        self.assertEqual([row["code"] for row in result["results"]], ["purge_unsafe_path", "purge_unsafe_path"])
        self.assertTrue((directory / "meta.json").is_file())
        self.assertEqual((target / "Game.exe").read_bytes(), b"MZ")

    def test_rejects_custom_vault_inside_project_and_busy_projects(self):
        p = project.open_or_create_project(str(self.game("Vault Game")), "generic")
        vault = Path(p.dir) / "backup"
        vault.mkdir()
        item = self.trash(p)
        with mock.patch.object(app, "_load_settings", return_value={"save_backup_dir": str(vault)}):
            self.assertEqual(self.purge(item)["results"][0]["code"], "purge_protected_path")
        with mock.patch("server.routes_trash._is_running", return_value=True):
            self.assertEqual(self.purge(item)["results"][0]["code"], "project_busy")
        self.assertTrue(vault.exists())
