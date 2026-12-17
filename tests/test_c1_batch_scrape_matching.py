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
        results = [
            {
                "source": "bangumi",
                "title_zh": "月之物语 2",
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
        ev = evaluate_scrape_candidates({"name": "Moon 2", "original_title": "Moon 2"}, results)
        self.assertEqual(ev["status"], "matched")
        self.assertEqual(ev["best"]["title_zh"], "月之物语 2")
        self.assertEqual(ev["best"]["cover_url"], "")
        self.assertEqual(len(ev["conflicts"]), 1)
        self.assertIn("续作标识不一致", ev["conflicts"][0]["reasons"][0])

        # 2) 直接调用历史入口 _pick_best_candidate 同样禁止跨作品拼接封面
        picked = analytics_mod._pick_best_candidate(results, has_rj=False)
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
        ev2 = evaluate_scrape_candidates({"name": "Moon 2", "original_title": "Moon 2"}, results_same)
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
        p1.save_meta(name="Moon 2", original_title="Moon 2", title_zh="我的手工译名", engine="renpy")

        # p2: 仅搜到 FD 冲突候选 -> 预览标记 needs_confirm，绝不自动写入
        p2 = project_mod.Project("g_moon_base")
        p2.save_meta(name="Moon", original_title="Moon", engine="renpy")

        def fake_search(query="", rj_code="", sources=None, catalog=None, timeout=8.0):
            if "2" in query:
                return {
                    "results": [{
                        "source": "bangumi",
                        "original_title": "Moon 2",
                        "title_zh": "外部译名不应覆盖手工",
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
        self.assertEqual(p1.meta["developer"], "Studio Luna")
        self.assertTrue(bool(p1.cover_path()))
        self.assertEqual(p2.meta.get("title_zh", ""), "")

        # 3) 撤销批量刮削 -> p1 还原回原有手工字段并删除新增封面
        undone = batch_mod.undo_batch_scrape(applied["batch_id"])
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["restored"], 1)
        self.assertEqual(p1.meta["title_zh"], "我的手工译名")
        self.assertEqual(p1.meta.get("developer", ""), "")
        self.assertFalse(bool(p1.cover_path()))
        self.assertFalse(os.path.exists(os.path.join(p1.dir, "cover.png")))

    def test_http_batch_scrape_preview_apply_history_and_undo(self):
        """验证 HTTP 路由端到端：preview -> apply -> history -> undo。"""
        p1 = project_mod.Project("http_c1")
        p1.save_meta(name="Starlight Remake", original_title="Starlight Remake", engine="unity")

        fake_search = {
            "results": [{
                "source": "bangumi",
                "original_title": "Starlight Remake",
                "title_zh": "星光重制版",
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

            st, hist = req("GET", "/api/library/batch-scrape/history")
            self.assertEqual(st, 200)
            self.assertEqual(hist["history"][0]["batch_id"], bid)

            st, undo_res = req("POST", "/api/library/batch-scrape/undo", {"batch_id": bid})
            self.assertEqual(st, 200)
            self.assertEqual(undo_res["result"]["restored"], 1)
            self.assertEqual(p1.meta.get("title_zh", ""), "")
