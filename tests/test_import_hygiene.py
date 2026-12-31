"""实机导入校验驱动的回归测试：封包探测、Generic 扫盘、主程序选择、坏封面拦截、防错配与自愈。"""
import http.client
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from adapters.rpgmaker.adapter import RPGMakerAdapter, resolve_rm_dirs
from adapters.tyrano.adapter import TyranoAdapter
import core.common as common_mod
from core.library.asar_probe import asar_is_tyrano, iter_asar_tyrano_ks
from core.library.catalog import GameCatalog, default_catalog_path
from core.library.extra_scrapers import decircle_censored_jp, lookup_known_chinese_title
from core.library.game_inspector import detect_bundled_chinese
from core.library.identity import scan_games_root
from core.library.import_hygiene import (
    detect_external_translation_hint,
    detect_generic_game_signature,
    find_best_game_exe,
    inspect_cover_quality,
    purge_deleted_project,
    resolve_meaningful_dir_name,
)
from core.library.name_parser import parse_release_name
import core.library.project as project_mod
from core.library.scrape_matcher import classify_work_relation, evaluate_scrape_candidates, extract_work_identity
from server import app as server_app


def _build_mock_asar(target: Path, files: dict[str, bytes]) -> None:
    """构造最小合规 Electron app.asar 文件。"""
    payload = bytearray()
    tree: dict = {"files": {}}
    for rel, content in files.items():
        parts = rel.split("/")
        cur = tree["files"]
        for part in parts[:-1]:
            cur = cur.setdefault(part, {"files": {}})["files"]
        cur[parts[-1]] = {"size": len(content), "offset": str(len(payload))}
        payload.extend(content)
    hdr_bytes = json.dumps(tree).encode("utf-8")
    pad = (4 - (len(hdr_bytes) % 4)) % 4
    hdr_padded = hdr_bytes + b"\x00" * pad
    u3 = len(hdr_bytes)
    u2 = len(hdr_padded) + 4
    u1 = u2 + 4
    header = struct.pack("<IIII", 4, u1, u2, u3) + hdr_padded
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(header + bytes(payload))


