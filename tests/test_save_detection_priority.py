"""存档探测优先级与 Unreal/Godot 子项目目录名匹配回归测试。"""
import os
import struct
import tempfile
import unittest
from unittest.mock import patch

from core.library.save_detection import detect_save_dirs


def _make_godot_pck_v2(path: str, entries_map: dict[str, bytes]) -> None:
    entries = []
    payload = bytearray()
    for rel, data in entries_map.items():
        off = len(payload)
        payload.extend(data)
        entries.append((rel.encode("utf-8"), off, len(data)))
    hdr = bytearray(b"GDPC")
    hdr.extend(struct.pack("<IIII", 2, 4, 2, 0))
    hdr.extend(struct.pack("<I", 0))
    fbase_pos = len(hdr)
    hdr.extend(struct.pack("<Q", 0))
    hdr.extend(b"\x00" * 64)
    hdr.extend(struct.pack("<I", len(entries)))
    for raw_p, off, sz in entries:
        plen = (len(raw_p) + 3) & ~3
        hdr.extend(struct.pack("<I", plen))
        hdr.extend(raw_p.ljust(plen, b"\x00"))
        hdr.extend(struct.pack("<QQ", off, sz))
        hdr.extend(b"\x00" * 16)
        hdr.extend(struct.pack("<I", 0))
    struct.pack_into("<Q", hdr, fbase_pos, len(hdr))
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(payload)


def _make_ecfg_project_binary(app_name: str) -> bytes:
    key = b"application/config/name"
    val_str = app_name.encode("utf-8")
    val_payload = struct.pack("<II", 4, len(val_str)) + val_str
    return b"ECFG" + struct.pack("<I", 1) + struct.pack("<I", len(key)) + key + struct.pack("<I", len(val_payload)) + val_payload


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

    def test_godot_chinese_folder_matches_pck_project_binary_and_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "欲望王国中文版")
            os.makedirs(gdir, exist_ok=True)
            _make_godot_pck_v2(
                os.path.join(gdir, "game.pck"),
                {"res://project.binary": _make_ecfg_project_binary("Kingdom of Desire")},
            )
            appdata = os.path.join(td, "Roaming")
            gd_save = os.path.join(appdata, "Godot", "app_userdata", "Kingdom of Desire")
            os.makedirs(gd_save, exist_ok=True)
            with open(os.path.join(gd_save, "save1.dat"), "wb") as f:
                f.write(b"godot-save")

            proj = _Proj({"game_dir": gdir, "engine": "godot"})
            with patch.dict(os.environ, {"APPDATA": appdata}):
                res = detect_save_dirs(proj)
            self.assertEqual(os.path.normpath(res["primary"]), os.path.normpath(gd_save))

            # 即使封包不可读，仍可通过 original_title 命中 Godot app_userdata
            gdir2 = os.path.join(td, "若山老师的教室")
            os.makedirs(gdir2, exist_ok=True)
            gd_save2 = os.path.join(appdata, "Godot", "app_userdata", "Wakayama NTR")
            os.makedirs(gd_save2, exist_ok=True)
            with open(os.path.join(gd_save2, "slot.sav"), "wb") as f:
                f.write(b"ok")
            proj2 = _Proj({"game_dir": gdir2, "engine": "godot", "original_title": "Wakayama NTR"})
            with patch.dict(os.environ, {"APPDATA": appdata}):
                res2 = detect_save_dirs(proj2)
            self.assertEqual(os.path.normpath(res2["primary"]), os.path.normpath(gd_save2))


if __name__ == "__main__":
    unittest.main()
