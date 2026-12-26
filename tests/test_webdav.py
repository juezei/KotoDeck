"""存档同步和条件删除回归，真实 HTTP 服务见 scripts/verify_webdav.py。"""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from core.library import cloud_snapshots as snapshots
from core.library import saves
from core.library.cloud_storage import DAVError, WebDAVBackend, WebDAVError
from server.routes_projects import handle_project_meta_post
from server.routes_saves import handle_saves_post


def snapshot(snap_id="slot", project="game", source="", **changes):
    meta = {"id": snap_id, "project_id": project, "source_dir": source,
            "file_count": 1, "raw_size": 4, **changes}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(snapshots.META_ENTRY, json.dumps(meta, ensure_ascii=False, indent=2))
        archive.writestr("files/slot.save", b"DATA")
    return buf.getvalue()


class WebDAVTests(unittest.TestCase):
    def setUp(self):
        self.vault = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.remote = {}
        self.backend = Mock(spec=WebDAVBackend)
        self.backend.list_entries.side_effect = self.entries
        self.backend.list_files.side_effect = self.entries
        self.backend.download_bytes.side_effect = lambda name, sub: self.remote[sub, name]
        self.enterContext(patch.object(saves, "make_cloud_backend", return_value=self.backend))

    def entries(self, sub=""):
        files = [{"name": name, "filename": name, "size": len(data), "is_dir": False, "etag": '"v1"'}
                 for (folder, name), data in self.remote.items() if folder == sub]
        if not sub:
            folders = {folder.partition("/")[0] for folder, _ in self.remote if folder}
            files.extend({"name": folder, "is_dir": True} for folder in sorted(folders))
        return files

    def sync(self, direction="both"):
        return saves.sync_cloud(str(self.vault), {}, direction, "game")

    def remove(self):
        return saves.delete_backup(str(self.vault), "slot", cloud_settings={})

    def test_skip_corrupt_files_and_report_partial_progress(self):
        damaged = snapshot("crc").replace(b"DATA", b"FAIL")
        for name, data in [("损坏.zip", b"bad"), ("crc.zip", damaged),
                           ("id.zip", snapshot([])), ("count.zip", snapshot("count", file_count=2))]:
            (self.vault / name).write_bytes(data)
            self.remote["game/saves", "remote-" + name] = data
        (self.vault / "good.zip").write_bytes(snapshot("good"))
        (self.vault / "other.zip").write_bytes(snapshot("other", "other", raw_size=20))
        self.remote["game/saves", "later.zip"] = snapshot("later")
        self.remote["other/saves", "excluded.zip"] = b"bad"
        handler = Mock()
        handle_saves_post(handler, "/api/saves/cloud/sync", {"project_id": "game"},
                          load_settings_fn=lambda: {"save_backup_dir": str(self.vault)})
        status, body = handler._send_json.call_args.args
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["uploaded"], ["game/saves/good.zip"])
        self.assertEqual(body["result"]["downloaded"], ["later.zip"])
        self.assertEqual(body["result"]["local_total"], 2)
        self.assertNotIn("warnings", body)
        warnings = body["result"]["warnings"]
        self.assertEqual(len(warnings), 8)
        for warning in warnings:
            self.assertRegex(warning, r"已跳过.*(本地|云端).*.zip.*请")
        self.assertTrue(any("remote-损坏.zip" in w for w in warnings))
        good = (self.vault / "good.zip").read_bytes()
        self.backend.publish_snapshot.assert_called_once_with(good, "good.zip", "game/saves")
        self.assertEqual((self.vault / "later.zip").read_bytes(), self.remote["game/saves", "later.zip"])
        self.assertFalse(list(self.vault.glob("remote-*")))
        self.assertFalse(list(self.vault.glob(".dav-*")))

    def test_same_name_corruption_or_content_change_stops_before_upload_and_delete(self):
        local = self.vault / "slot.zip"
        (self.vault / "new.zip").write_bytes(snapshot("new"))
        for a, b in [(snapshot(), b"bad"), (b"bad", snapshot()), (snapshot(), snapshot(note="changed")),
                     (snapshot(), snapshot(source="old", note="changed"))]:
            local.write_bytes(a)
            self.remote["game/saves", "slot.zip"] = b
            for action in (self.sync, self.remove):
                with self.assertRaisesRegex(ValueError, "slot.zip"):
                    action()
            self.assertEqual(local.read_bytes(), a)
        self.backend.publish_snapshot.assert_not_called()
        self.backend.delete.assert_not_called()

    def test_existing_directory_blocks_same_name_before_upload(self):
        (self.vault / "slot.zip").mkdir()
        (self.vault / "new.zip").write_bytes(snapshot("new"))
        self.remote["game/saves", "slot.zip"] = snapshot()
        with self.assertRaisesRegex(ValueError, "slot.zip"):
            self.sync("upload")
        self.backend.publish_snapshot.assert_not_called()

    def test_case_only_and_legacy_path_in_either_direction(self):
        original = snapshot(source="legacy/path")
        clean = snapshots.cloud_bytes(original)
        for sub in ("game/saves", ""):
            for a, b in [(original, clean), (clean, original), (clean, clean)]:
                local = self.vault / "slot.zip"
                local.write_bytes(a)
                self.remote = {(sub, "SLOT.ZIP"): b}
                repeat = snapshots.synchronize(self.vault, self.backend, "both", "")
                self.assertFalse(repeat["uploaded"] or repeat["downloaded"])
                self.remove()
                self.backend.delete.assert_called_with("SLOT.ZIP", sub, etag='"v1"')
                self.assertFalse(local.exists())

    def test_ambiguous_names_and_wrong_folders_stop_delete(self):
        local = self.vault / "slot.zip"
        data = snapshot()
        local.write_bytes(data)
        for paths in [[("other/saves", "slot.zip")], [("Game/saves", "SLOT.ZIP")],
                      [("game/saves", "slot.zip"), ("", "SLOT.ZIP")]]:
            self.remote = dict.fromkeys(paths, data)
            with self.assertRaisesRegex(ValueError, "冲突"):
                self.remove()
            self.assertEqual(local.read_bytes(), data)
        self.backend.delete.assert_not_called()

    def test_download_network_size_ownership_and_duplicate_id_fail_closed(self):
        (self.vault / "slot.zip").write_bytes(snapshot())
        key = ("game/saves", "other.zip")
        self.remote[key] = snapshot()
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.sync()
        self.remote[key] = snapshot("other", "wrong")
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.sync()
        self.backend.download_bytes.side_effect = [b"short", WebDAVError("网络中断")]
        with self.assertRaisesRegex(ValueError, "大小不一致"):
            self.sync()
        with self.assertRaisesRegex(WebDAVError, "网络中断"):
            self.sync()
        self.assertEqual([p.name for p in self.vault.iterdir()], ["slot.zip"])

    def test_sync_delete_retains_local_after_network_or_precondition_error(self):
        local = self.vault / "slot.zip"
        data = snapshot()
        local.write_bytes(data)
        self.remote["game/saves", local.name] = data
        for code, reason in [(412, "变更"), (404, "不存在")]:
            self.backend.delete.side_effect = DAVError("DELETE", code)
            with self.assertRaisesRegex(DAVError, f"{reason}.*本地.*重试"):
                self.remove()
            self.assertEqual(local.read_bytes(), data)
        self.assertIn("覆盖", str(DAVError("MOVE", 412)))
        self.assertIn("地址", str(DAVError("GET", 404)))
        self.backend.download_bytes.side_effect = WebDAVError("网络中断")
        with self.assertRaises(WebDAVError):
            self.remove()
        self.assertEqual(local.read_bytes(), data)

    def test_remote_delete_requires_selected_version_and_exact_path(self):
        self.remote = {("game/saves", "slot.zip"): b"first", ("other/saves", "slot.zip"): b"second"}
        path = "game/saves/slot.zip"
        with self.assertRaisesRegex(ValueError, "完整快照路径"):
            snapshots.delete_remote(self.backend, "slot.zip")
        with self.assertRaisesRegex(ValueError, "变更"):
            snapshots.delete_remote(self.backend, path, etag='"old"')
        self.backend.delete.assert_not_called()
        self.assertEqual(snapshots.delete_remote(self.backend, path, etag='"v1"'), {"deleted": path})
        self.backend.delete.assert_called_once_with("slot.zip", "game/saves", etag='"v1"')
        snapshots.delete_remote(self.backend, "slot.zip", "game")
        self.backend.delete.assert_called_with("slot.zip", "game/saves")

    def test_project_cloud_sync_maps_transport_failures_to_400(self):
        handler = Mock()
        with patch("server.routes_projects.sync_project_translation", side_effect=WebDAVError("网络中断")):
            handle_project_meta_post(handler, Mock(), None, "", "cloud-sync", {},
                                     load_settings_fn=dict, save_settings_fn=Mock())
        handler._send_json.assert_called_once_with(400, {"error": "网络中断"})