def _png_bytes(size: tuple[int, int], color: tuple[int, int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


class ImportHygieneTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_asar_tyrano_detect_and_extract(self):
        gdir = self.tmp / "HOME"
        gdir.mkdir()
        (gdir / "HOME.exe").write_bytes(b"MZ" + b"\x00" * 64)
        _build_mock_asar(
            gdir / "resources" / "app.asar",
            {
                "tyrano/tyrano.js": b"//tyrano",
                "data/scenario/first.ks": "*start\n#Alice\nこんにちは！[p]\n".encode("utf-8"),
                "data/system/Config.tjs": b'projectID = "home_demo";',
            },
        )
        self.assertTrue(asar_is_tyrano(str(gdir)))
        ad = TyranoAdapter()
        self.assertTrue(ad.detect(str(gdir)))
        ks = iter_asar_tyrano_ks(str(gdir))
        self.assertEqual(len(ks), 1)
        self.assertEqual(ks[0][0], "first.ks")
        with patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")):
            proj = project_mod.Project("home_test")
            res = ad.extract(proj, str(gdir))
            self.assertEqual(res["scenes"], 1)
            self.assertEqual(res["characters"], 1)
            with self.assertRaises(ValueError):
                ad.install_hook(proj, str(gdir))

    def test_rpgmaker_electron_src_detect(self):
        gdir = self.tmp / "Blacksmith"
        sys_dir = gdir / "resources" / "app" / "src" / "data"
        js_dir = gdir / "resources" / "app" / "src" / "js"
        sys_dir.mkdir(parents=True)
        js_dir.mkdir(parents=True)
        (sys_dir / "System.json").write_text('{"gameTitle":"Blacksmith"}', encoding="utf-8")
        base, ddir, jdir = resolve_rm_dirs(str(gdir))
        self.assertTrue(ddir.endswith(os.path.join("resources", "app", "src", "data")))
        self.assertTrue(RPGMakerAdapter().detect(str(gdir)))
        self.assertTrue(base.endswith(os.path.join("resources", "app", "src")))
        self.assertTrue(jdir.endswith(os.path.join("resources", "app", "src", "js")))

    def test_generic_scan_signatures_and_tool_exclusion(self):
        root = self.tmp / "games"
        # RGSS
        rgss = root / "BLACKSOULS"
        rgss.mkdir(parents=True)
        (rgss / "Game.exe").write_bytes(b"MZ" + b"\x00" * 100)
        (rgss / "Game.rgss3a").write_bytes(b"RGSSAD\x00\x03")
        # Kirikiri
        kr = root / "Sickly"
        kr.mkdir(parents=True)
        (kr / "sickly.exe").write_bytes(b"MZ" + b"\x00" * 100)
        (kr / "data.xp3").write_bytes(b"XP3")
        # WolfRPG
        wl = root / "Sister"
        (wl / "Data").mkdir(parents=True)
        (wl / "Game.exe").write_bytes(b"MZ" + b"\x00" * 100)
        (wl / "Data" / "BasicData.wolf").write_bytes(b"DX")
        # Godot
        gd = root / "Alien"
        gd.mkdir(parents=True)
        (gd / "Alien.exe").write_bytes(b"MZ" + b"\x00" * 100)
        (gd / "Alien.pck").write_bytes(b"GDPC")
        # Unreal
        ue = root / "Cleaner"
        (ue / "Engine").mkdir(parents=True)
        (ue / "Cleaner" / "Content" / "Paks").mkdir(parents=True)
        (ue / "Cleaner.exe").write_bytes(b"MZ" + b"\x00" * 100)
        # EVB RPGM
        evb = root / "Koakuma"
        evb.mkdir(parents=True)
        (evb / "Game.exe").write_bytes(b"MZ" + b"\x00" * 100)
        (evb / "package.json").write_text('{"name":"rmmz-game"}', encoding="utf-8")
        # Cheat Engine (必须排除)
        ce = root / "Cheat Engine 7.5"
        ce.mkdir(parents=True)
        (ce / "Cheat Engine.exe").write_bytes(b"MZ" + b"\x00" * 100)

        self.assertEqual(detect_generic_game_signature(str(rgss)), "rgss")
        self.assertEqual(detect_generic_game_signature(str(kr)), "kirikiri")
        self.assertEqual(detect_generic_game_signature(str(wl)), "wolfrpg")
        self.assertEqual(detect_generic_game_signature(str(gd)), "godot")
        self.assertEqual(detect_generic_game_signature(str(ue)), "unreal")
        self.assertEqual(detect_generic_game_signature(str(evb)), "rpgmaker_evb")
        self.assertEqual(detect_generic_game_signature(str(ce)), "")

        found = scan_games_root(str(root), [], max_depth=4)
        names = {x["name"] for x in found}
        self.assertEqual(names, {"BLACKSOULS", "Sickly", "Sister", "Alien", "Cleaner", "Koakuma"})

    def test_structural_dir_name_and_best_exe(self):
        nested = self.tmp / "YARISUTEMESUBUTA~" / "data"
        nested.mkdir(parents=True)
        (nested.parent / "YARISUTEMESUBUTA.exe").write_bytes(b"MZ" + b"\x00" * 10)
        (nested / "YM.exe").write_bytes(b"MZ" + b"\x00" * 10)
        self.assertEqual(resolve_meaningful_dir_name(str(nested)), "YARISUTEMESUBUTA~")
        best_nested = find_best_game_exe(str(nested), "rpgmaker")
        self.assertTrue(best_nested.endswith("YARISUTEMESUBUTA.exe"))

        unity = self.tmp / "Kamiiro"
        (unity / "kamiiro_no_otome_Data").mkdir(parents=True)
        (unity / "SetupReiPatcherAndAutoTranslator.exe").write_bytes(b"MZ" + b"\x00" * 900)
        (unity / "chcp.exe").write_bytes(b"MZ" + b"\x00" * 900)
        (unity / "kamiiro_no_otome.exe").write_bytes(b"MZ" + b"\x00" * 100)
        best_unity = find_best_game_exe(str(unity), "unity")
        self.assertTrue(best_unity.endswith("kamiiro_no_otome.exe"))

    def test_cover_quality_filters_bad_overlays_and_banners(self):
        self.assertFalse(inspect_cover_quality(_png_bytes((263, 60), (200, 200, 200, 255)))["usable"])
        self.assertFalse(inspect_cover_quality(_png_bytes((1920, 1080), (0, 0, 0, 230)))["usable"])
        self.assertFalse(inspect_cover_quality(_png_bytes((1920, 1080), (50, 50, 50, 50)))["usable"])
        self.assertFalse(inspect_cover_quality(_png_bytes((256, 256), (240, 240, 240, 10)))["usable"])
        q_icon = inspect_cover_quality(_png_bytes((256, 256), (200, 80, 120, 255)))
        self.assertTrue(q_icon["usable"])
        self.assertTrue(q_icon["is_icon"])
        self.assertFalse(inspect_cover_quality(_png_bytes((800, 600), (110, 120, 130, 255)))["usable"])
        from PIL import Image
        import io
        im = Image.new("RGBA", (800, 600), (40, 80, 160, 255))
        im.paste((240, 200, 120, 255), (0, 0, 400, 600))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        q_good = inspect_cover_quality(buf.getvalue())
        self.assertTrue(q_good["usable"])
        self.assertFalse(q_good["is_icon"])

    def test_name_parser_matcher_and_voice_bank_not_official_zh(self):
        p1 = parse_release_name("高中导师v0.21.0")
        self.assertEqual(p1["canonical_name"], "高中导师")
        self.assertEqual(p1["version"], "0.21.0")
        p2 = parse_release_name("猩红法则0.4.0")
        self.assertEqual(p2["canonical_name"], "猩红法则")
        self.assertEqual(p2["version"], "0.4.0")
        p3 = parse_release_name("出会い朝霧煙草の残り香と夜明けの君.1（内层）")
        self.assertNotIn("内层", p3["canonical_name"])

        self.assertEqual(decircle_censored_jp("催◯アプリ"), "催眠アプリ")
        self.assertEqual(lookup_known_chinese_title("NTRaholic"), "NTRaholic")
        self.assertEqual(lookup_known_chinese_title("【魔改版】あまえんぼ"), "夏日狂想曲")

        rel = classify_work_relation(
            extract_work_identity({"original_title": "The Pet Whisperer"}),
            extract_work_identity({"original_title": "The Puppet Whisperer", "developer": "Kristi Jimenez"}),
        )
        self.assertNotEqual(rel["relation"], "same")

        ev = evaluate_scrape_candidates(
            {"original_title": "Demo Game", "steam_app_id": "123456"},
            [
                {"source": "local", "original_title": "Demo Game", "title_zh": "旧机翻名"},
                {"source": "steam", "external_id": "123456", "original_title": "Demo Game", "title_zh": "官方简中名", "title_zh_kind": "official"},
            ],
        )
        self.assertEqual(ev["best"]["title_zh"], "官方简中名")

        ugame = self.tmp / "VoiceOnly"
        sa = ugame / "VoiceOnly_Data" / "StreamingAssets"
        sa.mkdir(parents=True)
        (sa / "Voice_zh-TW.bank").write_bytes(b"FSB5")
        self.assertFalse(detect_bundled_chinese(str(ugame), "unity")["has_chinese"])

        # 外挂汉化包只读嗅探
        (ugame / "ManualTransFile.json").write_text('{"Hello":"你好","World":"世界","Test":"测试","More":"更多内容填充"}', encoding="utf-8")
        self.assertEqual(detect_external_translation_hint(str(ugame), "unity"), "ManualTransFile.json")

    def test_missing_project_returns_404_without_creating_dir(self):
        proj_root = self.tmp / "projects_404"
        proj_root.mkdir()
        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/api/projects/p_nonexistent/packs", headers={"X-NT-Token": server_app.API_TOKEN})
                resp = conn.getresponse()
                resp.read()
                conn.close()
                self.assertEqual(resp.status, 404)
                self.assertFalse((proj_root / "p_nonexistent").exists())
            finally:
                srv.shutdown()
                srv.server_close()

    def test_open_initializes_clean_and_delete_purges_local_catalog(self):
        proj_root = self.tmp / "projects_clean"
        proj_root.mkdir()
        gdir = self.tmp / "NTRaholic"
        (gdir / "Ntraholic_Data").mkdir(parents=True)
        (gdir / "Ntraholic.exe").write_bytes(b"MZ" + b"\x00" * 50)
        gdir_v2 = self.tmp / "SampleRPG" / "data"
        gdir_v2.mkdir(parents=True)
        (gdir_v2.parent / "SampleRPG.exe").write_bytes(b"MZ" + b"\x00" * 50)

        # 残留无 meta.json 空壳目录，在清空最后一个项目时应一并清除
        orphan = proj_root / "p_b0"
        orphan.mkdir()
        (orphan / "cache.db").write_bytes(b"")

        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p = project_mod.open_or_create_project(str(gdir), "unity")
            self.assertIsNotNone(p.stats()["chinese_localization"])
            self.assertEqual(p.meta.get("original_title"), "NTRaholic")
            self.assertEqual(p.meta.get("title_zh"), "")
            self.assertTrue(p.meta.get("exe_path", "").endswith("Ntraholic.exe"))

            # 多版本归并自动解析结构目录名与主程序 exe_path，不置空
            inst2 = p.add_or_update_installation(str(gdir_v2), engine="rpgmaker", activate=True)
            self.assertTrue(inst2["exe_path"].endswith("SampleRPG.exe"))
            self.assertTrue(p.meta["exe_path"].endswith("SampleRPG.exe"))

            cat = GameCatalog(default_catalog_path(str(proj_root)))
            cat.record_from_project(p)
            self.assertEqual(cat.count(), 1)

            res = purge_deleted_project(p, projects_dir=str(proj_root))
            self.assertTrue(res["library_empty"])
            self.assertEqual(res["catalog_removed"], 1)
            self.assertEqual(cat.count(), 0)
            self.assertFalse(orphan.exists())

    def test_scrape_matcher_rejects_spinoff_and_name_parser_cleanups(self):
        from core.library.name_parser import parse_release_name

        # NTRaholic 本篇严禁错配 Steam 上的 NTRaholic SS 外传；清掃員伝説不错配 EX
        ev_ntr = evaluate_scrape_candidates(
            {"name": "NTRaholic", "original_title": "NTRaholic"},
            [{"source": "steam", "external_id": "999", "original_title": "NTRaholic SS", "title_zh": "NTR狂热 SS"}],
        )
        self.assertEqual(ev_ntr["status"], "needs_confirm")
        self.assertIsNone(ev_ntr["best"])

        ev_ex = evaluate_scrape_candidates(
            {"name": "清掃員伝説", "original_title": "清掃員伝説"},
            [{"source": "dlsite", "external_id": "RJ000001", "original_title": "清掃員伝説EX", "title_zh": "清洁工传说EX"}],
        )
        self.assertEqual(ev_ex["status"], "needs_confirm")

        # 避免 SIster 误拆为 S Ister；剔除末尾 8 位构建日期戳；剔除 Premium Bundle
        self.assertEqual(
            parse_release_name("Living With SIster Monochrome Fantasy")["canonical_name"],
            "Living With SIster Monochrome Fantasy",
        )
        self.assertEqual(
            parse_release_name("苍色之光与魔剑锻造师 25120703")["canonical_name"],
            "苍色之光与魔剑锻造师",
        )
        self.assertEqual(
            parse_release_name("Ride Me, Taxi Driver - Premium Bundle")["canonical_name"],
            "Ride Me, Taxi Driver",
        )

    def test_resolve_chinese_titles_keeps_matched_cover_and_steam_hashed_header(self):
        from core.library.metadata_scraper import scrape_steam
        from core.library.title_translator import resolve_chinese_titles
        from tests.test_cover_submission import _image

        # 1. Steam 2025+ 哈希路径 tiny_image 应调用 _fetch_steam_header_image 取真实高清头图，而非拼接会 404 的旧 header.jpg
        hashed_tiny = (
            "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3668560/"
            "86fdbdb48f3066257dc169605c12f402353e7759/capsule_231x87.jpg"
        )
        real_hdr = (
            "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3668560/"
            "abcdef0123456789abcdef0123456789abcdef01/header.jpg"
        )
        fake_store_zh = {"items": [{"id": 3668560, "name": "幸福岛幻想", "tiny_image": hashed_tiny}]}
        fake_store_en = {"items": [{"id": 3668560, "name": "Happy Island Fantasy", "tiny_image": hashed_tiny}]}
        with (
            patch("core.library.metadata_scraper._http_get_json", side_effect=[fake_store_zh, fake_store_en]),
            patch("core.library.metadata_scraper._fetch_steam_header_image", return_value=real_hdr) as mock_hdr,
        ):
            items = scrape_steam("Happy Island Fantasy", timeout=3.0)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["cover_url"], real_hdr)
            mock_hdr.assert_called_once()

        # 2. resolve_chinese_titles 在 L2 命中在线库时不得丢弃 cover_url
        proj_root = self.tmp / "projects_title_cov"
        proj_root.mkdir()
        gdir = self.tmp / "Immoral-Bathhouse"
        gdir.mkdir()
        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p = project_mod.open_or_create_project(str(gdir), "unity")
            p.save_meta(steam_app_id="3734630")
            matched_header = real_hdr.replace("/3668560/", "/3734630/")
            fake_agg = {
                "results": [
                    {
                        "source": "steam",
                        "external_id": "3734630",
                        "original_title": "Immoral Bathhouse",
                        "title_zh": "背德浴场",
                        "title_zh_kind": "official",
                        "cover_url": matched_header,
                    }
                ],
                "errors": {},
            }
            with (
                patch("core.library.title_translator.search_metadata", return_value=fake_agg),
                patch("core.library.metadata_scraper._urlopen_read", return_value=(_image(), "image/png", matched_header)) as mock_dl,
            ):
                res = resolve_chinese_titles([p], settings_cfg={}, force=False, use_online_db=True)
                self.assertEqual(p.meta.get("title_zh"), "背德浴场")
                self.assertEqual(res.get("covers_updated"), 1)
                mock_dl.assert_called_once()
                self.assertEqual(mock_dl.call_args.args[0].full_url, matched_header)
                self.assertTrue(Path(p.cover_path()).is_file())
                self.assertEqual(res["details"][0]["adopted_cover"]["file"], p.meta["cover"])

    def test_extra_scrapers_ymgal_booth_bing_and_routing(self):
        from core.library.extra_scrapers import scrape_bing_images, scrape_booth, scrape_ymgal
        from core.library.metadata_scraper import search_metadata

        p_ym = "https" + "://cdn.ymgal.games/archive/main/amaenbo.jpg"
        fake_ymgal_html = (
            f'<a class="game-view-card" title="あまえんぼ" href="/ga12345">'
            f'<img data-original="{p_ym}" /><h3>あまえんぼ</h3>'
            f'<span class="ant-tag ant-tag-pink">わるきゅ～れ</span></a>'
        )
        with patch("core.library.extra_scrapers._http_get_text_retry", return_value=fake_ymgal_html):
            ym = scrape_ymgal("あまえんぼ", timeout=2.0)
            self.assertEqual(len(ym), 1)
            self.assertEqual(ym[0]["source"], "ymgal")
            self.assertEqual(ym[0]["external_id"], "ga12345")
            self.assertEqual(ym[0]["cover_url"], p_ym)
            self.assertEqual(ym[0]["developer"], "わるきゅ～れ")

        p_bt = "https" + "://booth.pximg.net/items/98765/cover.jpg"
        fake_booth_html = (
            f'<li data-product-id="98765">'
            f'<a class="item-card__title-anchor" href="/ja/items/98765">BLACKSOULS II</a>'
            f'<div class="item-card__shop-name">Sushi Soft</div>'
            f'<img data-original="{p_bt}" /></li>'
        )
        with patch("core.library.extra_scrapers._http_get_text_retry", return_value=fake_booth_html):
            bt = scrape_booth("BLACKSOULS", timeout=2.0)
            self.assertEqual(len(bt), 1)
            self.assertEqual(bt[0]["source"], "booth")
            self.assertEqual(bt[0]["external_id"], "98765")
            self.assertEqual(bt[0]["cover_url"], p_bt)
            self.assertEqual(bt[0]["developer"], "Sushi Soft")

        p_bg = "https" + "://example.org/ntraholic_hd.jpg"
        fake_bing_html = f'<a class="iusc" m="{{&quot;murl&quot;:&quot;{p_bg}&quot;,&quot;t&quot;:&quot;NTRaholic CG&quot;,&quot;purl&quot;:&quot;&quot;}}"></a>'
        with patch("core.library.extra_scrapers._http_get_text_retry", return_value=fake_bing_html):
            bg = scrape_bing_images("NTRaholic", timeout=2.0)
            self.assertEqual(len(bg), 1)
            self.assertEqual(bg[0]["source"], "bing_img")
            self.assertEqual(bg[0]["cover_url"], p_bg)

        with (
            patch("core.library.extra_scrapers.scrape_ymgal", return_value=ym) as m_ym,
            patch("core.library.extra_scrapers.scrape_booth", return_value=bt) as m_bt,
            patch("core.library.extra_scrapers.scrape_bing_images", return_value=bg) as m_bg,
        ):
            agg = search_metadata(query="BLACKSOULS", sources=["ymgal", "booth", "bing_img"], timeout=2.0)
            m_ym.assert_called_once()
            m_bt.assert_called_once()
            m_bg.assert_called_once()
            srcs = {item["source"] for item in agg["results"]}
            self.assertEqual(srcs, {"ymgal", "booth", "bing_img"})


if __name__ == "__main__":
    unittest.main()
