"""C1 批量刮削防混淆续作/FD/重制版、预览确认、撤销与保留手工字段验收测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import core.library.analytics as analytics_mod
import core.library.batch_scrape as batch_mod
import core.library.project as project_mod
from core.library.scrape_matcher import evaluate_scrape_candidates
from server import app as server_app


def _fake_download_cover(proj, url, timeout=8.0):
    dst = os.path.join(proj.dir, "cover.png")
    with open(dst, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + url.encode("utf-8"))
    proj.save_meta(cover="cover.png")
    return "cover.png"


class C1BatchScrapeMatchingTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))

    def test_moon2_never_inherits_moon_base_cover_or_cross_merges(self):
        """离线回归样例：Moon 2 标题绝不能搭配 Moon 本篇封面。"""
        target = {"name": "Moon 2", "original_title": "Moon 2", "developer": "Studio Luna"}
        results = [
            {
                "source": "steam",
                "external_id": "1002",
                "title_zh": "月之物语 2",
                "title_zh_kind": "official",
                "title_zh_locale": "zh-CN",
                "original_title": "Moon 2",
                "developer": "Studio Luna",
                "cover_url": "",
            },
            {
                "source": "vndb",
                "title_zh": "月之物语",
                "original_title": "Moon",
                "developer": "Studio Luna",
                "cover_url": "https://img.example/moon_base_cover.jpg",
            },
        ]
        # 1) 带目标元数据校验
        ev = evaluate_scrape_candidates(target, results)
        self.assertEqual(ev["status"], "matched")
        self.assertEqual(ev["best"]["title_zh"], "月之物语 2")
        self.assertEqual(ev["best"]["cover_url"], "")
        self.assertEqual(len(ev["conflicts"]), 1)
        self.assertIn("续作标识不一致", ev["conflicts"][0]["reasons"][0])

        # 2) 直接调用历史入口 _pick_best_candidate 同样禁止跨作品拼接封面
        self.assertIsNone(analytics_mod._pick_best_candidate(results, has_rj=False))
        picked = analytics_mod._pick_best_candidate(results, has_rj=False, target_meta=target)
        self.assertEqual(picked["original_title"], "Moon 2")
        self.assertEqual(picked["cover_url"], "")

        # 3) 同作品不同来源（同为 Moon 2）可以正常补齐封面
        results_same = results + [{
            "source": "vndb",
            "title_zh": "",
            "original_title": "Moon II",
            "developer": "Studio Luna",
            "cover_url": "https://img.example/moon2_cover.jpg",
        }]
        ev2 = evaluate_scrape_candidates(target, results_same)
        self.assertEqual(ev2["status"], "matched")
        self.assertEqual(ev2["best"]["title_zh"], "月之物语 2")
        self.assertEqual(ev2["best"]["cover_url"], "https://img.example/moon2_cover.jpg")

    def test_distinguishes_base_sequel_fd_remake_developer_and_rj_code(self):
        """验收覆盖：本篇、续作、FD、重制版、开发商不同与作品编号不同均拦截为待确认。"""
        cases = [
            (
                "本篇 vs 续作",
                {"original_title": "Moon", "developer": "Luna"},
                [{"source": "vndb", "original_title": "Moon 2", "title_zh": "月2", "developer": "Luna"}],
                "续作标识不一致",
            ),
            (
                "本篇 vs FD",
                {"original_title": "Moon", "developer": "Luna"},
                [{"source": "vndb", "original_title": "Moon After Story", "title_zh": "月 FD", "developer": "Luna"}],
                "版本类型不一致",
            ),
            (
                "FD vs 重制版",
                {"original_title": "Moon FD", "developer": "Luna"},
                [{"source": "bangumi", "original_title": "Moon HD Remaster", "title_zh": "月 重制版", "developer": "Luna"}],
                "版本类型不一致",
            ),
            (
                "本篇 vs 重制版",
                {"original_title": "Moon", "developer": "Luna"},
                [{"source": "bangumi", "original_title": "Moon 完全版", "title_zh": "月 完全版", "developer": "Luna"}],
                "版本类型不一致",
            ),
            (
                "同名不同开发商",
                {"original_title": "Moon", "developer": "Studio Alpha"},
                [{"source": "vndb", "original_title": "Moon", "title_zh": "月", "developer": "Studio Beta"}],
                "开发商/社团不一致",
            ),
            (
                "作品编号冲突",
                {"original_title": "Moon", "rj_code": "RJ111111"},
                [{"source": "dlsite", "original_title": "Moon", "rj_code": "RJ222222"}],
                "作品编号不同",
            ),
        ]
        for label, target, cands, expected_reason in cases:
            with self.subTest(label=label):
                ev = evaluate_scrape_candidates(target, cands, has_rj=bool(target.get("rj_code")))
                self.assertEqual(ev["status"], "needs_confirm")
                self.assertIsNone(ev["best"])
                self.assertTrue(any(expected_reason in r for r in ev["candidates"][0]["reasons"]))

        # 同 RJ 编号即使副标题略有差异也确认为同一作品
        ev_rj = evaluate_scrape_candidates(
            {"name": "Moon v1.02", "rj_code": "RJ123456"},
            [{"source": "dlsite", "rj_code": "RJ123456", "original_title": "Moon 正式版", "developer": "Luna"}],
            has_rj=True,
        )
        self.assertEqual(ev_rj["status"], "matched")
        self.assertEqual(ev_rj["best"]["developer"], "Luna")

    def test_batch_preview_preserves_manual_fields_and_undo_restores_all(self):
        """批量操作可只读预览、保留手工字段并支持完整撤销。"""
        # p1: 已有手工中文译名，只缺开发商与封面 -> 必须保留手工译名
        p1 = project_mod.Project("g_moon2")
        p1.save_meta(
            name="Moon 2", original_title="Moon 2", steam_app_id="1002",
            title_zh="我的手工译名", title_zh_kind="manual", engine="renpy",
        )

        # p2: 仅搜到 FD 冲突候选 -> 预览标记 needs_confirm，绝不自动写入
        p2 = project_mod.Project("g_moon_base")
        p2.save_meta(name="Moon", original_title="Moon", engine="renpy")

        def fake_search(query="", rj_code="", sources=None, catalog=None, timeout=8.0):
            if "2" in query:
                return {
                    "results": [{
                        "source": "steam",
                        "external_id": "1002",
                        "original_title": "Moon 2",
                        "title_zh": "外部译名不应覆盖手工",
                        "title_zh_kind": "official",
                        "title_zh_locale": "zh-CN",
                        "developer": "Studio Luna",
                        "cover_url": "https://img.example/moon2.png",
                    }],
                    "errors": {},
                }
            return {
                "results": [{
                    "source": "vndb",
                    "original_title": "Moon ファンディスク",
                    "title_zh": "月之物语 FD",
                    "developer": "Studio Luna",
                    "cover_url": "https://img.example/moon_fd.png",
                }],
                "errors": {},
            }

        # 1) 只读预览：零写入
        prev = batch_mod.preview_batch_scrape([p1, p2], only_missing=True, apply_cover=True, search_fn=fake_search)
        self.assertEqual(prev["ready"], 1)
        self.assertEqual(prev["needs_confirm"], 1)
        self.assertEqual(p1.meta.get("developer", ""), "")
        self.assertFalse(bool(p1.cover_path()))
        self.assertEqual(p2.meta.get("title_zh", ""), "")

        # 确认预览提案中不包含已被手工填写的 title_zh
        by_pid = {it["project_id"]: it for it in prev["items"]}
        self.assertNotIn("title_zh", by_pid[p1.id]["proposed"])
        self.assertEqual(by_pid[p1.id]["proposed"]["developer"], "Studio Luna")

        # 2) 应用 ready 项（跳过 needs_confirm 的 p2）
        applied = batch_mod.apply_batch_scrape_plan(
            {p1.id: p1, p2.id: p2},
            [{"project_id": p1.id, "candidate": by_pid[p1.id]["selected"]}],
            apply_cover=True,
            download_fn=_fake_download_cover,
        )
        self.assertEqual(applied["updated"], 1)
        self.assertTrue(applied["batch_id"])
        self.assertEqual(p1.meta["title_zh"], "我的手工译名")
        self.assertEqual(p1.meta["title_zh_kind"], "manual")
        self.assertEqual(p1.meta["developer"], "Studio Luna")
        self.assertTrue(bool(p1.cover_path()))
        self.assertEqual(p2.meta.get("title_zh", ""), "")

        # 3) 撤销批量刮削 -> p1 还原回原有手工字段并删除新增封面
        undone = batch_mod.undo_batch_scrape(applied["batch_id"])
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["restored"], 1)
        self.assertEqual(p1.meta["title_zh"], "我的手工译名")
        self.assertEqual(p1.meta["title_zh_kind"], "manual")
        self.assertEqual(p1.meta.get("developer", ""), "")
        self.assertFalse(bool(p1.cover_path()))
        self.assertFalse(os.path.exists(os.path.join(p1.dir, "cover.png")))

    def test_http_batch_scrape_preview_apply_history_and_undo(self):
        """验证 HTTP 路由端到端：preview -> apply -> history -> undo。"""
        p1 = project_mod.Project("http_c1")
        p1.save_meta(
            name="Starlight Remake", original_title="Starlight Remake", steam_app_id="1003", engine="unity",
        )

        fake_search = {
            "results": [{
                "source": "steam",
                "external_id": "1003",
                "original_title": "Starlight Remake",
                "title_zh": "星光重制版",
                "title_zh_kind": "official",
                "title_zh_locale": "zh-CN",
                "developer": "NovaSoft",
                "cover_url": "",
            }],
            "errors": {},
        }

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def req(method, path, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        with patch.object(batch_mod, "search_metadata", return_value=fake_search):
            st, prev = req("POST", "/api/library/batch-scrape/preview", {"only_missing": True, "apply_cover": False})
            self.assertEqual(st, 200)
            self.assertEqual(prev["preview"]["ready"], 1)
            sel = prev["preview"]["items"][0]["selected"]

            st, app_res = req("POST", "/api/library/batch-scrape/apply", {
                "items": [{"project_id": p1.id, "candidate": sel}],
                "apply_cover": False,
            })
            self.assertEqual(st, 200)
            bid = app_res["result"]["batch_id"]
            self.assertEqual(p1.meta["title_zh"], "星光重制版")
            self.assertEqual(p1.meta["title_zh_kind"], "official")
            self.assertEqual(p1.meta["title_zh_source"], "steam")

            st, hist = req("GET", "/api/library/batch-scrape/history")
            self.assertEqual(st, 200)
            self.assertEqual(hist["history"][0]["batch_id"], bid)

            st, undo_res = req("POST", "/api/library/batch-scrape/undo", {"batch_id": bid})
            self.assertEqual(st, 200)
            self.assertEqual(undo_res["result"]["restored"], 1)
            self.assertEqual(p1.meta.get("title_zh", ""), "")

    def test_bangumi_short_title_mismatch_blocked_and_steam_priority(self):
        """实测回归：禁止《神彩の乙女》错配《神樹の館》、禁止 Self Defense Dojo 错配 Self Recurse。"""
        ev1 = evaluate_scrape_candidates(
            {"name": "神彩の乙女 ～売れすぎた彩視る商人～", "original_title": "神彩の乙女 ～売れすぎた彩視る商人～"},
            [{"source": "bangumi", "external_id": "7400", "original_title": "神樹の館", "title_zh": "神树之馆"}],
        )
        self.assertEqual(ev1["status"], "needs_confirm")
        self.assertIsNone(ev1["best"])

        ev2 = evaluate_scrape_candidates(
            {"name": "Self Defense Dojo", "original_title": "Self Defense Dojo"},
            [{"source": "bangumi", "external_id": "724568", "original_title": "Self Recurse", "title_zh": ""}],
        )
        self.assertEqual(ev2["status"], "needs_confirm")
        self.assertIsNone(ev2["best"])

        dusk_identity = {"original_title": "Dusk City", "developer": "Dusk Studio"}
        ev3 = evaluate_scrape_candidates(
            dusk_identity,
            [
                {
                    **dusk_identity, "source": "bangumi", "external_id": "1234",
                    "title_zh": "黄昏之城", "title_zh_kind": "community", "cover_url": "https://bgm/1.jpg",
                },
                {
                    **dusk_identity, "source": "steam", "external_id": "1004",
                    "title_zh": "暮色之城", "title_zh_kind": "official", "title_zh_locale": "zh-CN",
                    "cover_url": "https://steam/1.jpg",
                },
            ],
        )
        self.assertEqual(ev3["status"], "matched")
        self.assertEqual(len(ev3["accepted"]), 2)
        self.assertEqual(ev3["best"]["title_zh"], "暮色之城")
        self.assertEqual(ev3["best"]["title_zh_source"], "steam")
        self.assertEqual(ev3["best"]["cover_source"], "steam")

    def test_rpgm_encrypted_title_beats_icon_and_icon_marked_true(self):
        """RPG Maker 有加密标题图时优先解密标题图；仅剩 icon.png 时标 cover_is_icon=True。"""
        import io
        from PIL import Image
        from core.library.cover_extractor import RPGM_ENC_MAGIC, extract_and_save_auto_cover
        from core.project import open_or_create_project

        title, icon = io.BytesIO(), io.BytesIO()
        Image.effect_noise((480, 300), 60).save(title, format="PNG")
        Image.effect_noise((192, 192), 60).save(icon, format="PNG")
        # 1) 同时存在 icon/icon.png 与加密 titles1/Title.rpgmvp -> 优先还原加密标题图
        g1 = self.tmp / "rpgm_enc"
        (g1 / "www" / "icon").mkdir(parents=True)
        (g1 / "www" / "img" / "titles1").mkdir(parents=True)
        (g1 / "www" / "icon" / "icon.png").write_bytes(icon.getvalue())
        (g1 / "www" / "img" / "titles1" / "Title.rpgmvp").write_bytes(RPGM_ENC_MAGIC + b"\x00" * 24 + title.getvalue()[16:])
        p1 = open_or_create_project(str(g1), "rpgmaker")
        fname1 = extract_and_save_auto_cover(p1, str(g1))
        self.assertEqual(fname1, "cover.png")
        self.assertFalse(p1.meta.get("cover_is_icon"))
        self.assertEqual(Path(p1.cover_path()).read_bytes(), title.getvalue())

        # 2) 仅存在 icon/icon.png -> 兜底使用但必须标 cover_is_icon=True
        g2 = self.tmp / "rpgm_icon_only"
        (g2 / "www" / "icon").mkdir(parents=True)
        (g2 / "www" / "icon" / "icon.png").write_bytes(icon.getvalue())
        p2 = open_or_create_project(str(g2), "rpgmaker")
        fname2 = extract_and_save_auto_cover(p2, str(g2))
        self.assertEqual(fname2, "cover.png")
        self.assertTrue(p2.meta.get("cover_is_icon"))

    def test_parent_dir_and_container_dir_never_pollute_title_zh_and_low_conf_queues(self):
        """回归问题 61：严禁把父目录名（如 KotoDeck测试）当中文作品名，低置信结果留空并进待确认队列。"""
        from core.library.game_inspector import (
            detect_bundled_chinese,
            extract_local_chinese_title,
            is_polluted_dir_title,
        )
        from core.library.title_translator import resolve_chinese_titles

        # 1. 多款英文游戏位于「KotoDeck测试」父目录下：绝不能把父目录名写入 title_zh
        parent = self.tmp / "KotoDeck测试"
        games = []
        for name in ("ButterflySoup", "Nothing", "SkyAbove", "Digital", "ChristmasEve"):
            g = parent / name
            g.mkdir(parents=True)
            (g / f"{name}.exe").write_bytes(b"MZ")
            games.append(g)

        for g in games:
            self.assertEqual(extract_local_chinese_title(str(g), "generic"), "")
            p = project_mod.open_or_create_project(str(g), "generic")
            self.assertEqual(p.meta.get("title_zh", ""), "")
            self.assertTrue(is_polluted_dir_title("Koto Deck测试", str(g)))
            self.assertTrue(is_polluted_dir_title("KotoDeck测试", str(g)))

        # 中文测试合集父目录不误判内部英文游戏为自带官中
        zh_parent = self.tmp / "中文测试样本"
        for name in ("GameAlpha", "GameBeta"):
            d = zh_parent / name
            d.mkdir(parents=True)
            self.assertFalse(detect_bundled_chinese(str(d), "generic")["has_chinese"])

        # 2. 上游候选的父目录污染名被过滤，低置信候选进入待确认队列。
        p_bt = project_mod.open_or_create_project(str(games[0]), "renpy")

        ev_polluted = evaluate_scrape_candidates(
            {"name": "ButterflySoup", "original_title": "ButterflySoup", "game_dir": str(games[0])},
            [{"source": "local", "original_title": "ButterflySoup", "title_zh": "Koto Deck测试"}],
        )
        self.assertEqual(ev_polluted["status"], "needs_confirm")
        self.assertEqual(ev_polluted["candidates"][0]["title_zh"], "")

        low_conf_agg = {
            "results": [{
                "source": "bangumi",
                "external_id": "999",
                "original_title": "Butterfly Story",
                "title_zh": "蝴蝶物语",
                "developer": "OtherStudio",
                "cover_url": "",
            }],
            "errors": {},
        }
        with patch("core.library.title_translator.search_metadata", return_value=low_conf_agg):
            res = resolve_chinese_titles([p_bt], settings_cfg={}, use_online_db=True)
        # 低置信结果未自动写入中文译名，仍可人工核对。
        self.assertEqual(p_bt.meta.get("title_zh", ""), "")
        self.assertEqual(res["updated"], 0)
        self.assertEqual(res["needs_confirm"], 1)
        self.assertEqual(res["needs_confirm_items"][0]["project_id"], p_bt.id)
        self.assertEqual(res["needs_confirm_items"][0]["candidates"][0]["title_zh"], "蝴蝶物语")

        # 3. /api/library/auto-fill-covers 自动清洗历史残留的「Koto Deck测试」污染名
        p_bt.save_meta(title_zh="Koto Deck测试")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/api/library/auto-fill-covers", b"{}", {
            "X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json",
        })
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertGreaterEqual(data["result"]["titles_fixed"], 1)
        self.assertEqual(project_mod.Project(p_bt.id).meta.get("title_zh", ""), "")

