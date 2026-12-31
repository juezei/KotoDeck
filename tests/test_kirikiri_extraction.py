"""D3 适配器集成；自制工程与外部真实样本分别验收。"""
import hashlib
import os
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

from adapters import detect_adapter, get_adapter
from adapters.kirikiri.xp3 import embedded_offset
from core.common import load_json, save_json
from core.ocr.live_ocr import reset_session_state, run_live_ocr_tick
from core.project import Project
from core.runtime.launch_service import launch_game_project
from core.translation.translation_jobs import build_jobs
from tests.kirikiri_fixtures import hxv4_archive, xp3
from tests.test_d2_live_ocr import _make_frame


def file_hash(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class KirikiriExtractionTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = directory / "game"
        self.game.mkdir()
        self.proj = Project("kag", projects_dir=directory / "projects")
        self.proj.save_meta(engine="kirikiri", game_dir=str(self.game))
        self.adapter = get_adapter("kirikiri")
        self.content = (
            '*scene|First\r\nHello[l][link target="*yes"]Go[endlink][p]\r\n'
            '*yes\r\nHello[p]'
        ).encode("utf-16")
        self.pack = self.game / "data.xp3"

    def extract(self):
        return self.adapter.extract(self.proj, str(self.game))

    def test_xp3_directory_and_blank_scripts_are_diagnosed_without_hiding_valid_text(self):
        self.pack.mkdir()
        (self.pack / "ignored.ks").write_bytes(b"Ignored[p]")
        summary = self.extract()["extraction_summary"]
        self.assertEqual(summary["state"], "ocr")
        self.assertIn("data.xp3", summary["reason"])
        self.assertIn("目录", summary["reason"])
        self.assertEqual(load_json(self.proj.audit_path)["resources"]["xp3_files"], [])

        folder = self.game / "data" / "scenario"
        folder.mkdir(parents=True)
        for index, raw in enumerate((b"  \n\n", b"", "\u3000".encode(), " \t".encode("utf-16-le"))):
            (folder / f"blank{index}.ks").write_bytes(raw)
        (folder / "binary.ks").write_bytes(bytes(range(256)))
        (folder / "good.ks").write_bytes(b"Hello[p]")
        self.assertEqual(self.extract()["extraction_summary"]["state"], "partial")
        self.assertEqual(self.proj.extracted_sources(), ("Hello",))
        issues = {i["file"]: i["reason"] for i in load_json(self.proj.audit_path)["samples"]}
        for index in range(4):
            self.assertEqual(issues[f"data/scenario/blank{index}.ks"], "脚本内容为空")
        self.assertIn("二进制", issues["data/scenario/binary.ks"])

    def test_hxv4_reports_unknown_and_preserves_readable_siblings(self):
        # Sickly Days and Summer Traces: Settings/Language.txt, twelve protected archives.
        (self.game / "Settings").mkdir()
        (self.game / "Settings/Language.txt").write_text("Schinese", encoding="utf-8")
        self.pack.write_bytes(hxv4_archive())
        for count in (1, 12):
            for index in range(1, count):
                (self.game / f"extra{index}.xp3").write_bytes(hxv4_archive())
            summary = self.extract()["extraction_summary"]
            self.assertEqual(summary["state"], "ocr")
            self.assertTrue(summary["sealed"])
            self.assertTrue(self.proj.stats()["coverage_summary"]["scan"]["sealed"])
            self.assertIn("中文情况未知", summary["reason"])
            self.assertEqual(self.proj.stats()["total_unique"], 0)
            for advice in ("OCR", "Alt+Q", "机翻"):
                self.assertNotIn(advice, summary["reason"])
            for detail in ("Hxv4", "第 2 段索引", "第 1 个顶层块", "14 字节", "已跳过整包"):
                self.assertIn(detail, summary["reason"])
            issues = load_json(self.proj.audit_path)["samples"]
            self.assertEqual(len(issues), count)
            for issue in issues:
                self.assertIn("Hxv4", issue["reason"])
                self.assertIn("已跳过整包", issue["reason"])
        self.assertIn("共 12 项提示", summary["reason"])
        self.pack.write_bytes(xp3({"scenario/a.ks": b"Hello[p]"}))
        (self.game / "patch.xp3").write_bytes(hxv4_archive())
        summary = self.extract()["extraction_summary"]
        self.assertEqual(summary["state"], "partial")
        self.assertTrue(summary["sealed"])
        for advice in ("OCR", "Alt+Q", "机翻"):
            self.assertNotIn(advice, summary["reason"])
        self.assertIn("中文情况未知", summary["reason"])
        self.assertIn("patch.xp3", summary["reason"])
        self.assertEqual(self.proj.extracted_sources(), ("Hello",))

    def test_loose_detection_and_source_parity(self):
        data = self.game / "data"
        scripts = data / "scenario"
        scripts.mkdir(parents=True)
        script = scripts / "first.ks"
        script.write_bytes(self.content)
        self.assertFalse(self.adapter.detect(str(self.game)))
        (data / "startup.tjs").touch()
        self.assertIs(detect_adapter(str(self.game)), self.adapter)
        self.assertEqual(self.extract()["scenes"], 2)
        self.assertEqual(self.proj.extracted_sources(), ("Hello", "Go"))
        loose = load_json(self.proj.contexts_path)["scenes"]
        script.unlink()
        self.pack.write_bytes(xp3({"scenario/first.ks": self.content}))
        result = self.extract()
        self.assertEqual(result["extraction_summary"]["choices"], 1)
        self.assertEqual(result["extraction_summary"]["dialogues"], 2)
        packed = load_json(self.proj.contexts_path)["scenes"]
        self.assertEqual(packed, [dict(scene, source="data.xp3") for scene in loose])
        self.assertEqual(packed[0]["encoding"], "utf-16-le")
        self.assertEqual(load_json(self.proj.audit_path)["scripts"][0]["newlines"]["crlf"], 3)
        self.assertEqual(len({s["entries"][0]["id"] for s in packed}), 2)
        self.assertEqual(sum(j["size"] for j in build_jobs({"scenes": packed}, {}, {}, {})), 2)

    def test_dictionary_only_then_native_dedup_and_lock_roundtrip(self):
        save_json(str(self.game / "ManualTransFile.json"), {"Hello": "你好", "Go": "出发", "Exit": "退出"})
        self.proj.update_cache({"Go": "走吧"}, source="manual", status="locked")
        report = self.extract()
        self.assertEqual(report["extraction_summary"]["state"], "dictionary")
        self.assertEqual(report["imported_existing"], 2)
        self.assertEqual(self.proj.get_live_ocr_cache_entry("Hello")["source"], "mtool")
        self.assertTrue(all(i["dst_source"] == "mtool" for i in load_json(self.proj.ui_path)["items"]))
        self.assertIn("未提取到可见剧情", report["reason"])
        self.pack.write_bytes(xp3({"first.ks": self.content}))
        self.assertEqual(self.extract()["ui_items"], 1)
        lines = [entry for s in load_json(self.proj.contexts_path)["scenes"] for entry in s["entries"]]
        self.assertEqual([(e["text"], e["dst"], e["dst_source"]) for e in lines], [
            ("Hello", "你好", "mtool"), ("Go", "出发", "mtool"), ("Hello", "你好", "mtool"),
        ])
        extra, = load_json(self.proj.ui_path)["items"]
        self.assertEqual((extra["text"], extra["dst"], extra["dst_source"]), ("Exit", "退出", "mtool"))
        self.assertEqual(self.proj.extracted_sources(), ("Hello", "Go", "Exit"))
        self.assertIn("Go", self.proj.get_locked_keys())
        out = self.adapter.export_mtool(self.proj)
        self.assertEqual(load_json(out["out"]), {"Hello": "你好", "Go": "走吧", "Exit": "退出"})
        self.assertEqual(self.proj.stats()["translated"], 3)

    def test_mtool_placeholders_invalid_tokens_and_blanks_stay_unpaired(self):
        save_json(str(self.game / "ManualTransFile.json"), {
            "Exit": "Exit", "Skip": "", "Play [name]": "开始", "Menu": "菜单",
        })
        self.assertEqual(self.extract()["imported_existing"], 1)
        self.assertEqual(self.proj.load_cache(), {"Menu": "菜单"})
        for item in load_json(self.proj.ui_path)["items"]:
            if item["text"] != "Menu":
                self.assertEqual(item["dst"], "")
                self.assertNotIn("dst_source", item)

    def test_mtool_fills_empty_cache_without_changing_manual_blanks(self):
        self.proj.update_cache({"Start": ""}, source="imported")
        self.proj.update_cache({"Stop": ""}, source="manual", status="locked")
        save_json(str(self.game / "ManualTransFile.json"), {"Start": "开始", "Stop": "停止"})
        self.assertEqual(self.extract()["imported_existing"], 1)
        self.assertEqual(self.proj.get_cached("Start"), "开始")
        self.assertEqual(self.proj.get_cached("Stop"), "")
        self.assertEqual(self.extract()["imported_existing"], 0)

    def test_native_ui_only_deduplicates_dictionary_and_survives_partial_retry(self):
        self.pack.write_bytes(xp3({"menu.ks": b'[button graphic=back hint="Go back."]'}))
        save_json(str(self.game / "ManualTransFile.json"), {"Go back.": "返回"})
        result = self.extract()
        self.assertEqual((result["scenes"], result["ui_items"], result["imported_existing"]), (0, 1, 1))
        self.assertEqual(result["extraction_summary"]["state"], "script")
        item, = load_json(self.proj.ui_path)["items"]
        self.assertEqual((item["dst"], item["dst_source"]), ("返回", "mtool"))
        self.assertEqual((item["type"], item["raw_source"], item["line"]), ("kirikiri_button_hint", "data.xp3", 1))
        self.assertEqual((item["source"]["file"], item["source"]["line"]), ("menu.ks", 1))
        self.assertEqual(load_json(self.adapter.export_mtool(self.proj)["out"]), {"Go back.": "返回"})
        self.pack.write_bytes(xp3({"menu.ks": b"\xff\xfeA", "first.ks": b"Hello[p]"}))
        self.assertTrue(self.extract()["skipped"])
        self.assertEqual(load_json(self.proj.ui_path)["items"], [item])

    def test_incremental_comparison_sees_runtime_rows_and_skips_retained_snapshot(self):
        from core.library.runtime_sources import read_runtime

        self.pack.write_bytes(xp3({"first.ks": self.content}))
        runtime = read_runtime(self.proj)
        runtime["texts"]["Observed in play."] = "runtime_missed"
        save_json(self.proj.runtime_path, runtime)

        def compare(proj, contexts, ui, audit, coverage):
            self.assertIs(proj, self.proj)
            self.assertTrue(contexts["scenes"])
            self.assertIn("Observed in play.", [item["text"] for item in ui["items"]])
            self.assertIs(coverage, audit["coverage"])
            coverage["added_sources"] = 3

        with patch("core.library.text_updates.compare_snapshot", side_effect=compare) as comparison:
            result = self.extract()
            self.assertEqual(result["coverage_summary"]["added_sources"], 3)
            self.assertEqual(self.proj.extraction_info(self.proj.meta)["coverage_summary"]["added_sources"], 3)
            self.assertEqual(load_json(self.proj.audit_path)["coverage"]["added_sources"], 3)
            self.pack.write_bytes(hxv4_archive())
            self.assertTrue(self.extract()["skipped"])
            comparison.assert_called_once()

    def test_interrupted_retries_and_stale_installation(self):
        self.pack.write_bytes(xp3({"first.ks": self.content}))
        self.extract()
        old = file_hash(self.proj.contexts_path)
        self.pack.write_bytes(b"bad")
        for _ in range(2):
            self.assertIn("未替换", self.extract()["reason"])
            self.assertEqual(file_hash(self.proj.contexts_path), old)
            self.assertEqual(self.proj.stats()["extraction_summary"]["state"], "ocr")
        self.pack.write_bytes(xp3({"a.ks": b"Other[p]"}))
        event = threading.Event()
        result = self.adapter.extract_with_progress(self.proj, str(self.game), lambda data: event.set(), event)
        self.assertEqual(result, {})
        save_json(str(self.game / "ManualTransFile.json"), {"Other": "其他"})
        with patch.object(self.proj, "save_meta", side_effect=OSError("disk")), self.assertRaises(OSError):
            self.extract()
        self.assertEqual(file_hash(self.proj.contexts_path), old)
        self.assertIsNone(self.proj.get_cached("Other"))
        self.proj.save_meta(game_dir=str(self.game.parent))
        with self.assertRaisesRegex(ValueError, "切换安装"):
            self.extract()

    def test_switch_installation_and_skip_launch_mount(self):
        self.pack.write_bytes(xp3({"first.ks": self.content}))
        first = self.proj.add_or_update_installation(str(self.game), engine="kirikiri")
        self.extract()
        second = self.game.parent / "other"
        second.mkdir()
        (second / "data.xp3").write_bytes(xp3({"first.ks": b"Welcome[p]"}))
        (second / "start.exe").touch()
        self.proj.add_or_update_installation(str(second), exe_path=str(second / "start.exe"), engine="kirikiri")
        self.assertNotIn("extraction_summary", self.proj.stats())
        self.assertFalse(self.proj.extracted_sources())
        self.adapter.extract(self.proj, str(second))
        self.assertEqual(self.proj.extracted_sources(), ("Welcome",))
        self.proj.update_cache({"Welcome": "欢迎"})
        pm = Mock()
        pm.launch.return_value = {"pid": 123}
        response = launch_game_project(self.proj, settings={}, process_manager=pm)
        self.assertFalse(response["auto_mounted"])
        self.assertFalse(self.proj.stats()["hook_installed"])
        self.proj.activate_installation(first["id"])
        self.assertEqual(self.proj.extracted_sources(), ("Hello", "Go"))
        self.assertEqual(self.proj.stats()["extraction_summary"]["choices"], 1)

    def test_legacy_installation_is_bound_before_first_retry(self):
        save_json(self.proj.ui_path, {"items": [{"text": "Legacy"}]})
        old_dir = str(self.game)
        self.game = self.game.parent / "empty"
        self.game.mkdir()
        self.proj.save_meta(game_dir=str(self.game))
        self.assertFalse(self.proj.extracted_sources())
        self.assertFalse(self.extract()["skipped"])
        self.assertFalse(self.proj.extracted_sources())
        self.proj.save_meta(game_dir=old_dir)
        self.assertEqual(self.proj.extracted_sources(), ("Legacy",))

    def test_partial_loss_and_cancellation_during_publish_retain_snapshot(self):
        self.pack.write_bytes(xp3({"a.ks": b"A[p]", "b.ks": b"B[p]"}))
        self.extract()
        snapshots = [Path(p) for p in (self.proj.contexts_path, self.proj.ui_path, self.proj.audit_path)]
        files_before = [p.read_bytes() for p in snapshots]
        self.pack.write_bytes(xp3({"a.ks": b"A[p]", "b.ks": b"\xff\xfeA"}))
        result = self.extract()
        self.assertTrue(result["skipped"])
        self.assertEqual(result["extraction_summary"]["state"], "partial")
        self.assertEqual(self.proj.extracted_sources(), ("A", "B"))
        self.assertEqual(files_before, [p.read_bytes() for p in snapshots])
        before = self.proj.meta
        self.pack.write_bytes(xp3({"a.ks": b"C[p]"}))
        event = threading.Event()
        save = self.proj.save_meta

        def interrupt(**kwargs):
            save(**kwargs)
            event.set()

        with patch.object(self.proj, "save_meta", side_effect=interrupt):
            result = self.adapter.extract_with_progress(self.proj, str(self.game), None, event)
        self.assertEqual(result, {})
        self.assertEqual(self.proj.meta, before)
        self.assertEqual(self.proj.extracted_sources(), ("A", "B"))

    def test_true_remembrance_embedded_real_sample(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        exe = root / "kirikiri-true-remembrance" / "game" / "true.exe"
        if not exe.is_file():
            self.skipTest("需要库外 True Remembrance 实机样本")
        before = file_hash(exe)
        with exe.open("rb") as stream:
            self.assertEqual(embedded_offset(stream), 3244032)
        self.game = exe.parent
        self.proj.save_meta(game_dir=str(self.game), last_extract_at=1, last_extract_reason="旧版 0 句")
        save_json(self.proj.contexts_path, {"scenes": []})
        result = self.extract()
        self.assertEqual(result["scenes"], 3128)
        self.assertEqual(result["ui_items"], 37)
        self.assertEqual(result["extraction_summary"]["choices"], 0)
        self.assertEqual(result["extraction_summary"]["dialogues"], 5381)
        audit = load_json(self.proj.audit_path)
        self.assertEqual(audit["resources"]["entries"], 695)
        self.assertEqual(audit["resources"]["tjs"], 22)
        self.assertEqual(audit["missed_count"], 0)
        self.assertEqual([d["encoding"] for d in audit["scripts"]], ["utf-16-le"] * 25)
        self.assertEqual(audit["stats"]["script_kinds"], {"story": 11, "system": 9, "macro": 5})
        scenes = load_json(self.proj.contexts_path)["scenes"]
        rows = [e for scene in scenes for e in scene["entries"]]
        self.assertEqual(Counter(e["type"] for e in rows), {"dialogue": 2537, "narration": 2844})
        self.assertEqual(sum("#extra-" in e["id"] for e in rows), 119)
        self.assertEqual(len({s["scene_id"] for s in scenes}), len(scenes))
        self.assertEqual(len({e["id"] for e in rows}), len(rows))
        self.assertTrue(any(e.get("branch") == "if@1779" for e in rows))
        self.assertFalse(any("[wrap" in e["text"] or "target=" in e["text"] for e in rows))
        ui = load_json(self.proj.ui_path)["items"]
        self.assertEqual(Counter(e["file"] for e in ui), {
            "scenario/extra.ks": 4, "scenario/first.ks": 4, "scenario/gallery.ks": 1, "scenario/setting.ks": 28,
        })
        self.assertEqual(len({e["id"] for e in ui}), 37)
        self.assertEqual(len({e["text"] for e in ui}), 11)
        self.assertTrue(all(e["type"] == "kirikiri_button_hint" and e["source"]["archive"] == "true.exe" for e in ui))
        self.assertEqual(self.proj.stats()["total_unique"], 5157)
        digest = file_hash(self.proj.contexts_path)
        ui_digest = file_hash(self.proj.ui_path)
        src = rows[0]["text"]
        self.proj.update_cache({src: "人工校对测试"}, source="manual", status="locked")
        self.extract()
        self.assertEqual(file_hash(self.proj.contexts_path), digest)
        self.assertEqual(file_hash(self.proj.ui_path), ui_digest)
        self.assertEqual(file_hash(exe), before)
        self.assertEqual(load_json(self.adapter.export_mtool(self.proj)["out"]), {src: "人工校对测试"})
        reset_session_state(self.proj.id)
        result = run_live_ocr_tick(self.proj, {}, img_bytes=_make_frame(1), stable_frames=1,
                                   ocr_fn=lambda _: src, translate_fn=Mock(side_effect=AssertionError))
        self.assertTrue(result["cache_hit"])
        self.assertEqual(result["dst"], "人工校对测试")
        reset_session_state(self.proj.id)
