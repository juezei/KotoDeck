"""Wolf 语言选择、有效词典条目和文本候选回归。"""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from adapters.wolf.adapter import WolfAdapter
from adapters.wolf.binary_reader import extract_wolf_dat_strings, extract_wolf_event_entries
from tests.test_adapter_wolf import _FakeProj


def _lp_string(text, encoding="utf-8"):
    raw = text.encode(encoding) + b"\x00"
    return struct.pack("<I", len(raw)) + raw


class TestWolfLanguageSelection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / "game"
        self.game.mkdir()
        self.proj = _FakeProj(str(Path(temp.name) / "project"))
        self.adapter = WolfAdapter()

    def write(self, path, text, encoding="utf-8"):
        path = self.game / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)

    def extract(self, **kw):
        return self.adapter.extract(self.proj, str(self.game), **kw)

    def items(self):
        return json.loads(Path(self.proj.ui_path).read_text(encoding="utf-8"))["items"]

    def test_message_signature_and_choice_source_without_page_evidence(self):
        # SampleMapA 报告仅给出“何か食べ”摘句。署名形态来自 #164/#165，命令沿用仓库夹具。
        def command(code, *values):
            return struct.pack('<BIBB', 1, code, 2, len(values)) + b''.join(_lp_string(v) for v in values)

        signed = 'アルロ\n「こんにちは」'
        unsigned = ['何か食べ', '看板\n「南へ」', r'\cself[1]「こんにちは」', '「これは引用です」']
        data = command(101, signed) + b''.join(command(101, msg) for msg in unsigned)
        choices = command(102, '剣', 'アルロ「じゃあね」')
        path = self.game / 'Data/MapData/SampleMapA.mps'
        path.parent.mkdir(parents=True)
        path.write_bytes(data + choices + command(101, signed)[:-1])
        report = self.extract()['coverage_summary']
        scene, = json.loads(Path(self.proj.contexts_path).read_text(encoding='utf-8'))['scenes']
        entries = scene['entries']
        self.assertEqual(report['by_speaker'], {'name:アルロ': 1})
        self.assertEqual(report['unknown_speaker'], len(unsigned))
        self.assertEqual(report['gaps'][0]['kind'], 'unknown_event_page')
        self.assertEqual([e['text'] for e in entries], [signed, *unsigned, '剣', 'アルロ「じゃあね」'])
        self.assertEqual(entries[0]['dialogue_text'], '「こんにちは」')
        self.assertEqual(entries[0]['context_speaker'], '未知人物')
        self.assertTrue(all(e['speaker_id'] is None for e in entries[1:]))
        self.assertTrue(all(e['source']['event_id'] is None and e['source']['page'] is None for e in entries))
        for i, row in enumerate(entries[-2:]):
            source = row['source']
            self.assertEqual((row['kind'], source['command'], source['parameter']), ('choice', 102, i))
            self.assertEqual((source['node'], source['indent'], source['text_command']), (len(data), 2, 6))

    def test_manual_language_filters_before_limit_and_keeps_general_sources(self):
        self.write("Data/plain.txt", "Go!")
        self.write("Data/Chinese/A.txt", "你好")
        self.write("Data/Chinese/B.txt", "晚安")
        self.write("Data/English/A.txt", "Yes")
        self.write("Data/English/B.txt", "No")
        self.write("Data/ja_JP/A.txt", "うん")
        self.write("Data/Deep/English/A.txt", "Duplicated location")
        with patch("adapters.wolf.adapter._MAX_SCAN_FILES", 2):
            result = self.extract(source_language="en")
        self.assertEqual((result["source_language"], result["effective_language"]), ("en", "en"))
        self.assertEqual(result["coverage"]["text"]["skipped_language"], 1)
        self.assertEqual(result["coverage"]["text"]["skipped_file_limit"], 0)
        self.assertEqual(result["coverage"]["text"]["scanned"], 6)
        self.assertEqual(result["languages"]["en"], {"total": 3, "scanned": 3, "ui_items": 3})
        self.assertEqual([(i["text"], i["dst"]) for i in self.items()],
                         [("Go!", ""), ("Yes", "你好"), ("No", "晚安"), ("Duplicated location", "")])
        result = self.extract(source_language="unlocalized")
        self.assertEqual(result["coverage"]["text"]["skipped_language"], 6)
        self.assertFalse(result["truncated"])
        self.assertEqual([i["text"] for i in self.items()], ["Go!"])
        result = self.extract(source_language="ko")
        self.assertEqual((result["source_language"], result["effective_language"]), ("ko", "unlocalized"))
        self.assertIn("未发现韩文", result["reason"])
        self.assertEqual([i["text"] for i in self.items()], ["Go!"])
        with self.assertRaisesRegex(ValueError, "不支持"):
            self.extract(source_language="fr")

    def test_auto_prefers_en_over_ko_and_warns_when_only_chinese_remains(self):
        self.write("Data/zh_CN/lines.txt", "你好")
        self.write("Data/Korean/lines.txt", "네")
        self.write("Data/English/lines.txt", "Hello")
        self.assertEqual(self.extract()["effective_language"], "en")
        (self.game / "Data/English/lines.txt").unlink()
        self.assertEqual(self.extract()["effective_language"], "ko")
        (self.game / "Data/Korean/lines.txt").unlink()
        result = self.extract()
        self.assertEqual(result["effective_language"], "zh")
        self.assertEqual(result["coverage"]["text"]["skipped_language"], 0)
        self.assertIn("避免重复付费翻译", result["reason"])
        self.assertEqual(result["untranslated"], 0)
        self.assertEqual(self.items()[0]["language"], "zh")

    def test_translation_statistics_scope_and_dictionary_validation(self):
        dictionary = {
            r"Another choice \v[2]": r"另一个选项 \v[2]",
            r"Open this door \v[3]": "占位符丢失",
            "Leave now": "   ",
            "Come back": " Come back ",
            " ": "应跳过空白键",
        }
        self.write("ManualTransFile.json", json.dumps(dictionary))
        self.write("Data/plain.txt", "Go!\nAnother choice \\v[2]")
        self.write("Data/zh/an.txt", "已有汉化")
        self.proj.cache = {"Go!": "走吧！", "Absent from the game": "其他作品"}
        result = self.extract()
        self.assertEqual(result["unique_sources"], 6)
        self.assertEqual(result["imported_existing"], 1)
        self.assertEqual(result["existing_translations"], 3)
        self.assertEqual(result["untranslated"], 3)
        self.assertEqual(self.proj.cache[r"Another choice \v[2]"], dictionary[r"Another choice \v[2]"])
        self.assertEqual(len(self.proj.cache), 4)
        self.assertEqual(self.extract()["imported_existing"], 0)

    def test_general_source_keeps_translation_scope_when_chinese_has_same_text(self):
        self.write("Data/Chinese/lines.txt", "同じ名前\n已有汉化")
        self.write("Data/folder/deeper/lines.txt", "同じ名前")
        result = self.extract(source_language="zh")
        self.assertEqual(result["source_counts"]["localized"], 1)
        self.assertEqual(result["source_counts"]["text"], 1)
        self.assertEqual(result["untranslated"], 1)
        self.assertEqual(result["skipped_localized"], 0)
        self.assertEqual(result["existing_translations"], 1)

    def test_cancellation_from_progress_keeps_prior_snapshot(self):
        self.write("Data/English/a.txt", "Yes")
        self.extract()
        previous = self.items()
        self.write("Data/Japanese/a.txt", "はい")
        stop = Event()
        messages = []

        def progress(update):
            messages.append(update["message"])
            if len(messages) == 2:
                stop.set()

        result = self.adapter.extract_with_progress(self.proj, str(self.game), progress, stop, source_language="ja")
        self.assertEqual(result, {})
        self.assertEqual(len(messages), 2)
        self.assertEqual(self.items(), previous)
        self.assertEqual(self.extract(cancel_event=stop), {})

    def test_legacy_text_retains_halfwidth_and_filters_control_only_values(self):
        self.write("Data/Japanese/a.txt", "ｶﾞ\n剣\n\\cself[1]\n...\n#コメント\n", "cp932")
        self.write("Data/English/a.json", json.dumps(["Ah!", "No", "// comment", "item_hp", "Picture/icon.png"]))
        self.assertEqual(self.extract()["unique_sources"], 2)
        self.assertEqual([i["text"] for i in self.items()], ["ｶﾞ", "剣"])
        self.assertEqual(self.extract(source_language="en")["unique_sources"], 2)
        self.assertEqual([i["text"] for i in self.items()], ["Ah!", "No"])


class TestWolfTextCandidates(unittest.TestCase):
    def test_event_choices_keep_short_text_and_obey_entry_limit(self):
        choices = ["剣", "ｶﾞ", "Yes", "No!", r"\cdb[0,\cself[1],2]", "item_hp", "Picture/画像.png"]
        raw = (bytes([1]) + struct.pack("<I", 102) + bytes([0, len(choices)])
               + b"".join(_lp_string(s, "cp932") for s in choices))
        self.assertEqual([i["text"] for i in extract_wolf_event_entries(raw, "A.mps")], choices[:4])
        self.assertEqual([i["text"] for i in extract_wolf_event_entries(raw, "A.mps", max_entries=2)], choices[:2])

    def test_database_retains_short_labels_and_rejects_multiline_asset(self):
        valid = ["剣", "ﾏﾋ", "SP", "No"]
        noise = ["SystemFile/SE_Enter.ogg\n90\n100", "Music/Effect.wav\n88\n100", "ms gothic", "item_hp_01"]
        raw = b"".join(_lp_string(s, "cp932") for s in noise + valid)
        self.assertEqual(extract_wolf_dat_strings(raw), valid)
        self.assertEqual(extract_wolf_dat_strings(_lp_string("剣", "cp932")), ["剣"])
