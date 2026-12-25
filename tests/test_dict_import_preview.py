"""A1 现成词典匹配预览、安全导入与快照回滚验收测试。"""
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

from core.common import load_json, save_json
from core.library import project
from core.library.dict_import import (
    StalePreviewError,
    apply_dict_import,
    list_dict_snapshots,
    preview_dict_import,
    rollback_dict_import,
)
from server import app as server_app


def _dir_snapshot(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class DictImportPreviewTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project.Project("a1_sample")
        self.proj.save_meta(name="SampleVN", engine="renpy", source_lang="ja")

    def _seed_extracted(self, lines: list[str], ui_lines: list[str] | None = None):
        entries = [{"id": f"s-{i}", "text": t} for i, t in enumerate(lines)]
        save_json(self.proj.contexts_path, {"scenes": [{"id": "s1", "entries": entries}]})
        ui_items = [{"id": f"u-{i}", "text": t} for i, t in enumerate(ui_lines or [])]
        save_json(self.proj.ui_path, {"items": ui_items})

    def test_preview_and_cancel_are_strictly_zero_write(self):
        """预览与取消（不调用 apply）严格零写入：不建 cache.db、不改 glossary/terms。"""
        self._seed_extracted(["おはよう。", "美咲"])
        save_json(self.proj.glossary_path, [{"name": "美咲", "zh": ""}])
        save_json(self.proj.terms_path, {})
        pack = self.tmp / "bom_pack.json"
        pack.write_text(
            json.dumps({"おはよう。": "早上好。", "美咲": "美崎"}, ensure_ascii=False),
            encoding="utf-8-sig",
        )
        before = _dir_snapshot(Path(self.proj.dir))
        self.assertFalse(Path(self.proj.cache_db_path).exists())

        prev = preview_dict_import(self.proj, str(pack), mode="fill_blank")
        self.assertEqual(prev["counts"]["new"], 2)
        self.assertEqual(prev["counts"]["will_apply"], 2)
        self.assertEqual(prev["rates"]["dict_hit_rate"], 100.0)
        self.assertEqual(prev["rates"]["game_coverage_rate"], 100.0)

        # 取消操作：未调用 apply，项目目录字节级零变更
        self.assertFalse(Path(self.proj.cache_db_path).exists())
        self.assertEqual(before, _dir_snapshot(Path(self.proj.dir)))
        self.assertEqual(load_json(self.proj.glossary_path)[0]["zh"], "")
        self.assertEqual(load_json(self.proj.terms_path), {})

    def test_unextracted_shows_coverage_unknown_and_no_percentage(self):
        """未提取时显示覆盖率未知且分母为零不返回百分比，支持先提取再比对。"""
        pack = self.tmp / "unextracted.json"
        pack.write_text(json.dumps({"こんにちは": "你好"}, ensure_ascii=False), encoding="utf-8-sig")

        prev = preview_dict_import(self.proj, str(pack))
        self.assertTrue(prev["rates"]["coverage_unknown"])
        self.assertTrue(prev["rates"]["can_extract_first"])
        self.assertIsNone(prev["rates"]["dict_hit_rate"])
        self.assertIsNone(prev["rates"]["game_coverage_rate"])
        self.assertIn("覆盖率未知", prev["rates"]["coverage_notice"])

        # 先提取后再比对
        self._seed_extracted(["こんにちは", "さようなら"])
        prev2 = preview_dict_import(self.proj, str(pack))
        self.assertFalse(prev2["rates"]["coverage_unknown"])
        self.assertEqual(prev2["rates"]["dict_hit_rate"], 100.0)
        self.assertEqual(prev2["rates"]["game_coverage_before_rate"], 0.0)
        self.assertEqual(prev2["rates"]["game_coverage_rate"], 50.0)

    def test_full_classification_bom_newlines_tokens_and_rates(self):
        """覆盖 BOM、换行、占位符、全分类计数、逐条原因与双口径比率。"""
        self._seed_extracted([
            "こんにちは、[mc]！\n元気？",
            "同じ文です。",
            "機械翻訳の文。",
            "ロック済みの文。",
            "未翻訳の文。",
            "トークン異常の[hero]文。",
        ])
        self.proj.update_cache({"同じ文です。": "同一句话。", "機械翻訳の文。": "机翻旧文。"}, source="llm", status="auto")
        self.proj.update_cache({"ロック済みの文。": "人工锁定的译文。"}, source="manual", status="locked")
        self.proj.update_context_cache(
            [{"src": "機械翻訳の文。", "dst": "特定场景人工译文。", "scene_id": "s1", "speaker": "美咲"}],
            source="manual", status="locked",
        )

        # 同时包含 BOM、转义换行、同键重复、空译文、元数据、占位符缺失、未匹配
        raw = {
            "MTool_Meta_DO_NOT_REMOVE_VER": "1.0",
            "meta_obj": {"nested": True},
            "こんにちは、[mc]！\\n元気？": "你好，[mc]！\\n还好吗？",
            "こんにちは、[mc]！\r\n元気？": "你好，[mc]！\r\n还好吗？",
            "同じ文です。": "同一句话。",
            "機械翻訳の文。": "精修后的新译文。",
            "ロック済みの文。": "试图覆盖锁定项。",
            "別のゲームの文。": "别的游戏的句子。",
            "トークン異常の[hero]文。": "缺少占位符的译文。",
            "空の文。": "   ",
        }
        pack = self.tmp / "full.json"
        pack.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8-sig")

        # 默认只填空模式
        prev_fill = preview_dict_import(self.proj, str(pack), mode="fill_blank", limit=0)
        c = prev_fill["counts"]
        self.assertEqual(c["metadata"], 2)
        self.assertEqual(c["empty_translation"], 1)
        self.assertEqual(c["token_error"], 1)
        self.assertEqual(c["valid_entries"], 5)
        self.assertEqual(c["matched_valid"], 4)
        self.assertEqual(c["unmatched"], 1)
        self.assertEqual(c["new"], 1)
        self.assertEqual(c["same"], 1)
        self.assertEqual(c["conflict"], 1)
        self.assertEqual(c["locked"], 1)
        self.assertEqual(c["will_apply"], 1)
        self.assertEqual(c["context_manual_protected"], 1)
        # 词典命中率 4/5 = 80.0%，游戏覆盖率 应用前 3/6 = 50.0%，应用后 4/6 = 66.67%
        self.assertEqual(prev_fill["rates"]["dict_hit_rate"], 80.0)
        self.assertEqual(prev_fill["rates"]["game_coverage_before_rate"], 50.0)
        self.assertEqual(prev_fill["rates"]["game_coverage_rate"], 66.67)

        # 按类别查看逐条原因
        err_items = preview_dict_import(self.proj, str(pack), category="token_error")["items"]
        self.assertEqual(len(err_items), 1)
        self.assertIn("占位符", err_items[0]["reason"])

        # 显式选择替换已有机翻模式：conflict 变为 will_apply，但 locked 仍受保护
        prev_rep = preview_dict_import(self.proj, str(pack), mode="replace_machine", limit=0)
        self.assertEqual(prev_rep["counts"]["will_apply"], 2)
        self.assertEqual(prev_rep["counts"]["will_insert"], 1)
        self.assertEqual(prev_rep["counts"]["will_replace"], 1)
        self.assertEqual(prev_rep["counts"]["locked"], 1)

        # 应用替换模式并验证锁定项与上下文人工修改保持不变
        res = apply_dict_import(self.proj, str(pack), mode="replace_machine", preview_token=prev_rep["preview_token"])
        self.assertEqual(res["imported"], 2)
        self.assertEqual(self.proj.get_cached("こんにちは、[mc]！\n元気？"), "你好，[mc]！\n还好吗？")
        self.assertEqual(self.proj.get_cached("機械翻訳の文。"), "精修后的新译文。")
        self.assertEqual(self.proj.get_cached("ロック済みの文。"), "人工锁定的译文。")
        hit = self.proj.resolve_cached("機械翻訳の文。", scene_id="s1", speaker="美咲")
        self.assertEqual(hit["dst"], "特定场景人工译文。")
        self.assertEqual(hit["tier"], "context_locked")

    def test_rpgmaker_tokens_and_zlib_compressed_dicts(self):
        """验证 RPG Maker 控制符与单/双层 zlib 压缩词典。"""
        self.proj.save_meta(engine="rpgmaker")
        self._seed_extracted(["\\N[1]は剣を手に入れた！"])
        payload = json.dumps(
            {"\\N[1]は剣を手に入れた！": "\\N[1]获得了宝剑！"}, ensure_ascii=False
        ).encode("utf-8")
        for name, blob in (
            ("single.zlib", zlib.compress(payload)),
            ("double.zlib", zlib.compress(zlib.compress(payload))),
        ):
            p = self.tmp / name
            p.write_bytes(blob)
            prev = preview_dict_import(self.proj, str(p))
            self.assertEqual(prev["counts"]["new"], 1)
            self.assertEqual(prev["counts"]["token_error"], 0)

    def test_empty_pack_wrong_pack_same_name_diff_version_and_duplicate_import(self):
        """覆盖空包、错包、同名不同版本及重复导入。"""
        self._seed_extracted(["v1の台詞A", "v2で追加された台詞B"])

        # 空包：分母为零不显示百分比
        empty_pack = self.tmp / "empty.json"
        empty_pack.write_text("{}", encoding="utf-8")
        prev_empty = preview_dict_import(self.proj, str(empty_pack))
        self.assertEqual(prev_empty["counts"]["valid_entries"], 0)
        self.assertIsNone(prev_empty["rates"]["dict_hit_rate"])
        self.assertEqual(prev_empty["rates"]["game_coverage_rate"], 0.0)

        # 错包：完全不匹配，零写入
        wrong_pack = self.tmp / "wrong.json"
        wrong_pack.write_text(json.dumps({"完全に別の作品": "完全不同的作品"}, ensure_ascii=False), encoding="utf-8")
        prev_wrong = preview_dict_import(self.proj, str(wrong_pack))
        self.assertEqual(prev_wrong["counts"]["matched_valid"], 0)
        self.assertEqual(prev_wrong["counts"]["unmatched"], 1)
        self.assertEqual(prev_wrong["rates"]["dict_hit_rate"], 0.0)
        res_wrong = apply_dict_import(self.proj, str(wrong_pack), preview_token=prev_wrong["preview_token"])
        self.assertEqual(res_wrong["imported"], 0)
        self.assertEqual(res_wrong["snapshot_id"], "")

        # 同名不同版本（v1 词典导入到 v2 游戏：仅命中公共句，旧版独有句记为 unmatched）
        v1_pack = self.tmp / "v1_pack.json"
        v1_pack.write_text(
            json.dumps({"v1の台詞A": "v1 台词 A", "v1で削除された台詞C": "v1 已删台词 C"}, ensure_ascii=False),
            encoding="utf-8",
        )
        prev_v1 = preview_dict_import(self.proj, str(v1_pack))
        self.assertEqual(prev_v1["counts"]["matched_valid"], 1)
        self.assertEqual(prev_v1["counts"]["unmatched"], 1)
        self.assertEqual(prev_v1["rates"]["dict_hit_rate"], 50.0)
        self.assertEqual(prev_v1["rates"]["game_coverage_rate"], 50.0)

        r1 = apply_dict_import(self.proj, str(v1_pack), preview_token=prev_v1["preview_token"])
        self.assertEqual(r1["imported"], 1)
        self.assertEqual(self.proj.count_cache(), 1)
        self.assertEqual(len(list_dict_snapshots(self.proj)), 1)

        # 重复导入：不产生重复词条，也不生成多余快照
        prev_dup = preview_dict_import(self.proj, str(v1_pack))
        self.assertEqual(prev_dup["counts"]["same"], 1)
        self.assertEqual(prev_dup["counts"]["will_apply"], 0)
        r2 = apply_dict_import(self.proj, str(v1_pack), preview_token=prev_dup["preview_token"])
        self.assertEqual(r2["imported"], 0)
        self.assertEqual(self.proj.count_cache(), 1)
        self.assertEqual(len(list_dict_snapshots(self.proj)), 1)

    def test_stale_preview_triggers_recompare_without_writing(self):
        """预览后文件变化或项目词库变化时，拒绝写入并附带最新比对结果。"""
        self._seed_extracted(["テスト文"])
        pack = self.tmp / "mutable.json"
        pack.write_text(json.dumps({"テスト文": "初版译文"}, ensure_ascii=False), encoding="utf-8")
        prev = preview_dict_import(self.proj, str(pack))

        # 1) 词典文件在预览后被修改
        pack.write_text(json.dumps({"テスト文": "改写后的译文"}, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(StalePreviewError) as ctx:
            apply_dict_import(self.proj, str(pack), preview_token=prev["preview_token"])
        self.assertIn("词典文件内容", str(ctx.exception))
        self.assertEqual(ctx.exception.preview["items"][0]["dst"], "改写后的译文")
        self.assertEqual(self.proj.count_cache(), 0)

        # 2) 项目词库在预览后发生变化
        prev2 = preview_dict_import(self.proj, str(pack))
        self.proj.update_cache({"テスト文": "人工刚写好的译文"}, source="manual", status="locked")
        with self.assertRaises(StalePreviewError) as ctx2:
            apply_dict_import(self.proj, str(pack), preview_token=prev2["preview_token"])
        self.assertIn("项目词库", str(ctx2.exception))
        self.assertEqual(ctx2.exception.preview["counts"]["locked"], 1)
        self.assertEqual(self.proj.get_cached("テスト文"), "人工刚写好的译文")

    def test_snapshot_rollback_restores_cache_locks_context_glossary_and_terms(self):
        """应用前保存快照，回滚后人工校对、锁定状态、上下文覆盖、角色与术语全部完好还原。"""
        self._seed_extracted(["美咲", "旧文", "新文"])
        save_json(self.proj.glossary_path, [{"name": "美咲", "zh": ""}])
        save_json(self.proj.terms_path, {"既存": "既有"})
        self.proj.update_cache({"旧文": "机翻旧文"}, source="llm", status="auto")
        self.proj.update_cache({"人工文": "人工精校"}, source="manual", status="locked")
        self.proj.update_context_cache(
            [{"src": "旧文", "dst": "场景人工改译", "scene_id": "s1", "speaker": "美咲"}],
            source="manual", status="locked",
        )

        pack = self.tmp / "apply_then_rollback.json"
        pack.write_text(
            json.dumps({"美咲": "美崎", "旧文": "精修替换文", "新文": "新增译文"}, ensure_ascii=False),
            encoding="utf-8",
        )
        prev = preview_dict_import(self.proj, str(pack), mode="replace_machine")
        applied = apply_dict_import(self.proj, str(pack), mode="replace_machine", preview_token=prev["preview_token"])
        self.assertTrue(applied["snapshot_id"])
        self.assertEqual(self.proj.get_cached("旧文"), "精修替换文")
        self.assertEqual(self.proj.get_cached("新文"), "新增译文")
        self.assertEqual(load_json(self.proj.glossary_path)[0]["zh"], "美崎")
        self.assertEqual(load_json(self.proj.terms_path).get("美咲"), "美崎")

        self.proj.update_cache({"后来锁定": "后来校对"}, source="manual", status="locked")
        with patch("core.library.dict_import.os.rename", side_effect=PermissionError("snapshot locked")):
            with self.assertRaisesRegex(ValueError, "撤销未执行"):
                rollback_dict_import(self.proj, snapshot_id=applied["snapshot_id"])
        self.assertEqual(self.proj.get_cached("旧文"), "精修替换文")

        rolled = rollback_dict_import(self.proj, snapshot_id=applied["snapshot_id"])
        self.assertTrue(rolled["ok"])
        self.assertTrue(rolled["snapshot_consumed"])
        self.assertEqual(self.proj.get_cached("后来锁定"), "后来校对")
        with self.assertRaises(ValueError):
            rollback_dict_import(self.proj, snapshot_path=rolled["snapshot_path"] + ".rolled_back")
        self.assertEqual(self.proj.get_cached("旧文"), "机翻旧文")
        self.assertIsNone(self.proj.get_cached("新文"))
        self.assertEqual(self.proj.get_cached("人工文"), "人工精校")
        self.assertIn("人工文", self.proj.get_locked_keys())
        self.assertEqual(self.proj.list_context_entries(src="旧文")[0]["dst"], "场景人工改译")
        self.assertEqual(load_json(self.proj.glossary_path)[0]["zh"], "")
        self.assertEqual(load_json(self.proj.terms_path), {"既存": "既有"})

    def test_http_endpoints_preview_stale_409_apply_and_rollback(self):
        """验证 HTTP 路由：preview / 409 stale / import-dict / dict-snapshots / rollback。"""
        self._seed_extracted(["おはよう"])
        pack = self.tmp / "http_pack.json"
        pack.write_text(json.dumps({"おはよう": "早安"}, ensure_ascii=False), encoding="utf-8")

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
        st, pdata = req("POST", f"/api/projects/{pid}/import-dict-preview", {"path": str(pack)})
        self.assertEqual(st, 200)
        token = pdata["preview"]["preview_token"]

        # 伪造过期令牌返回 409 且附带最新预览
        st_stale, sdata = req("POST", f"/api/projects/{pid}/import-dict", {
            "path": str(pack), "mode": "fill_blank", "preview_token": "0000:0000:fill_blank",
        })
        self.assertEqual(st_stale, 409)
        self.assertTrue(sdata["stale"])
        self.assertEqual(sdata["preview"]["counts"]["new"], 1)

        # 正常导入
        st_ok, adata = req("POST", f"/api/projects/{pid}/import-dict", {
            "path": str(pack), "mode": "fill_blank", "preview_token": token,
            "pack_only": True,
        })
        self.assertEqual(st_ok, 200)
        self.assertEqual(adata["result"]["imported"], 1)
        self.assertEqual(adata["project"]["translation_mode"], "pack_only")
        self.assertFalse(adata["project"]["display_verified"])
        snap_id = adata["result"]["snapshot_id"]

        # 查询快照并回滚
        st_snaps, snaps = req("GET", f"/api/projects/{pid}/dict-snapshots")
        self.assertEqual(st_snaps, 200)
        self.assertEqual(snaps["snapshots"][0]["snapshot_id"], snap_id)

        st_rb, rb = req("POST", f"/api/projects/{pid}/import-dict-rollback", {"snapshot_id": snap_id})
        self.assertEqual(st_rb, 200)
        self.assertTrue(rb["result"]["ok"])
        self.assertIsNone(self.proj.get_cached("おはよう"))
        retry_status, _ = req("POST", f"/api/projects/{pid}/import-dict-rollback", {"snapshot_id": snap_id})
        self.assertEqual(retry_status, 400)

    def test_pack_only_import_rolls_back_on_write_failure(self):
        self._seed_extracted(["おはよう"])
        pack = self.tmp / "offline.json"
        pack.write_text('{"おはよう":"早上好"}', encoding="utf-8")
        self.proj.save_meta(translation_mode="auto", display_verified=True)
        for method in ("save_meta", "update_cache"):
            with self.subTest(method=method), patch.object(self.proj, method, side_effect=OSError("write failed")):
                with self.assertRaisesRegex(OSError, "write failed"):
                    apply_dict_import(self.proj, str(pack), pack_only=True)
                self.assertIsNone(self.proj.get_cached("おはよう"))
                self.assertEqual(self.proj.meta["translation_mode"], "auto")
                self.assertTrue(self.proj.meta["display_verified"])

    def test_pack_only_runtime_never_calls_model_and_display_verified_persists(self):
        """A2：精修包模式（pack_only）运行期漏句绝不自动请求 LLM 或 Google，且 display_verified 可持久化。"""
        from core.runtime.runtime_translator import translate_runtime_texts

        self.proj.save_meta(translation_mode="pack_only", display_verified=True)
        self.proj.update_cache({"既知の文": "已知译文"}, source="imported", status="auto")
        llm_called = []
        google_called = []

        res = translate_runtime_texts(
            self.proj,
            ["既知の文", "未登録の漏れ文"],
            {"engine": "llm", "api_key": "sk-test", "google_fallback": True},
            _call_llm=lambda *a, **kw: llm_called.append((a, kw)) or "[]",
            _google_translate=lambda *a, **kw: google_called.append((a, kw)) or "谷歌译文",
        )
        self.assertEqual(res["translations"], {"既知の文": "已知译文"})
        self.assertEqual(res["newly_translated"], 0)
        self.assertEqual(res.get("skipped_reason"), "pack_only")
        self.assertEqual(llm_called, [])
        self.assertEqual(google_called, [])
        self.assertTrue(self.proj.stats()["display_verified"])
        self.assertEqual(self.proj.stats()["translation_mode"], "pack_only")
