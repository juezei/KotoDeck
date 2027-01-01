"""项目路由 URL 解码与扫盘状态字段回归测试。"""
import http.server
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import core.common as common_mod
import core.library.project as project_mod
import server.app as app_mod
from adapters import get_adapter
from core.identity import scan_games_root
from core.project import Project


class TestProjectRouteUrlDecoding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.p1 = mock.patch.object(common_mod, "PROJECTS_DIR", self.projects_dir)
        self.p2 = mock.patch.object(project_mod, "PROJECTS_DIR", self.projects_dir)
        self.p1.start()
        self.p2.start()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app_mod.Handler)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p2.stop()
        self.p1.stop()
        self.tmp.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None, *, auth: bool = True):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        if auth:
            headers["X-NT-Token"] = app_mod.API_TOKEN
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_batch_replace_real_butterfly_archive(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        sample = root / "renpy-butterfly-soup"
        if not sample.is_dir():
            self.skipTest("需要 Butterfly Soup 样本")
        game = Path(self.tmp.name) / "Butterfly" / "game"
        game.mkdir(parents=True)
        shutil.copyfile(next(sample.glob("**/game/archive.rpa")), game / "archive.rpa")
        proj = Project("butterfly")
        proj.save_meta(engine="renpy", game_dir=str(game.parent))
        get_adapter("renpy").extract(proj, str(game.parent))
        from tests.extraction_counts import current_count
        self.assertEqual(proj.stats()["total_unique"], current_count('renpy-butterfly-soup', 5202))
        self.assertIn("Yes", proj.load_cache())
        self.check_batch_replace(proj)

    def test_batch_replace_protects_locked_and_invalid_entries(self):
        proj = Project("蝴蝶汤")
        proj.save_meta(engine="renpy")
        self.check_batch_replace(proj)

    def check_batch_replace(self, proj):
        proj.update_cache({"Yes": "是Test", "[Test]": "是[Test]"})
        proj.update_cache({"No": "否Test"}, source="manual", status="locked")
        proj.update_cache({"Skip": "跳过Test"}, source="ocr")
        original = proj.load_cache()
        base = f"/api/projects/{urllib.parse.quote(proj.id)}"
        url = base + "/batch-replace"
        params = {"find": "test", "replace": "替换", "case_sensitive": False}
        for invalid in ({"find": ""}, {"replace": None}, {"include_locked": "false"}):
            self.assertEqual(self._request("POST", url, params | invalid)[0], 400)
        status, body = self._request("POST", url, params | {"dry_run": True})
        self.assertEqual(status, 200, body)
        preview = json.loads(body)["result"]
        self.assertEqual(preview["matched"], 3)
        self.assertEqual(preview["skipped_invalid"], 1)
        self.assertEqual(preview["skipped_locked"], 1)
        self.assertEqual(preview["replaced"], 1)
        self.assertEqual(proj.load_cache(), original)
        status, body = self._request("POST", url, params | {"dry_run": False})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["project"]["locked_count"], 2)
        self.assertEqual(proj.load_cache(), original | {"Yes": "是替换"})
        _, history = self._request("GET", base + "/history-batches")
        batch = json.loads(history)["batches"][0]
        self.assertEqual(batch["action"], "batch_replace")
        self.assertEqual(self._request("POST", base + "/history-undo-batch", {"batch_id": batch["batch_id"]})[0], 200)
        self.assertEqual(proj.load_cache(), original)
        self.assertNotIn("Yes", proj.get_locked_keys())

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

    def test_explicit_query_strips_sample_engine_prefix_and_keeps_anchor(self):
        proj = Project("true")
        proj.save_meta(engine="kirikiri", original_title="kirikiri true remembrance", steam_app_id="123")
        with mock.patch("server.routes_project_media.search_metadata", return_value={"results": []}) as search:
            for query, expected in (("kirikiri true remembrance", "true remembrance"),
                                    ("unity-mono-karlson", "karlson"), ("Kirikiri", "Kirikiri")):
                status, body = self._request("POST", "/api/projects/true/metadata-search", {"query": query})
                self.assertEqual(status, 200, body)
                self.assertEqual(search.call_args.kwargs["query"], expected)
                self.assertEqual(bool(search.call_args.kwargs["target_meta"]), expected == "true remembrance")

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

    def test_auto_cover_extracts_renpy_rpa_and_rpgmaker_encrypted_png(self):
        import io
        import pickle
        import zlib
        from PIL import Image
        from core.library.cover_extractor import RPGM_ENC_MAGIC, extract_and_save_auto_cover

        # 1. Ren'Py RPA-3.0 归档提取 gui/main_menu.png
        renpy_dir = os.path.join(self.tmp.name, "renpy_rpa_game")
        os.makedirs(os.path.join(renpy_dir, "game"), exist_ok=True)
        buf = io.BytesIO()
        Image.effect_noise((480, 300), 60).save(buf, format="PNG")
        png = buf.getvalue()
        key = 0x12345678
        header_stub = b"RPA-3.0 0000000000000000 12345678\n"
        data_offset = len(header_stub)
        idx_offset = data_offset + len(png)
        header_real = f"RPA-3.0 {idx_offset:016x} {key:08x}\n".encode("ascii")
        index = {"gui/main_menu.png": [(data_offset ^ key, len(png) ^ key, b"")]}
        with open(os.path.join(renpy_dir, "game", "archive.rpa"), "wb") as f:
            f.write(header_real + png + zlib.compress(pickle.dumps(index)))

        p_renpy = Project("renpy_rpa_cov")
        p_renpy.save_meta(name="RenPyRPA", engine="renpy", game_dir=renpy_dir)
        fname = extract_and_save_auto_cover(p_renpy, renpy_dir)
        self.assertEqual(fname, "cover.png")
        with open(os.path.join(p_renpy.dir, fname), "rb") as f:
            self.assertEqual(f.read(), png)

        # 2. RPG Maker MV/MZ 加密 .rpgmvp 标题图免密钥还原
        rpgm_dir = os.path.join(self.tmp.name, "rpgm_enc_game")
        tdir = os.path.join(rpgm_dir, "www", "img", "titles1")
        os.makedirs(tdir, exist_ok=True)
        enc_blob = RPGM_ENC_MAGIC + b"\x00" * 8 + b"\xff" * 16 + png[16:]
        with open(os.path.join(tdir, "Book.rpgmvp"), "wb") as f:
            f.write(RPGM_ENC_MAGIC + b"\x00" * 8 + b"\xff" * 16 + b"STOCK_BOOK_IMG" * 80)
        with open(os.path.join(tdir, "HeroTitle.rpgmvp"), "wb") as f:
            f.write(enc_blob)

        p_rpgm = Project("rpgm_enc_cov")
        p_rpgm.save_meta(name="RpgmEnc", engine="rpgmaker", game_dir=rpgm_dir)
        fname2 = extract_and_save_auto_cover(p_rpgm, rpgm_dir)
        self.assertEqual(fname2, "cover.png")
        with open(os.path.join(p_rpgm.dir, fname2), "rb") as f:
            restored = f.read()
        self.assertEqual(restored, png)

    def test_batch_scrape_preview_cleans_query_and_surfaces_source_errors(self):
        from core.library.batch_scrape import preview_batch_scrape

        p = Project("clean_query_test")
        p.save_meta(
            name="Scarlet Law [v1.2][DL版]",
            original_title="Scarlet Law [v1.2][DL版]",
            engine="renpy",
            game_dir=self.tmp.name,
        )
        seen_queries = []

        def fake_search(*, query, rj_code, sources, catalog, timeout):
            seen_queries.append((query, rj_code))
            return {"results": [], "errors": {"vndb": "timed out"}}

        res = preview_batch_scrape([p], search_fn=fake_search)
        self.assertEqual(seen_queries[0][0], "Scarlet Law")
        self.assertEqual(res["source_errors"].get("vndb"), "timed out")
        self.assertIn("vndb", res["items"][0]["reason"])

    def test_paste_base64_cover_and_exe_pe_icon_fallback(self):
        import base64
        import io
        import struct
        from PIL import Image

        # 1. POST /cover 支持 data_b64（Ctrl+V 粘贴剪贴板图片）
        p1 = Project("paste_cov_proj")
        p1.save_meta(name="PasteCov", engine="unity", game_dir=self.tmp.name)
        buf = io.BytesIO()
        Image.new("RGB", (256, 256), (75, 120, 210)).save(buf, format="PNG")
        png = buf.getvalue()
        b64_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        code, body = self._request("POST", "/api/projects/paste_cov_proj/cover", {"data_b64": b64_url})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["result"]["cover"], "cover.png")
        cover_meta = p1.meta
        truncated = "data:image/png;base64," + base64.b64encode(png[:80]).decode("ascii")
        for invalid in ("not!base64", truncated):
            with self.subTest(invalid=invalid[:24]):
                code, _ = self._request("POST", "/api/projects/paste_cov_proj/cover", {"data_b64": invalid})
                self.assertEqual(code, 400)
                self.assertEqual(p1.meta, cover_meta)
                self.assertEqual(Path(p1.cover_path()).read_bytes(), png)

        # 2. 构造含 RT_ICON(3) + RT_GROUP_ICON(14) 的最小合法 PE .exe，验证 auto-fill-covers 自动提取图标
        gdir = os.path.join(self.tmp.name, "unity_exe_only")
        os.makedirs(gdir, exist_ok=True)
        rsrc_rva = 0x1000
        # root dir (2 entries: type 3 @ 0x20, type 14 @ 0x38)
        # lvl2 dir for type 3 @ 0x20 (1 entry: id 1 -> lvl3 @ 0x50)
        # lvl2 dir for type 14 @ 0x38 (1 entry: id 1 -> lvl3 @ 0x68)
        # lvl3 dir for type 3 @ 0x50 (1 entry -> data entry @ 0x80)
        # lvl3 dir for type 14 @ 0x68 (1 entry -> data entry @ 0x90)
        icon_payload = png
        grp_payload = struct.pack("<HHHBBBBHHIH", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(icon_payload), 1)
        rsrc = bytearray(0xA0 + len(icon_payload) + len(grp_payload))
        struct.pack_into("<HH", rsrc, 12, 0, 2)
        struct.pack_into("<IIII", rsrc, 16, 3, 0x80000020, 14, 0x80000038)
        struct.pack_into("<HHII", rsrc, 0x20 + 12, 0, 1, 1, 0x80000050)
        struct.pack_into("<HHII", rsrc, 0x38 + 12, 0, 1, 1, 0x80000068)
        struct.pack_into("<HHII", rsrc, 0x50 + 12, 0, 1, 0, 0x80)
        struct.pack_into("<HHII", rsrc, 0x68 + 12, 0, 1, 0, 0x90)
        icon_off = 0xA0
        grp_off = 0xA0 + len(icon_payload)
        struct.pack_into("<IIII", rsrc, 0x80, rsrc_rva + icon_off, len(icon_payload), 0, 0)
        struct.pack_into("<IIII", rsrc, 0x90, rsrc_rva + grp_off, len(grp_payload), 0, 0)
        rsrc[icon_off:icon_off + len(icon_payload)] = icon_payload
        rsrc[grp_off:grp_off + len(grp_payload)] = grp_payload

        pe = bytearray(0x200 + len(rsrc))
        pe[0:2] = b"MZ"
        struct.pack_into("<I", pe, 0x3C, 0x40)
        pe[0x40:0x44] = b"PE\x00\x00"
        struct.pack_into("<HHIIIHH", pe, 0x44, 0x8664, 1, 0, 0, 0, 0xF0, 0x22)
        opt_off = 0x58
        struct.pack_into("<H", pe, opt_off, 0x20B)
        struct.pack_into("<II", pe, opt_off + 112 + 16, rsrc_rva, len(rsrc))
        sec_off = opt_off + 0xF0
        pe[sec_off:sec_off + 5] = b".rsrc"
        struct.pack_into("<IIII", pe, sec_off + 8, len(rsrc), rsrc_rva, len(rsrc), 0x200)
        pe[0x200:0x200 + len(rsrc)] = rsrc

        with open(os.path.join(gdir, "Fallen.exe"), "wb") as f:
            f.write(pe)

        p2 = Project("unity_no_cov")
        p2.save_meta(name="Fallen", engine="unity", game_dir=gdir)
        self.assertEqual(p2.cover_path(), "")

        code2, body2 = self._request("POST", "/api/library/auto-fill-covers", {})
        self.assertEqual(code2, 200)
        res2 = json.loads(body2.decode("utf-8"))
        self.assertGreaterEqual(res2["result"]["filled"], 1)
        p2_stats = Project("unity_no_cov").stats()
        self.assertEqual(p2_stats.get("cover"), "cover.png")
        self.assertTrue(p2_stats.get("has_cover"))
        self.assertTrue(p2_stats.get("cover_is_icon"))

    def test_rank_metadata_puts_exact_match_first(self):
        from core.library.batch_scrape import rank_metadata_results_for_project

        meta = {"name": "Fallen Brand New World", "original_title": "Fallen Brand New World"}
        candidates = [
            {"source": "bangumi", "external_id": "1", "title_zh": "堕落者", "original_title": "FALLEN", "cover_url": "https://a.jpg"},
            {"source": "bangumi", "external_id": "2", "title_zh": "堕落女巫", "original_title": "Fallen Enchantress", "cover_url": "https://b.jpg"},
            {"source": "vndb", "external_id": "v57358", "title_zh": "", "original_title": "Fallen / Brand New World", "developer": "Parthia Kyoudan", "cover_url": "https://c.jpg"},
        ]
        ranked = rank_metadata_results_for_project(meta, candidates)
        self.assertEqual(ranked[0]["external_id"], "v57358")
        self.assertEqual(ranked[0]["relation"], "uncertain")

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

    def test_real_chinese_title_validation_and_translate_titles_route(self):
        from unittest.mock import patch
        from core.library.game_inspector import is_real_chinese_title
        from core.project import Project, open_or_create_project

        # 1. 真中文译名判定：拒绝纯英文、带【中英日韩】标签的纯英文名与含日文假名的原名
        self.assertFalse(is_real_chinese_title("Fallen / Brand New World"))
        self.assertFalse(is_real_chinese_title("【中英日韩】Fallen / Brand New World"))
        self.assertFalse(is_real_chinese_title("存在感薄い妹との簡単生活"))
        self.assertTrue(is_real_chinese_title("冬日狂想曲"))
        self.assertTrue(is_real_chinese_title("堕落：崭新世界"))

        # 2. 本地游戏配置自带中文标题时入库即自动提取
        zh_rpgm = os.path.join(self.tmp.name, "SummerClover")
        os.makedirs(os.path.join(zh_rpgm, "data"), exist_ok=True)
        with open(os.path.join(zh_rpgm, "data", "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": "夏色四叶草", "locale": "zh_CN"}, f, ensure_ascii=False)
        p_local = open_or_create_project(zh_rpgm, "rpgmaker")
        self.assertEqual(p_local.meta.get("title_zh"), "夏色四叶草")

        # 3. metadata-apply 拒绝把 VNDB 伪造的纯英文 zh-Hans 写入 title_zh；auto-fill-covers 自动清洗历史污染
        p_en = Project("fallen_en_test")
        p_en.save_meta(
            name="Fallen Brand New World",
            original_title="Fallen / Brand New World",
            title_zh="Fallen / Brand New World",
            engine="unity",
        )
        code_clean, _ = self._request("POST", "/api/library/auto-fill-covers", {})
        self.assertEqual(code_clean, 200)
        self.assertEqual(Project("fallen_en_test").meta.get("title_zh"), "")

        code_apply, _ = self._request(
            "POST",
            "/api/projects/fallen_en_test/metadata-apply",
            {
                "source": "vndb",
                "external_id": "v57358",
                "title_zh": "Fallen / Brand New World",
                "original_title": "Fallen / Brand New World",
                "developer": "Parthia Kyoudan",
                "apply_cover": False,
            },
        )
        self.assertEqual(code_apply, 200)
        self.assertEqual(Project("fallen_en_test").meta.get("title_zh"), "")

        # 官方译名可补齐，机翻只记录待确认候选。
        p_steam = Project("winter_mem_test")
        p_steam.save_meta(name="Winter Memories", original_title="Winter Memories", engine="rpgmaker", steam_app_id="2495450")

        fake_steam_res = {
            "results": [
                {
                    "source": "steam",
                    "external_id": "2495450",
                    "title_zh": "冬日狂想曲",
                    "title_zh_kind": "official",
                    "title_zh_locale": "schinese",
                    "original_title": "Winter Memories",
                    "aliases": ["Winter Memories", "冬日狂想曲"],
                    "cover_url": "",
                }
            ],
            "errors": {},
        }

        def fake_search(query="", rj_code="", sources=None, catalog=None, timeout=5.0, **_kwargs):
            if "Winter" in query:
                return fake_steam_res
            return {"results": [], "errors": {}}

        with (
            patch("core.library.title_translator.search_metadata", side_effect=fake_search),
            patch("core.library.title_translator.google_translate", return_value="堕落：崭新世界"),
        ):
            code_tr, body_tr = self._request(
                "POST",
                "/api/library/translate-titles",
                {
                    "project_ids": ["winter_mem_test", "fallen_en_test"],
                    "use_online_db": True,
                    "allow_machine_translate": True,
                    "bing_cover_fallback": False,
                    "dlsite_bg_upgrade": False,
                },
            )
        res_tr = json.loads(body_tr.decode("utf-8"))["result"]
        self.assertEqual(res_tr["updated"], 1)
        self.assertEqual(Project("winter_mem_test").meta.get("title_zh"), "冬日狂想曲")
        self.assertEqual(Project("winter_mem_test").meta.get("title_zh_kind"), "official")
        self.assertEqual(Project("winter_mem_test").meta.get("original_title"), "Winter Memories")
        fallen = Project("fallen_en_test")
        self.assertEqual(fallen.stats()["title_zh"], "")
        candidate, = fallen.stats()["title_candidates"]
        self.assertEqual((candidate["text"], candidate["kind"], candidate["source"], candidate["confirmed"]),
                         ("堕落：崭新世界", "machine", "google", False))
        self.assertEqual(fallen.meta.get("original_title"), "Fallen / Brand New World")
        report = res_tr["title_report"]
        self.assertEqual((report["matched"], report["needs_confirm"], report["blank"]), (1, 1, 0))
        path = "/api/projects/fallen_en_test"
        adoption = {"candidate_id": candidate["id"], "title_revision": fallen.stats()["title_zh_revision"]}
        self.assertEqual(self._request("POST", path + "/adopt-title", adoption)[0], 200)
        self.assertEqual(fallen.meta["title_zh"], "堕落：崭新世界")
        self.assertTrue(fallen.meta["title_zh_confirmed"])
        self.assertEqual(self._request("POST", path + "/update-meta", {"title_zh": ""})[0], 200)
        self.assertEqual(self._request("POST", path + "/adopt-title", adoption)[0], 409)
        self.assertEqual(Project(fallen.id).meta["title_zh"], "")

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

    def test_gemini_google_search_grounding_and_fallback_for_titles(self):
        from unittest.mock import patch
        from core.translation.llm import GeminiAdapter, NonRetryableHTTP

        calls = []

        def fake_http_json(url, method="GET", body=None, headers=None, timeout=90, retries=5):
            calls.append(dict(body or {}))
            if "tools" in (body or {}):
                raise NonRetryableHTTP("HTTP 400: google_search not supported on proxy")
            return {"candidates": [{"content": {"parts": [{"text": '{"g1": "堕落 / 崭新世界"}'}]}}]}

        ad = GeminiAdapter({"protocol": "gemini", "api_key": "fake-key", "model": "gemini-2.0-flash", "enable_web_search": True})
        with patch("core.translation.llm._http_json", side_effect=fake_http_json):
            out = ad.chat([{"role": "user", "content": "Fallen / Brand New World"}])
        self.assertEqual(calls[0].get("tools"), [{"google_search": {}}])
        self.assertNotIn("tools", calls[1])
        self.assertIn("堕落 / 崭新世界", out)


if __name__ == "__main__":
    unittest.main()
