"""B4 翻译记忆分层复用与版本历史验收测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import core.library.project as project_mod
from core.library.translation_memory import (
    apply_tm_reuse,
    lookup_tiered_memory,
    preview_project_tm_reuse,
    record_to_translation_memory,
    sync_project_to_tm,
)
from core.library.version_history import (
    diff_entry_versions,
    get_entry_history,
    list_history_batches,
    record_batch_revisions,
    undo_entry_revision,
    undo_history_batch,
)
from core.common import save_json
from server import app as server_app


class B4MemoryAndHistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))

        # 项目 1（系列初代）、项目 2（同系列续作）、项目 3（无关全局项目）
        self.p_series1 = project_mod.Project("moon_1")
        self.p_series1.save_meta(name="Moon", original_title="Moon", developer="Studio Luna", engine="renpy")

        self.p_series2 = project_mod.Project("moon_2")
        self.p_series2.save_meta(name="Moon 2", original_title="Moon 2", developer="Studio Luna", engine="renpy")

        self.p_other = project_mod.Project("other_game")
        self.p_other.save_meta(name="Other", original_title="Other", developer="OtherDev", engine="renpy")

    def test_tiered_reuse_priority_and_short_polysemous_scene_confirm(self):
        """验证 project > series > global 分层优先级，以及短句与多义词强制结合场景确认。"""
        long_series = "放課後に屋上で星を見ながら約束したよね。"
        long_global = "システム設定を初期化してもよろしいですか？"
        short_line = "はい。"
        poly_line = "これからずっと一緒だよ、約束する。"

        # 写入全局库与系列库
        record_to_translation_memory(
            self.p_other,
            {long_series: "全局旧译文", long_global: "确定要初始化系统设置吗？", poly_line: "以后一直在一起，拉钩。"},
            source="llm",
        )
        record_to_translation_memory(
            self.p_series1,
            {long_series: "放学后我们在天台看着星星约定好了吧。", poly_line: "今后也会永远在一起，我保证。"},
            source="manual",
        )
        # 短句在两个不同场景有不同译法
        record_to_translation_memory(self.p_series1, {short_line: "是的。"}, source="manual", scene_id="s_answer", speaker="美咲")
        record_to_translation_memory(self.p_series1, {short_line: "给你。"}, source="manual", scene_id="s_give", speaker="美咲")

        # 1) 同系列优先于全局，长句单义直接命中且无需人工确认
        hit_series = lookup_tiered_memory(self.p_series2, long_series)
        self.assertTrue(hit_series["matched"])
        self.assertEqual(hit_series["best"]["scope"], "series")
        self.assertEqual(hit_series["best"]["dst"], "放学后我们在天台看着星星约定好了吧。")
        self.assertEqual(hit_series["best"]["source_project_id"], "moon_1")
        # 全局另有不同译文 -> 多义标记为 True，若只查 series 层则单义无需确认
        hit_series_only = lookup_tiered_memory(self.p_series2, long_series, scopes=("series",))
        self.assertFalse(hit_series_only["needs_confirm"])

        # 2) 全局层长句单义可直接复用
        hit_global = lookup_tiered_memory(self.p_series2, long_global)
        self.assertTrue(hit_global["matched"])
        self.assertEqual(hit_global["best"]["scope"], "global")
        self.assertFalse(hit_global["needs_confirm"])

        # 3) 短句「はい。」与多义句必须触发 needs_confirm，并给出带场景/来源的候选列表
        hit_short = lookup_tiered_memory(self.p_series2, short_line)
        self.assertTrue(hit_short["is_short"])
        self.assertTrue(hit_short["is_polysemous"])
        self.assertTrue(hit_short["needs_confirm"])
        self.assertIn("是的。", hit_short["distinct_translations"])
        self.assertIn("给你。", hit_short["distinct_translations"])

        hit_poly = lookup_tiered_memory(self.p_series2, poly_line)
        self.assertTrue(hit_poly["is_polysemous"])
        self.assertTrue(hit_poly["needs_confirm"])

        # 4) 项目级预览自动区分 auto_reusable 与 needs_confirm
        save_json(self.p_series2.contexts_path, {
            "scenes": [{"scene_id": "ch1", "entries": [
                {"id": "1", "speaker": "美咲", "text": long_global},
                {"id": "2", "speaker": "美咲", "text": short_line},
                {"id": "3", "speaker": "美咲", "text": poly_line},
            ]}]
        })
        save_json(self.p_series2.ui_path, {"items": []})
        prev = preview_project_tm_reuse(self.p_series2)
        self.assertEqual([x["src"] for x in prev["auto_reusable"]], [long_global])
        self.assertEqual({x["src"] for x in prev["needs_confirm"]}, {short_line, poly_line})

        # 5) 应用记忆复用并整批撤销
        applied = apply_tm_reuse(self.p_series2, [
            {"src": long_global, "dst": "确定要初始化系统设置吗？", "scope": "global"},
            {"src": short_line, "dst": "是的。", "scope": "series"},
        ])
        self.assertEqual(applied["applied"], 2)
        self.assertTrue(applied["batch_id"])
        self.assertEqual(self.p_series2.get_cached(short_line), "是的。")

        undone = undo_history_batch(self.p_series2, applied["batch_id"])
        self.assertTrue(undone["ok"])
        self.assertIsNone(self.p_series2.get_cached(short_line))
        self.assertIsNone(self.p_series2.get_cached(long_global))

    def test_entry_version_history_diff_single_undo_and_batch_undo(self):
        """验证单句来源查询、版本对比、恢复到指定版本、单句撤销与整批撤销。"""
        s1 = "おはよう、美咲！"
        s2 = "また明日ね。"
        self.p_series1.update_cache({s1: "早安，美咲！", s2: "明天见。"}, source="llm", status="auto")
        b1 = record_batch_revisions(
            self.p_series1,
            [
                {"src": s1, "old_dst": None, "new_dst": "早安，美咲！", "new_source": "llm", "new_status": "auto"},
                {"src": s2, "old_dst": None, "new_dst": "明天见。", "new_source": "llm", "new_status": "auto"},
            ],
            action="translate", label="初翻批次", source="llm",
        )
        self.assertTrue(b1)

        # 第二次修改 s1（人工精校）
        self.p_series1.update_cache({s1: "早上好，美崎！"}, source="manual", status="locked")
        record_batch_revisions(
            self.p_series1,
            [{"src": s1, "old_dst": "早安，美咲！", "new_dst": "早上好，美崎！",
              "old_source": "llm", "new_source": "manual", "old_status": "auto", "new_status": "locked"}],
            action="manual_edit", label="人工精校", source="manual",
        )

        hist = get_entry_history(self.p_series1, s1)
        self.assertEqual(hist["current"]["dst"], "早上好，美崎！")
        self.assertEqual(hist["current"]["source"], "manual")
        self.assertEqual(len(hist["revisions"]), 2)

        # 版本对比
        r_new, r_old = hist["revisions"][0]["rev_id"], hist["revisions"][1]["rev_id"]
        diff = diff_entry_versions(self.p_series1, s1, from_rev_id=r_old, to_rev_id=r_new)
        self.assertTrue(diff["changed"])
        self.assertEqual(diff["from_dst"], "早安，美咲！")
        self.assertEqual(diff["to_dst"], "早上好，美崎！")
        self.assertTrue(any(op["op"] != "equal" for op in diff["ops"]))

        # 单句撤销 -> 回到“早安，美咲！”且取消锁定
        u1 = undo_entry_revision(self.p_series1, s1)
        self.assertEqual(u1["restored_dst"], "早安，美咲！")
        self.assertEqual(self.p_series1.get_cached(s1), "早安，美咲！")
        self.assertNotIn(s1, self.p_series1.get_locked_keys())

        # 恢复到指定修订版（人工精校版）
        u2 = undo_entry_revision(self.p_series1, s1, to_rev_id=r_new)
        self.assertEqual(u2["restored_dst"], "早上好，美崎！")
        self.assertIn(s1, self.p_series1.get_locked_keys())

        # 整批撤销列表可查
        batches = list_history_batches(self.p_series1)
        self.assertGreaterEqual(len(batches), 3)

    def test_http_endpoints_for_tm_and_history(self):
        """验证 HTTP 路由：live-override 自动记历史与 TM -> tm-sync/preview/apply -> history-entry/diff/undo。"""
        self.p_series1.update_cache({"長い台詞のサンプルです。": "这是一句很长的示例台词。"}, source="manual", status="locked")
        save_json(self.p_series2.contexts_path, {
            "scenes": [{"scene_id": "s1", "entries": [{"id": "1", "text": "長い台詞のサンプルです。"}]}]
        })
        save_json(self.p_series2.ui_path, {"items": []})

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

        # 同步项目 1 到记忆库
        st, sres = req("POST", f"/api/projects/{self.p_series1.id}/tm-sync", {})
        self.assertEqual(st, 200)
        self.assertEqual(sres["result"]["entries_synced"], 1)

        # 项目 2 预览并应用同系列记忆
        st, prev = req("POST", f"/api/projects/{self.p_series2.id}/tm-preview", {})
        self.assertEqual(st, 200)
        self.assertEqual(prev["preview"]["counts"]["auto_reusable"], 1)

        st, app_res = req("POST", f"/api/projects/{self.p_series2.id}/tm-apply", {
            "items": [{"src": "長い台詞のサンプルです。", "dst": "这是一句很长的示例台词。", "scope": "series"}],
        })
        self.assertEqual(st, 200)
        bid = app_res["result"]["batch_id"]

        # live-override 修改该句，自动记录版本历史
        st, ov = req("POST", f"/api/projects/{self.p_series2.id}/live-override", {
            "src": "長い台詞のサンプルです。", "dst": "这是人工精修后的长句示例。",
        })
        self.assertEqual(st, 200)

        # 查询单句历史与 diff
        st, hdata = req("GET", f"/api/projects/{self.p_series2.id}/history-entry?src=%E9%95%B7%E3%81%84%E5%8F%B0%E8%A9%9E%E3%81%AE%E3%82%B5%E3%83%B3%E3%83%97%E3%83%AB%E3%81%A7%E3%81%99%E3%80%82")
        self.assertEqual(st, 200)
        self.assertEqual(len(hdata["revisions"]), 2)

        st, ddata = req("POST", f"/api/projects/{self.p_series2.id}/history-diff", {
            "src": "長い台詞のサンプルです。",
        })
        self.assertEqual(st, 200)
        self.assertTrue(ddata["diff"]["changed"])

        # 单句撤销 + 整批撤销
        st, ue = req("POST", f"/api/projects/{self.p_series2.id}/history-undo-entry", {
            "src": "長い台詞のサンプルです。",
        })
        self.assertEqual(st, 200)
        self.assertEqual(ue["result"]["restored_dst"], "这是一句很长的示例台词。")

        st, ub = req("POST", f"/api/projects/{self.p_series2.id}/history-undo-batch", {"batch_id": bid})
        self.assertEqual(st, 200)
        self.assertTrue(ub["result"]["ok"])
        self.assertIsNone(self.p_series2.get_cached("長い台詞のサンプルです。"))
