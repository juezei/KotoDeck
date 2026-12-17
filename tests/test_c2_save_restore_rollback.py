"""C2 存档安全恢复与自动回滚验收测试。"""
from collections import namedtuple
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

import core.library.project as project_mod
from core.library.save_restore import SaveRestoreError
import core.library.saves as saves_mod
from server import app as server_app

_DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


def _snapshot_files(root: Path) -> dict[str, bytes]:
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class C2SaveRestoreRollbackTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.vault = str(self.tmp / "vault")
        self.proj = project_mod.Project("c2_game")
        self.proj.save_meta(name="C2Game", engine="renpy", game_dir=str(self.tmp / "game"))

        # 构造原始存档目录并创建一个合法快照
        self.src_dir = self.tmp / "src_saves"
        self.src_dir.mkdir(parents=True)
        (self.src_dir / "slot1.save").write_bytes(b"SNAP_SLOT_1_DATA")
        (self.src_dir / "sub").mkdir()
        (self.src_dir / "sub" / "slot2.save").write_bytes(b"SNAP_SLOT_2_DATA")
        self.snap = saves_mod.create_backup(self.proj, self.vault, save_dir=str(self.src_dir), note="基线存档")

        # 构造目标当前存档目录（含已有 slot1 与快照外 extra.save）
        self.target_dir = self.tmp / "target_saves"
        self.target_dir.mkdir(parents=True)
        (self.target_dir / "slot1.save").write_bytes(b"CURRENT_SLOT_1_ORIG")
        (self.target_dir / "extra.save").write_bytes(b"CURRENT_EXTRA_ORIG")

    def test_corrupted_archive_leaves_original_saves_intact(self):
        """模拟损坏压缩包（格式损坏与 CRC 损坏）：拒绝恢复且原存档字节级完好可读。"""
        before = _snapshot_files(self.target_dir)

        # 1) 非法/截断 ZIP
        bad_id = "corrupt_zip"
        Path(self.vault, f"{bad_id}.zip").write_bytes(b"PK\x03\x04not_a_valid_zip_payload")
        with self.assertRaises(SaveRestoreError):
            saves_mod.restore_backup(self.vault, bad_id, self.proj, target_dir=str(self.target_dir))
        self.assertEqual(_snapshot_files(self.target_dir), before)

        # 2) CRC 损坏的 ZIP（篡改压缩数据字节）
        crc_id = "crc_broken"
        crc_path = Path(self.vault, f"{crc_id}.zip")
        with zipfile.ZipFile(crc_path, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("nexttrans_save_meta.json", json.dumps({"id": crc_id}))
            zf.writestr("files/slot1.save", b"ORIGINAL_PAYLOAD_123456")
        raw = bytearray(crc_path.read_bytes())
        idx = raw.find(b"ORIGINAL_PAYLOAD_123456")
        self.assertGreater(idx, 0)
        raw[idx] ^= 0xFF
        crc_path.write_bytes(bytes(raw))

        with self.assertRaises(SaveRestoreError) as ctx:
            saves_mod.restore_backup(self.vault, crc_id, self.proj, target_dir=str(self.target_dir))
        self.assertIn("CRC", str(ctx.exception))
        self.assertEqual(_snapshot_files(self.target_dir), before)

    def test_insufficient_disk_space_blocks_restore_before_touching_target(self):
        """模拟磁盘不足：在预检阶段拦截，不创建安全备份也不改动原存档。"""
        before = _snapshot_files(self.target_dir)
        before_snaps = len(saves_mod.list_backups(self.vault))

        with self.assertRaises(SaveRestoreError) as ctx:
            saves_mod.restore_backup(
                self.vault,
                self.snap["id"],
                self.proj,
                target_dir=str(self.target_dir),
                disk_usage_fn=lambda _p: _DiskUsage(total=100 * 1024, used=99 * 1024, free=1024),
            )
        self.assertIn("空间不足", str(ctx.exception))
        self.assertEqual(_snapshot_files(self.target_dir), before)
        self.assertEqual(len(saves_mod.list_backups(self.vault)), before_snaps)

    def test_locked_or_unwritable_target_file_blocks_restore_cleanly(self):
        """模拟目标文件被占用/不可写：在写入前拦截，原存档完好可读。"""
        before = _snapshot_files(self.target_dir)
        target_file = self.target_dir / "slot1.save"
        real_open = open

        def deny_target_rw(path, mode="r", *args, **kwargs):
            if "r+b" in mode and os.path.realpath(str(path)) == os.path.realpath(str(target_file)):
                raise PermissionError("file is locked by another process")
            return real_open(path, mode, *args, **kwargs)

        with patch("builtins.open", side_effect=deny_target_rw):
            with self.assertRaises(SaveRestoreError) as ctx:
                saves_mod.restore_backup(self.vault, self.snap["id"], self.proj, target_dir=str(self.target_dir))
        self.assertIn("被占用", str(ctx.exception))
        self.assertEqual(_snapshot_files(self.target_dir), before)

    def test_midway_failure_rolls_back_and_preserves_traceable_safety_backup(self):
        """模拟中途失败（已写入部分文件后异常）：自动完整回滚，原存档可读且安全备份可追溯。"""
        before = _snapshot_files(self.target_dir)

        def fail_midway(stage, info):
            if stage == "file_written" and info.get("count") == 1:
                raise OSError("simulated disk write failure midway")

        with self.assertRaises(SaveRestoreError) as ctx:
            saves_mod.restore_backup(
                self.vault,
                self.snap["id"],
                self.proj,
                target_dir=str(self.target_dir),
                safety_backup=True,
                step_hook=fail_midway,
            )
        self.assertTrue(ctx.exception.rolled_back)
        self.assertTrue(ctx.exception.safety_backup)
        # 原存档字节级完全还原，且没有残留临时文件或新创建文件
        self.assertEqual(_snapshot_files(self.target_dir), before)
        # 安全备份在 vault 中真实存在且可追溯
        ids = {b["id"] for b in saves_mod.list_backups(self.vault)}
        self.assertIn(ctx.exception.safety_backup, ids)

    def test_merge_default_and_replace_requires_preview_and_confirm_and_is_reversible(self):
        """默认合并语义保留 extra.save；完整替换前列明将删除文件、需确认，且可凭安全备份还原。"""
        # 1) 默认合并还原：保留 extra.save
        res_merge = saves_mod.restore_backup(
            self.vault, self.snap["id"], self.proj, target_dir=str(self.target_dir)
        )
        self.assertEqual(res_merge["mode"], "merge")
        self.assertEqual(res_merge["deleted_files"], 0)
        self.assertTrue(res_merge["verified_staging"])
        self.assertTrue(res_merge["safety_backup"])
        self.assertEqual((self.target_dir / "slot1.save").read_bytes(), b"SNAP_SLOT_1_DATA")
        self.assertEqual((self.target_dir / "extra.save").read_bytes(), b"CURRENT_EXTRA_ORIG")

        # 2) 完整替换预览：列明将删除 extra.save；未确认直接调用拒绝执行
        prev = saves_mod.preview_restore_backup(
            self.vault, self.snap["id"], self.proj, target_dir=str(self.target_dir), mode="replace"
        )
        self.assertTrue(prev["requires_confirm"])
        self.assertEqual(prev["will_delete"], ["extra.save"])
        with self.assertRaises(ValueError):
            saves_mod.restore_backup(
                self.vault, self.snap["id"], self.proj, target_dir=str(self.target_dir), mode="replace"
            )
        self.assertTrue((self.target_dir / "extra.save").exists())

        # 3) 确认完整替换后删除 extra.save，并生成可追溯安全备份
        res_rep = saves_mod.restore_backup(
            self.vault,
            self.snap["id"],
            self.proj,
            target_dir=str(self.target_dir),
            mode="replace",
            confirm_replace=True,
            preview_token=prev["preview_token"],
        )
        self.assertEqual(res_rep["deleted_files"], 1)
        self.assertEqual(res_rep["deleted_paths"], ["extra.save"])
        self.assertFalse((self.target_dir / "extra.save").exists())

        # 4) 使用刚生成的安全备份可完整还原回 extra.save 存在的状态
        undo = saves_mod.preview_restore_backup(
            self.vault, res_rep["safety_backup"], self.proj, str(self.target_dir), mode="replace"
        )
        saves_mod.restore_backup(
            self.vault,
            res_rep["safety_backup"],
            self.proj,
            target_dir=str(self.target_dir),
            mode="replace",
            confirm_replace=True,
            preview_token=undo["preview_token"],
        )
        self.assertEqual((self.target_dir / "extra.save").read_bytes(), b"CURRENT_EXTRA_ORIG")

    def test_case_only_difference_preserves_restored_slot(self):
        slot = self.target_dir / "slot1.save"
        slot.rename(self.target_dir / "Slot1.save")
        args = self.vault, self.snap["id"], self.proj, str(self.target_dir)
        prev = saves_mod.preview_restore_backup(*args, mode="replace")
        if slot.exists():
            self.assertEqual(prev["will_overwrite"], ["Slot1.save"])
            self.assertEqual(prev["will_delete"], ["extra.save"])
        saves_mod.restore_backup(*args, mode="replace", confirm_replace=True, preview_token=prev["preview_token"])
        self.assertEqual(slot.read_bytes(), b"SNAP_SLOT_1_DATA")

    def test_replace_rejects_missing_or_stale_preview(self):
        (self.target_dir / "extra.save").unlink()
        args = self.vault, self.snap["id"], self.proj, str(self.target_dir)
        prev = saves_mod.preview_restore_backup(*args, mode="replace")
        self.assertEqual(prev["will_delete"], [])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            saves_mod.restore_backup(*args, mode="replace", confirm_replace=True)
        (self.target_dir / "autosave").write_bytes(b"late")
        before = _snapshot_files(self.target_dir)
        with self.assertRaisesRegex(ValueError, "重新预览"):
            saves_mod.restore_backup(*args, mode="replace", confirm_replace=True, preview_token=prev["preview_token"])
        self.assertEqual(_snapshot_files(self.target_dir), before)

    def test_replace_rechecks_changes_during_backup(self):
        args = self.vault, self.snap["id"], self.proj, str(self.target_dir)
        prev = saves_mod.preview_restore_backup(*args, mode="replace")

        def change(step, info):
            if step == "safety_backup":
                (self.target_dir / "extra.save").write_bytes(b"new game progress")

        with self.assertRaisesRegex(SaveRestoreError, "重新预览"):
            saves_mod.restore_backup(*args, mode="replace", confirm_replace=True,
                                     preview_token=prev["preview_token"], step_hook=change)
        self.assertEqual((self.target_dir / "extra.save").read_bytes(), b"new game progress")
        self.assertEqual((self.target_dir / "slot1.save").read_bytes(), b"CURRENT_SLOT_1_ORIG")

    def test_http_restore_preview_and_replace_confirm_endpoints(self):
        """验证 HTTP 路由：/api/saves/restore-preview 与 /api/saves/restore。"""
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def req(path, body):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request("POST", path, json.dumps(body), headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        with patch.object(server_app, "_load_settings", return_value={"save_backup_dir": self.vault}):
            st, prev = req("/api/saves/restore-preview", {
                "snap_id": self.snap["id"],
                "target_project_id": self.proj.id,
                "target_dir": str(self.target_dir),
                "mode": "replace",
            })
            self.assertEqual(st, 200)
            self.assertEqual(prev["preview"]["will_delete"], ["extra.save"])

            st_reject, _ = req("/api/saves/restore", {
                "snap_id": self.snap["id"],
                "target_project_id": self.proj.id,
                "target_dir": str(self.target_dir),
                "mode": "replace",
                "confirm_replace": False,
            })
            self.assertEqual(st_reject, 400)

            st_ok, res = req("/api/saves/restore", {
                "snap_id": self.snap["id"],
                "target_project_id": self.proj.id,
                "target_dir": str(self.target_dir),
                "mode": "replace",
                "confirm_replace": True,
                "preview_token": prev["preview"]["preview_token"],
            })
            self.assertEqual(st_ok, 200)
            self.assertEqual(res["result"]["deleted_files"], 1)
            self.assertFalse((self.target_dir / "extra.save").exists())
