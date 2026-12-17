"""B0 保留习惯译名，重新精翻全文 验收测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import project, translator
from core.common import load_json, save_json
from core.translation.name_enforcement import build_locked_name_hints, check_locked_names_in_line
from core.translation.name_locks import (
    confirm_name_locks,
    extract_name_candidates,
    load_name_locks,
    unlock_name_lock,
)
from core.translation.retranslate_preserve import (
    list_retranslate_snapshots,
    rollback_retranslate_snapshot,
    run_preserve_names_retranslate,
)
from server import app as server_app


class B0PreserveNamesTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project.Project("b0_sample")
        self.proj.save_meta(name="B0Game", engine="renpy", source_lang="ja")
        self.cfg = {"engine": "llm", "workers": 1, "rounds": 2, "google_fallback": False}
        self.model = self.enterContext(patch.object(translator, "call_llm_with_usage"))

    def _seed_scenes(self, scenes: list[dict], ui_items: list[dict] | None = None):
        save_json(self.proj.contexts_path, {"scenes": scenes})
        save_json(self.proj.ui_path, {"items": ui_items or []})

    def test_extract_candidates_readonly_conflicts_honorifics_and_dialogue_only(self):
        """只读提取候选：优先独立姓名键、识别多译名冲突、区分敬称/昵称、无姓名键标记待确认/手动补录。"""
        save_json(self.proj.glossary_path, [
            {"name": "美咲", "aliases": ["みーちゃん"]},
            {"name": "蒼太", "aliases": []},
        ])
        self._seed_scenes([{
            "scene_id": "ch1",
            "entries": [
                {"id": "1", "speaker": "美咲", "text": "おはよう。"},
                {"id": "2", "speaker": "蒼太", "text": "美咲が待ってるよ。"},
            ],
        }])
        old_json = self.tmp / "old_trans.json"
        old_json.write_text(json.dumps({
            "美咲": "美崎",
            "美咲さん": "美崎小姐",
            "みーちゃん": "小美",
            "美咲が待ってるよ。": "美崎正在进行等待。",
            "美咲は笑顔だ。": "美咲在微笑。",
            "美咲は走った。": "美咲跑了起来。",
            "蒼太が来た。": "苍太来了。",
        }, ensure_ascii=False), encoding="utf-8-sig")

        res = extract_name_candidates(self.proj, str(old_json))
        # 只读提取：不写入 name_locks.json 或 cache.db
        self.assertEqual(load_name_locks(self.proj), [])
        self.assertFalse(Path(self.proj.cache_db_path).exists())

        by_src = {c["src"]: c for c in res["candidates"]}
        # 美咲：既有独立键“美崎”，对白高频出现“美咲” -> 标记冲突并列出统计与例句
        self.assertEqual(by_src["美咲"]["status"], "conflict")
        self.assertEqual(by_src["美咲"]["suggested_dst"], "美崎")
        dsts = {v["dst"]: v["count"] for v in by_src["美咲"]["variants"]}
        self.assertIn("美崎", dsts)
        self.assertIn("美咲", dsts)
        # 敬称与昵称分别独立识别，不混同为全名
        self.assertEqual(by_src["美咲さん"]["kind"], "honorific")
        self.assertEqual(by_src["美咲さん"]["suggested_dst"], "美崎小姐")
        self.assertEqual(by_src["みーちゃん"]["kind"], "nickname")
        self.assertEqual(by_src["みーちゃん"]["suggested_dst"], "小美")
        # 蒼太：仅有单条对白、无独立姓名键 -> pending_manual 允许手动补录且附带来源例句
        self.assertEqual(by_src["蒼太"]["status"], "pending_manual")
        self.assertTrue(len(by_src["蒼太"]["examples"]) >= 1)

    def test_lock_protection_requires_explicit_unlock_to_rename(self):
        """已确认人名跨版本锁定，未显式解锁不可更名；解锁后可更名并同步 glossary/terms。"""
        save_json(self.proj.glossary_path, [{"name": "美咲", "zh": ""}])
        r1 = confirm_name_locks(self.proj, [
            {"src": "美咲", "dst": "美崎", "kind": "full_name", "character": "美咲"},
            {"src": "みーちゃん", "dst": "小美", "kind": "nickname", "character": "美咲"},
        ])
        self.assertEqual(r1["confirmed"], 2)
        self.assertEqual(load_json(self.proj.glossary_path)[0]["zh"], "美崎")
        self.assertEqual(load_json(self.proj.terms_path)["美咲"], "美崎")

        # 未解锁直接改名被拒绝
        r2 = confirm_name_locks(self.proj, [{"src": "美咲", "dst": "美咲"}])
        self.assertEqual(len(r2["locked_rejected"]), 1)
        self.assertEqual({x["src"]: x["dst"] for x in load_name_locks(self.proj)}["美咲"], "美崎")

        # 显式解锁后允许更名
        unlock_name_lock(self.proj, "美咲")
        r3 = confirm_name_locks(self.proj, [{"src": "美咲", "dst": "美纱"}])
        self.assertEqual(r3["confirmed"], 1)
        self.assertEqual({x["src"]: x["dst"] for x in load_name_locks(self.proj)}["美咲"], "美纱")

    def test_enforcement_detects_drift_retries_and_never_silently_passes(self):
        """验收核心样例：美咲->美崎；返回‘美咲在等你呢。’必须检出、定向重试，仍不一致则报冲突不静默通过。"""
        self._seed_scenes([{
            "scene_id": "ch1",
            "entries": [
                {"id": "1", "speaker": "蒼太", "text": "美咲が待ってるよ。"},
                {"id": "2", "speaker": "美咲", "text": "おはよう、[mc]！"},
            ],
        }])
        confirm_name_locks(self.proj, [
            {"src": "美咲", "dst": "美崎", "kind": "full_name", "character": "美咲"},
        ])
        # 1) 第一次返回错误译名“美咲在等你呢。”，定向重试时返回正确“美崎在等你呢。”；
        #    第 2 句说话人是美咲但原文未提名，不要求对白塞入“美崎”，且保留控制符 [mc]
        self.model.side_effect = [
            (json.dumps([
                {"id": "1", "dst": "美咲在等你呢。"},
                {"id": "2", "dst": "早上好，[mc]！"},
            ], ensure_ascii=False), {}),
            (json.dumps([
                {"id": "1", "dst": "美崎在等你呢。"},
            ], ensure_ascii=False), {}),
        ]
        res = translator.translate_project(self.proj, {**self.cfg, "rounds": 2})
        self.assertEqual(res["translated"], 2)
        self.assertEqual(res["failed"], 0)
        self.assertEqual(res["name_conflicts"], [])
        self.assertEqual(self.proj.get_cached("美咲が待ってるよ。"), "美崎在等你呢。")
        self.assertEqual(self.proj.get_cached("おはよう、[mc]！"), "早上好，[mc]！")
        # 验证第二次调用携带了精确纠错 last_error
        retry_payload = json.loads(self.model.call_args_list[1].args[1][-1]["content"])
        self.assertIn("美崎", retry_payload["lines"][0]["last_error"])

        # 2) 模型顽固返回“美咲在等你呢。” -> 绝不静默通过，产出 name_conflicts 且不污染缓存
        self.proj.save_cache({})
        for row in self.proj.list_context_entries():
            self.proj.delete_context_entry(row["context_hash"])
        self.model.reset_mock()
        self.model.side_effect = None
        self.model.return_value = (json.dumps([
            {"id": "1", "dst": "美咲在等你呢。"},
            {"id": "2", "dst": "早上好，[mc]！"},
        ], ensure_ascii=False), {})
        res_fail = translator.translate_project(self.proj, {**self.cfg, "rounds": 2})
        self.assertTrue(res_fail["partial_failure"])
        self.assertEqual(res_fail["failed"], 1)
        self.assertEqual(len(res_fail["name_conflicts"]), 1)
        self.assertEqual(res_fail["name_conflicts"][0]["expected"], "美崎")
        self.assertEqual(res_fail["name_conflicts"][0]["actual"], "美咲在等你呢。")
        self.assertIsNone(self.proj.get_cached("美咲が待ってるよ。"))

    def test_ambiguous_common_word_honorific_nickname_narration_choice(self):
        """验证姓名栏、旁白、选项、昵称、敬称及同形普通词不误伤。"""
        locks = [
            {"src": "美咲", "dst": "美崎", "kind": "full_name", "locked": True},
            {"src": "美咲さん", "dst": "美崎小姐", "kind": "honorific", "locked": True},
            {"src": "みーちゃん", "dst": "小美", "kind": "nickname", "locked": True},
            {"src": "光", "dst": "小光", "kind": "full_name", "locked": True,
             "ambiguous_word": True, "avoid_common_words": ["太陽の光", "光る"]},
        ]
        # 敬称不误触发全名，昵称独立校验
        self.assertEqual(check_locked_names_in_line("美咲さん、ありがとう。", "美崎小姐，谢谢你。", locks), [])
        self.assertEqual(check_locked_names_in_line("みーちゃん、来て！", "小美，过来！", locks), [])
        self.assertTrue(check_locked_names_in_line("みーちゃん、来て！", "美崎，过来！", locks))
        # 同形普通词“太陽の光”不强塞“小光”，但独立姓名栏“光”必须译为“小光”
        self.assertEqual(check_locked_names_in_line("太陽の光が眩しい。", "阳光真刺眼。", locks), [])
        self.assertTrue(check_locked_names_in_line("光", "阿光", locks))
        self.assertEqual(check_locked_names_in_line("光", "小光", locks), [])
        # 说话人未在台词中提及时，不要求台词出现说话人译名
        self.assertEqual(check_locked_names_in_line("行こうか。", "我们走吧。", locks, speaker="美咲"), [])
        # 旁白/选项/说话人提示构建
        hints = build_locked_name_hints([
            {"speaker": "美咲", "type": "dialogue", "text": "行こうか。"},
            {"type": "choice", "text": "みーちゃんを追う"},
        ], locks)
        self.assertEqual(hints["美咲"], "美崎")
        self.assertEqual(hints["みーちゃん"], "小美")

    def test_preserve_names_retranslate_no_old_style_locks_preserved_incremental_and_rollback(self):
        """保留旧人名重译全文：不传旧正文范例、保留人工锁定整句、新增章节沿用、增量不重写、可切回旧包。"""
        self._seed_scenes([
            {
                "scene_id": "ch1",
                "entries": [
                    {"id": "1", "speaker": "蒼太", "text": "美咲が待ってるよ。"},
                    {"id": "2", "speaker": "美咲", "text": "ロック済みの台詞。"},
                ],
            },
            {
                "scene_id": "ch2",
                "entries": [
                    {"id": "3", "speaker": "蒼太", "text": "美咲はどこ？"},
                ],
            },
        ])
        # 旧机翻正文 + 人工锁定整句
        self.proj.update_cache({"美咲が待ってるよ。": "美崎正在进行等待。"}, source="imported", status="auto")
        self.proj.update_cache({"ロック済みの台詞。": "玩家人工精校过的台词。"}, source="manual", status="locked")
        confirm_name_locks(self.proj, [{"src": "美咲", "dst": "美崎", "kind": "full_name", "character": "美咲"}])

        # 仅重译 ch1（范围模式），默认 keep_old_style=False
        self.model.return_value = (json.dumps([{"id": "1", "dst": "美崎在等你呢。"}], ensure_ascii=False), {})
        res = run_preserve_names_retranslate(
            self.proj, self.cfg, keep_old_style=False, scope_scenes=["ch1"],
        )
        self.assertEqual(res["translated"], 1)
        self.assertTrue(res["previous_snapshot_id"])
        # 验证旧正文未作为 old_dst 风格范例传入 prompt
        sent_payload = json.loads(self.model.call_args.args[1][-1]["content"])
        self.assertNotIn("old_dst", sent_payload["lines"][0])
        self.assertEqual(sent_payload["locked_names"]["美咲"], "美崎")
        # 人工锁定整句保持原样
        self.assertEqual(self.proj.get_cached("美咲が待ってるよ。"), "美崎在等你呢。")
        self.assertEqual(self.proj.get_cached("ロック済みの台詞。"), "玩家人工精校过的台词。")

        # 增量模式仅处理 ch2（新增章节无旧译文），ch1 已精翻句子不重写
        self.model.reset_mock()
        self.model.return_value = (json.dumps([{"id": "1", "dst": "美崎在哪儿？"}], ensure_ascii=False), {})
        res2 = run_preserve_names_retranslate(
            self.proj, self.cfg, incremental=True, scope_scenes=["ch1", "ch2"],
        )
        self.assertEqual(res2["translated"], 1)
        sent2 = json.loads(self.model.call_args.args[1][-1]["content"])
        self.assertEqual(sent2["scene"], "ch2")
        self.assertEqual(self.proj.get_cached("美咲はどこ？"), "美崎在哪儿？")

        # 切回首次重译前的旧包快照 -> 还原旧正文“美崎正在进行等待。”
        snaps = list_retranslate_snapshots(self.proj)
        self.assertGreaterEqual(len(snaps), 1)
        rb = rollback_retranslate_snapshot(self.proj, snapshot_id=res["previous_snapshot_id"])
        self.assertTrue(rb["ok"])
        self.assertEqual(self.proj.get_cached("美咲が待ってるよ。"), "美崎正在进行等待。")
        self.assertEqual(self.proj.get_cached("ロック済みの台詞。"), "玩家人工精校过的台词。")

    def test_http_endpoints_for_name_locks_and_retranslate_rollback(self):
        """验证 B0 HTTP 路由端到端：extract / confirm / get / unlock / snapshots。"""
        save_json(self.proj.glossary_path, [{"name": "美咲", "zh": ""}])
        old_json = self.tmp / "http_old.json"
        old_json.write_text(json.dumps({"美咲": "美崎"}, ensure_ascii=False), encoding="utf-8")

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))

        def req(method, path, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        pid = self.proj.id
        st, ext = req("POST", f"/api/projects/{pid}/name-locks-extract", {"path": str(old_json)})
        self.assertEqual(st, 200)
        self.assertEqual(ext["extraction"]["candidates"][0]["suggested_dst"], "美崎")

        st, conf = req("POST", f"/api/projects/{pid}/name-locks-confirm", {
            "items": [{"src": "美咲", "dst": "美崎", "kind": "full_name", "character": "美咲"}],
        })
        self.assertEqual(st, 200)
        self.assertEqual(conf["result"]["confirmed"], 1)

        st, lst = req("GET", f"/api/projects/{pid}/name-locks")
        self.assertEqual(st, 200)
        self.assertEqual(lst["locks"][0]["dst"], "美崎")

        st, unl = req("POST", f"/api/projects/{pid}/name-locks-unlock", {"src": "美咲"})
        self.assertEqual(st, 200)
        self.assertFalse(unl["result"]["locks"][0]["locked"])
