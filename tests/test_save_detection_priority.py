"""存档探测优先级与 Unreal/Godot 子项目目录名匹配回归测试。"""
import os
import tempfile
import unittest
from unittest.mock import patch

from core.library.save_detection import detect_save_dirs


class _Proj:
    def __init__(self, meta):
        self.meta = meta


class TestSaveDetectionPriority(unittest.TestCase):
    def test_renpy_appdata_beats_newer_local_mirror(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game_dir")
            appdata = os.path.join(td, "Roaming")
            game_sub = os.path.join(gdir, "game")
            os.makedirs(game_sub, exist_ok=True)
            opt_file = os.path.join(game_sub, "options.rpy")
            with open(opt_file, "w", encoding="utf-8") as f:
                f.write('define config.save_directory = "DemoGame-123456"\n')
            mirror = os.path.join(game_sub, "saves")
            os.makedirs(mirror, exist_ok=True)
            mirror_save = os.path.join(mirror, "1-LT1.save")
            with open(mirror_save, "wb") as f:
                f.write(b"mirror")
            os.utime(mirror_save, (2000000000, 2000000000))

            real_save = os.path.join(appdata, "RenPy", "DemoGame-123456")
            os.makedirs(real_save, exist_ok=True)
            real_save_file = os.path.join(real_save, "1-LT1.save")
            with open(real_save_file, "wb") as f:
                f.write(b"real")
            os.utime(real_save_file, (1700000000, 1700000000))

            proj = _Proj({"game_dir": gdir, "engine": "renpy"})
            with patch.dict(os.environ, {"APPDATA": appdata}):
                res = detect_save_dirs(proj)
            self.assertEqual(os.path.normpath(res["primary"]), os.path.normpath(real_save))

    def test_unreal_subproject_name_matches_localappdata_and_excludes_saved_parent(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "清掃員伝説")
            os.makedirs(os.path.join(gdir, "Cleaner_Densetsu", "Content", "Paks"), exist_ok=True)
            local_app = os.path.join(td, "Local")
            saved_dir = os.path.join(local_app, "Cleaner_Densetsu", "Saved")
            sg_dir = os.path.join(saved_dir, "SaveGames")
            os.makedirs(sg_dir, exist_ok=True)
            cfg_file = os.path.join(saved_dir, "GameUserSettings.ini")
            with open(cfg_file, "w", encoding="utf-8") as f:
                f.write("[cfg]\n")
            os.utime(cfg_file, (2000000000, 2000000000))
            sav_file = os.path.join(sg_dir, "Slot0.sav")
            with open(sav_file, "wb") as f:
                f.write(b"sav")
            os.utime(sav_file, (1700000000, 1700000000))

            proj = _Proj({"game_dir": gdir, "engine": "unreal"})
            with patch.dict(os.environ, {"LOCALAPPDATA": local_app}):
                res = detect_save_dirs(proj)
            self.assertEqual(os.path.normpath(res["primary"]), os.path.normpath(sg_dir))
            sources = {c["source"] for c in res["candidates"]}
            self.assertNotIn("unreal_local_saved", sources)


if __name__ == "__main__":
    unittest.main()
