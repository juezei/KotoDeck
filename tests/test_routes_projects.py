"""项目路由 URL 解码、扫盘和安装识别回归测试。"""
import json
import os
from pathlib import Path
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from core.identity import scan_games_root
from core.project import Project
from tests.project_route_fixture import ProjectRouteFixture


class TestProjectRouteUrlDecoding(ProjectRouteFixture, unittest.TestCase):
    def test_percent_encoded_cjk_project_id_get_and_post(self):
        pid = "神彩_乙女_売_彩視_商人_9f8b09"
        proj = Project(pid)
        proj.save_meta(name="神彩乙女", engine="renpy", game_dir=self.tmp.name)
        cover_file = os.path.join(proj.dir, "cover.png")
        with open(cover_file, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nfake")
        proj.save_meta(cover="cover.png")

        encoded = urllib.parse.quote(pid, safe="")
        self.assertEqual(
            encoded,
            "%E7%A5%9E%E5%BD%A9_%E4%B9%99%E5%A5%B3_%E5%A3%B2_%E5%BD%A9%E8%A6%96_%E5%95%86%E4%BA%BA_9f8b09",
        )

        # 公开 GET 封面（无需 token）
        code, body = self._request("GET", f"/api/projects/{encoded}/cover", auth=False)
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

        # 鉴权 GET 接口
        code, body = self._request("GET", f"/api/projects/{encoded}/save-dirs")
        self.assertEqual(code, 200)

        # 鉴权 POST 接口（更新元数据）
        code, body = self._request("POST", f"/api/projects/{encoded}/update-meta", {"note": "中文ID正常访问"})
        self.assertEqual(code, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["project"]["note"], "中文ID正常访问")

    def test_percent_encoded_path_traversal_still_rejected(self):
        for bad in ("%2e%2e", "..%2Fsecret", "a%2Fb"):
            code, body = self._request("GET", f"/api/projects/{bad}/save-dirs")
            self.assertEqual(code, 400, f"expected 400 for {bad}, got {code}: {body!r}")

            code, body = self._request("POST", f"/api/projects/{bad}/update-meta", {"note": "x"})
            self.assertEqual(code, 400, f"expected 400 for POST {bad}, got {code}: {body!r}")

    def test_scan_permission_warning_keeps_readable_games(self):
        root = Path(self.tmp.name) / "samples"
        blocked = root / "locked"
        blocked.mkdir(parents=True)
        (root / "ButterflySoup-2.20-pc" / "game").mkdir(parents=True)
        (root / "ButterflySoup-2.20-pc" / "game" / "archive.rpa").touch()
        original = os.listdir

        def restricted(path):
            if Path(path) == blocked:
                raise PermissionError(13, "Permission denied", str(path))
            return original(path)

        url = "/api/projects/scan"
        with mock.patch("os.listdir", side_effect=restricted):
            for directory, expected in ((blocked, 0), (root, 1)):
                status, body = self._request("POST", url, {"root_dir": str(directory)})
                self.assertEqual(status, 200, body)
                scan = json.loads(body)
                self.assertEqual(scan["count"], expected)
                self.assertEqual(scan["skipped"], [{"path": str(blocked), "reason": "没有读取权限"}])
                self.assertIn("检查读取权限", scan["warning"])
        _, body = self._request("POST", url, {"root_dir": str(blocked)})
        self.assertEqual(json.loads(body)["warning"], "")
        self.assertEqual(self._request("POST", url, {"root_dir": str(root / "missing")})[0], 400)

    def test_webdav_address_error_is_actionable_before_connecting(self):
        with mock.patch("server.app._load_settings", return_value={}):
            for url in ("example.invalid/dav", "https:///dav", "ftp://example.invalid", "https://host:bad/"):
                status, body = self._request("POST", "/api/saves/cloud/test", {"webdav_url": url})
                self.assertEqual(status, 400)
                self.assertIn("https://", json.loads(body)["error"])
                self.assertIn("请填写", json.loads(body)["error"])

    def test_scan_games_root_includes_matched_flag(self):
        root = os.path.join(self.tmp.name, "games")
        g1 = os.path.join(root, "Scarlet Law v1.0")
        g2 = os.path.join(root, "Scarlet Law v2.0")
        for g in (g1, g2):
            os.makedirs(os.path.join(g, "game"), exist_ok=True)
            with open(os.path.join(g, "game", "script.rpy"), "w", encoding="utf-8") as f:
                f.write('label start:\n    "Hello Scarlet"\n')

        proj = Project("scarlet_v1")
        proj.save_meta(name="Scarlet Law", engine="renpy", game_dir=g1)

        found = scan_games_root(root, [proj], max_depth=3)
        by_dir = {os.path.normcase(os.path.abspath(x["game_dir"])): x for x in found}
        item1 = by_dir[os.path.normcase(os.path.abspath(g1))]
        item2 = by_dir[os.path.normcase(os.path.abspath(g2))]
        self.assertTrue(item1["matched"])
        self.assertEqual(item1["status"], "installed")
        self.assertTrue(item2["matched"])
        self.assertEqual(item2["status"], "upgrade_candidate")
        self.assertEqual(item2["matched_project_id"], "scarlet_v1")

        # 默认深度（5 层）可发现四层嵌套的解压目录（root/playing/Game/Game/Game）
        deep_g = os.path.join(root, "playing", "DeepGame", "DeepGame", "DeepGame")
        os.makedirs(os.path.join(deep_g, "game"), exist_ok=True)
        with open(os.path.join(deep_g, "game", "script.rpy"), "w", encoding="utf-8") as f:
            f.write('label start:\n    "Deep"\n')
        found_default = scan_games_root(root, [proj])
        deep_dirs = {os.path.normcase(os.path.abspath(x["game_dir"])) for x in found_default}
        self.assertIn(os.path.normcase(os.path.abspath(deep_g)), deep_dirs)

    def test_chinese_detection_and_multi_version_code_disambiguation(self):
        import struct
        from core.library.game_inspector import detect_bundled_chinese, disambiguate_installations
        from core.project import open_or_create_project

        # 1. Unity StreamingAssets 含 zh-hans 语言包 -> 只证明语言资源存在
        u_new = os.path.join(self.tmp.name, "Telegram Desktop", "Fallen", "Fallen")
        sa_dir = os.path.join(u_new, "fallen_Data", "StreamingAssets", "aa")
        os.makedirs(sa_dir, exist_ok=True)
        with open(os.path.join(sa_dir, "localization-string-tables-chinese(simplified)(zh-hans).bundle"), "wb") as f:
            f.write(b"bundle")

        u_old = os.path.join(self.tmp.name, "Mygame", "ending", "Fallen", "Fallen")
        os.makedirs(os.path.join(u_old, "fallen_Data"), exist_ok=True)

        def write_fake_pe(path: str, ts: int):
            buf = bytearray(256)
            buf[0:2] = b"MZ"
            struct.pack_into("<I", buf, 0x3C, 0x40)
            buf[0x40:0x44] = b"PE\x00\x00"
            struct.pack_into("<I", buf, 0x48, ts)
            with open(path, "wb") as f:
                f.write(buf)

        write_fake_pe(os.path.join(u_new, "GameAssembly.dll"), 1765000000)  # 较新编译时间
        write_fake_pe(os.path.join(u_old, "GameAssembly.dll"), 1730000000)  # 较旧编译时间

        det = detect_bundled_chinese(u_new, "unity")
        self.assertIsNone(det["has_chinese"])
        self.assertTrue(det['evidence'])
        proj = open_or_create_project(u_new, "unity")
        self.assertEqual(proj.meta.get("translation_mode"), "auto")
        self.assertEqual(proj.stats()["chinese_localization"]["source"], "unknown")
        self.assertFalse(proj.stats()["chinese_localization"]["verified"])

        # 2. Unity 目录含 XUnity _AutoGeneratedTranslations.txt -> 不应误判为 official_zh
        xunity_dir = os.path.join(self.tmp.name, "Mygame", "playing", "ShinsaiOtome")
        x_txt_dir = os.path.join(xunity_dir, "BepInEx", "Translation", "zh", "Text")
        os.makedirs(x_txt_dir, exist_ok=True)
        with open(os.path.join(x_txt_dir, "_AutoGeneratedTranslations.txt"), "w", encoding="utf-8") as f:
            f.write(("こんにちは=你好\n" * 40))
        det_x = detect_bundled_chinese(xunity_dir, "unity")
        self.assertIsNone(det_x["has_chinese"])
        self.assertTrue(det_x['evidence'])
        self.assertEqual(det_x["source"], "unknown")
        self.assertFalse(det_x["verified"])
        proj_x = open_or_create_project(xunity_dir, "unity")
        self.assertEqual(proj_x.meta.get("translation_mode"), "auto")

        # 3. 纯日文 RPG Maker 不误判为自带中文
        jp_dir = os.path.join(self.tmp.name, "jp_rpgm")
        os.makedirs(os.path.join(jp_dir, "www", "data"), exist_ok=True)
        with open(os.path.join(jp_dir, "www", "data", "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": "魔法少女の冒険", "terms": {"messages": {"alwaysDash": "常時ダッシュ"}}}, f)
        self.assertFalse(detect_bundled_chinese(jp_dir, "rpgmaker")["has_chinese"])

        # 3. 同名目录多版本代码级区分 + HTTP rename 改自定义备注名
        inst2 = proj.add_or_update_installation(u_old, engine="unity", activate=False)
        enriched = disambiguate_installations(proj.get_installations(), "unity")
        by_id = {x["id"]: x for x in enriched}
        first_id = proj.get_installations()[0]["id"]
        self.assertTrue(by_id[first_id]["is_newest_build"])
        self.assertFalse(by_id[inst2["id"]]["is_newest_build"])
        self.assertIn("Telegram Desktop", by_id[first_id]["source_hint"])
        self.assertIn("Mygame", by_id[inst2["id"]]["source_hint"])

        code, body = self._request(
            "POST",
            f"/api/projects/{urllib.parse.quote(proj.id, safe='')}/installations",
            {"action": "rename", "install_id": inst2["id"], "custom_label": "旧版存档备份"},
        )
        self.assertEqual(code, 200)
        renamed_insts = json.loads(body.decode("utf-8"))["project"]["installations"]
        self.assertEqual(
            next(x for x in renamed_insts if x["id"] == inst2["id"])["custom_label"],
            "旧版存档备份",
        )

    def test_unity_binary_bundle_version_from_ggm_and_unityfs_lz4(self):
        import struct
        from core.library.game_inspector import inspect_installation_details

        def make_playersettings_payload(bundle_ver: str) -> bytes:
            ver_b = bundle_ver.encode("ascii")
            pad = b"\x00" * ((4 - (len(ver_b) % 4)) % 4)
            return (
                b"\x00" * 64
                + b"public.app-category.games\x00\x00\x00"
                + b"\x00" * 120
                + struct.pack("<I", 3) + b"1.0\x00"
                + struct.pack("<I", 3) + b"1.0\x00"
                + struct.pack("<I", len(ver_b)) + ver_b + pad
                + b"\x00" * 32
            )

        # 1. 未压缩 globalgamemanagers -> 提取 1.0.5b
        g_old = os.path.join(self.tmp.name, "UnityOld")
        d_old = os.path.join(g_old, "fallen_Data")
        os.makedirs(d_old, exist_ok=True)
        with open(os.path.join(d_old, "globalgamemanagers"), "wb") as f:
            f.write(make_playersettings_payload("1.0.5b"))
        self.assertEqual(inspect_installation_details(g_old, "unity")["detected_version"], "1.0.5b")

        # 2. UnityFS LZ4 压缩 data.unity3d -> 纯 Python 解压提取 1.1.0
        def lz4_literal_only(raw: bytes) -> bytes:
            # 合法单块全字面量 LZ4 流（token 高 4 位=15 + 长度扩展字节 + 原始字节，无末尾 match）
            n = len(raw)
            out = bytearray([0xF0])
            rem = n - 15
            while rem >= 255:
                out.append(255)
                rem -= 255
            out.append(rem)
            out.extend(raw)
            return bytes(out)

        blk0_u = make_playersettings_payload("1.1.0")
        blk0_c = lz4_literal_only(blk0_u)
        info_u = b"\x00" * 16 + struct.pack(">I", 1) + struct.pack(">IIH", len(blk0_u), len(blk0_c), 0x03)
        info_c = lz4_literal_only(info_u)
        hdr = bytearray(b"UnityFS\x00" + struct.pack(">I", 9) + b"5.x.x\x006000.7.0f1\x00")
        hdr.extend(struct.pack(">qIII", 0, len(info_c), len(info_u), 0x243))
        while len(hdr) % 16 != 0:
            hdr.append(0)
        hdr.extend(info_c)
        while len(hdr) % 16 != 0:
            hdr.append(0)
        hdr.extend(blk0_c)

        g_new = os.path.join(self.tmp.name, "UnityNew")
        d_new = os.path.join(g_new, "fallen_Data")
        os.makedirs(d_new, exist_ok=True)
        with open(os.path.join(d_new, "data.unity3d"), "wb") as f:
            f.write(bytes(hdr))
        self.assertEqual(inspect_installation_details(g_new, "unity")["detected_version"], "1.1.0")


if __name__ == "__main__":
    unittest.main()
