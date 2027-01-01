"""项目封面、标题和元数据 API 回归测试。"""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

from core.project import Project
from tests.project_route_fixture import ProjectRouteFixture


class ProjectMediaRouteTests(ProjectRouteFixture, unittest.TestCase):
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
