"""真实 Tyrano/RGSS 游戏树副本上的存档恢复范围回归。"""
import hashlib
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from core.library.project import Project
from core.library.save_detection import detect_save_dirs
from core.library.save_restore import SaveRestoreError
from core.library.saves import create_backup, preview_restore_backup, restore_backup

SAMPLE_ROOT = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
SAMPLES = (
    (SAMPLE_ROOT / "tyrano-sky-above/The_Sky_Above_portuguese/resources/app",
     "tyrano", "data/scenario/final1.ks", "tyrano/images/system/saveslot.png", "slot1.sav", "slot2.sav"),
    (SAMPLE_ROOT / "rpgvx-witchhouse", "rpgmaker_rgss",
     "Game.ini", "Audio/BGM/Warehouse.ogg", "Save01.rvdata2", "Save02.rvdata2"),
)


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class RealGameRootRestoreScopeTests(unittest.TestCase):
    def test_real_game_copies_allow_merge_and_scoped_replace_only(self):
        for source, engine, script, resource, root_slot, root_extra in SAMPLES:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as temporary:
                if not source.is_dir():
                    self.skipTest(f"真实游戏样本不可用：{source}")
                base = Path(temporary)
                root = base / "game-copy"
                root.mkdir()
                source_files = {}
                for relative, target in ((script, "script.ks" if engine == "tyrano" else "Game.ini"),
                                         (resource, "resource.png" if engine == "tyrano" else "BGM/Warehouse.ogg")):
                    source_file = source / relative
                    source_files[source_file] = hashlib.sha256(source_file.read_bytes()).digest()
                    dest = root / target
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source_file, dest)
                (root / root_slot).write_bytes(b"snapshot root slot")
                project = Project(f"root_scope_{engine}", projects_dir=base / "projects")
                project.save_meta(name=engine, engine=engine, game_dir=str(root))
                vault = str(base / "vault")
                root_snapshot = create_backup(project, vault, save_dir=str(root))
                (root / root_extra).write_bytes(b"current root slot")
                root_before = snapshot(root)

                candidate = next(c for c in detect_save_dirs(project)["candidates"] if c["path"] == str(root))
                self.assertEqual(candidate["file_count"], 2)
                self.assertTrue(candidate["files_only"])
                with self.assertRaisesRegex(ValueError, "仅允许合并还原"):
                    preview_restore_backup(vault, root_snapshot["id"], project, str(root), mode="replace")
                with self.assertRaisesRegex(ValueError, "仅允许合并还原"):
                    restore_backup(vault, root_snapshot["id"], project, str(root), mode="replace",
                                   confirm_replace=True, preview_token="untrusted-old-token")
                self.assertEqual(snapshot(root), root_before)
                merge = preview_restore_backup(vault, root_snapshot["id"], project, str(root), mode="merge")
                self.assertEqual(merge["will_delete"], [])
                restore_backup(vault, root_snapshot["id"], project, str(root), safety_backup=False, mode="merge")
                self.assertEqual(snapshot(root), root_before)

                isolated = root / "userdata"
                isolated.mkdir()
                slot_ext = ".sav" if engine == "tyrano" else ".rvdata2"
                slot_prefix = "slot" if engine == "tyrano" else "Save"
                (isolated / f"{slot_prefix}1{slot_ext}").write_bytes(b"isolated snapshot")
                isolated_vault = str(base / "isolated-vault")
                isolated_snapshot = create_backup(project, isolated_vault, save_dir=str(isolated))
                isolated_slot = isolated / f"{slot_prefix}1{slot_ext}"
                isolated_slot.write_bytes(b"isolated current slot")
                extra = isolated / f"{slot_prefix}2{slot_ext}"
                extra.write_bytes(b"isolated current extra")
                before = snapshot(root)
                preview = preview_restore_backup(isolated_vault, isolated_snapshot["id"], project,
                                                 str(isolated), mode="replace")
                self.assertFalse(preview["files_only"])
                self.assertEqual(preview["will_delete"], [extra.name])

                def fail_after_write(stage, _info):
                    if stage == "file_written":
                        raise OSError("injected mid-write failure")

                with self.assertRaises(SaveRestoreError) as failure:
                    restore_backup(isolated_vault, isolated_snapshot["id"], project, str(isolated),
                                   safety_backup=False, mode="replace", confirm_replace=True,
                                   preview_token=preview["preview_token"], step_hook=fail_after_write)
                self.assertTrue(failure.exception.rolled_back)
                self.assertEqual(snapshot(root), before)
                self.assertEqual(isolated_slot.read_bytes(), b"isolated current slot")

                preview = preview_restore_backup(isolated_vault, isolated_snapshot["id"], project,
                                                 str(isolated), mode="replace")
                result = restore_backup(isolated_vault, isolated_snapshot["id"], project, str(isolated),
                                        safety_backup=False, mode="replace", confirm_replace=True,
                                        preview_token=preview["preview_token"])
                self.assertEqual(result["deleted_paths"], [extra.name])
                self.assertEqual(isolated_slot.read_bytes(), b"isolated snapshot")
                self.assertEqual(snapshot(root)["script.ks" if engine == "tyrano" else "Game.ini"],
                                 root_before["script.ks" if engine == "tyrano" else "Game.ini"])
                self.assertEqual(snapshot(root)["resource.png" if engine == "tyrano" else "BGM/Warehouse.ogg"],
                                 root_before["resource.png" if engine == "tyrano" else "BGM/Warehouse.ogg"])
                self.assertEqual((root / root_extra).read_bytes(), b"current root slot")
                for source_file, digest in source_files.items():
                    self.assertEqual(hashlib.sha256(source_file.read_bytes()).digest(), digest)

    def test_legacy_snapshot_containing_game_files_cannot_merge_into_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "legacy-game"
            root.mkdir()
            (root / "script.ks").write_bytes(b"original script")
            (root / "slot2.sav").write_bytes(b"current slot")
            project = Project("legacy_root", projects_dir=base / "projects")
            project.save_meta(engine="tyrano", game_dir=str(root))
            vault = base / "vault"
            vault.mkdir()
            archive = vault / "legacy.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("files/slot1.sav", b"old slot")
                zf.writestr("files/script.ks", b"legacy game resource")
            before = snapshot(root)
            with self.assertRaisesRegex(ValueError, "仅允许合并还原"):
                restore_backup(str(vault), "legacy", project, str(root), mode="replace", confirm_replace=True)
            with self.assertRaisesRegex(ValueError, "范围外"):
                preview_restore_backup(str(vault), "legacy", project, str(root), mode="merge")
            with self.assertRaisesRegex(ValueError, "仅允许合并还原"):
                preview_restore_backup(str(vault), "legacy", project, str(root), mode="replace")
            self.assertEqual(snapshot(root), before)


if __name__ == "__main__":
    unittest.main()
