"""Godot 适配器单测：detect、散落资源提取（.tscn/.gd/.csv/.po/.dtl）与 PCK v2 只读解包。"""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest

from adapters import detect_adapter
from adapters.godot.adapter import GodotAdapter
from core.common import load_json
from core.library.project import Project


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")


def _build_pck_v2(path: str, files: dict[str, bytes]) -> None:
    entries = []
    payload = bytearray()
    for rel, data in files.items():
        offset = len(payload)
        payload.extend(data)
        entries.append((rel.encode("utf-8"), offset, len(data)))

    header = bytearray()
    header.extend(b"GDPC")
    header.extend(struct.pack("<IIII", 2, 4, 2, 0))  # pack_ver=2, engine=4.2.0
    header.extend(struct.pack("<I", 0))  # flags (not encrypted)
    file_base_pos = len(header)
    header.extend(struct.pack("<Q", 0))  # placeholder for file_base
    header.extend(b"\x00" * (16 * 4))  # reserved[16]
    header.extend(struct.pack("<I", len(entries)))
    for raw_path, off, size in entries:
        padded_len = (len(raw_path) + 3) & ~3
        padded = raw_path.ljust(padded_len, b"\x00")
        header.extend(struct.pack("<I", len(padded)))
        header.extend(padded)
        header.extend(struct.pack("<QQ", off, size))
        header.extend(b"\x00" * 16)  # md5
        header.extend(struct.pack("<I", 0))  # entry flags

    file_base = len(header)
    struct.pack_into("<Q", header, file_base_pos, file_base)
    with open(path, "wb") as f:
        f.write(header)
        f.write(payload)


class TestGodotAdapter(unittest.TestCase):
    @staticmethod
    def dictionary(pairs):
        import zstandard
        strings = bytearray()
        tokens = bytearray()
        for i, pair in enumerate(pairs):
            for value in pair:
                data = value.encode('utf-8')
                strings.extend(struct.pack('<II', 4, len(data)) + data + bytes(-len(data) % 4))
            for token in (0x83 + (2 * i << 8), 0xd4, 0x83 + ((2 * i + 1) << 8)):
                tokens.extend(struct.pack('<II', token, 1))
        body = struct.pack('<IIII', 0, len(pairs) * 2, 0, len(tokens) // 8) + strings + tokens
        return struct.pack('<4sII', b'GDSC', 101, len(body)) + zstandard.ZstdCompressor().compress(body)

    def test_compiled_dictionary_pairs_keys_and_rejects_damaged_resource(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        game = root / 'game'
        game.mkdir()
        en = self.dictionary([('a', 'Hello'), ('b', 'Wait %s'), ('c', 'Later')])
        cn = self.dictionary([('b', '等待'), ('a', '你好'), ('d', '其他')])
        _build_pck_v2(game / 'game.pck', {'res://locale/en.gdc': en, 'res://locale/zh_CN.gdc': cn,
                                         'res://damaged.gdc': en[:-4]})
        project = Project('gd', projects_dir=root / 'projects')
        project.save_meta(engine='godot', game_dir=str(game))
        summary = GodotAdapter().extract(project, str(game))
        self.assertEqual((summary['pck_entries_read'], summary['failed_count']), (2, 1))
        self.assertEqual([(r['text'], r['dst']) for r in load_json(project.ui_path)['items']],
                         [('Hello', '你好'), ('Wait %s', ''), ('Later', '')])

    def test_dialogue_resource_numeric_order_and_branch_shape(self):
        from adapters.godot.localization import dialogue_resource
        block = '\n"%d": {\n"type": &"%s",\n"text": "%s"\n},'
        records = [(10, 'title', 'introChi'), (11, 'dialogue', '你好'), (12, 'response', '继续'),
                   (2, 'title', 'introJap'), (3, 'dialogue', 'こんにちは'), (4, 'response', '進む')]
        script = '\nlines = {' + ''.join(block % r for r in records) + '\nraw_text = "duplicate"'
        rows = dialogue_resource('dialog.tres', script)
        self.assertEqual([(r['line'], r['kind'], r['dst']) for r in rows],
                         [(3, 'dialogue', '你好'), (4, 'choice', '继续')])
        mismatch = script.replace('"response"', '"dialogue"', 1)
        self.assertFalse(any(row['dst'] for row in dialogue_resource('dialog.tres', mismatch)))

    def test_detect_and_extract_pck_v2_and_loose(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)

            _build_pck_v2(os.path.join(gdir, "demo.pck"), {
                "res://scenes/main.tscn": b'[node name="Label"]\ntext = "Start Adventure"\ntooltip_text = "Click to begin"\n',
                "res://scripts/ui.gd": b'func _ready():\n\tvar s = tr("Options Menu")\n',
                "res://locale/strings.csv": b'keys,en\nUI_PLAY,"Play Game"\n',
                "res://locale/zh.po": b'msgid ""\nmsgstr ""\nmsgid "Exit Game"\nmsgstr ""\n',
                "res://story/intro.dtl": b'# comment\nAlice: Welcome back, traveler!\n',
            })

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, GodotAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["pck_files"], 1)
            self.assertEqual(res["pck_entries_read"], 5)
            self.assertEqual(res["failed_count"], 0)
            self.assertFalse(res["sealed"])

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui = json.load(f)
            texts = {it["text"] for it in ui["items"]}
            self.assertIn("Start Adventure", texts)
            self.assertIn("Click to begin", texts)
            self.assertIn("Options Menu", texts)
            self.assertIn("Play Game", texts)
            self.assertIn("Exit Game", texts)
            with open(proj.contexts_path, encoding='utf-8') as stream:
                entry, = json.load(stream)['scenes'][0]['entries']
            self.assertEqual((entry['speaker'], entry['text'], entry['line']), ('Alice', 'Welcome back, traveler!', 2))
            self.assertNotIn(entry['text'], texts)

    def test_sexy_gamblers_godot_locale_csv_loose_and_pck(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        game = root / 'copy'
        locales = 'ContentPacks/Localization/locales'
        story = game / locales / 'story_intro.csv'
        story.parent.mkdir(parents=True)
        story.write_text(
            'key,Japanese,English,zh-TW,zh_CN,Korean,speaker\n'
            'a,こんにちは,"Hello, {hero}!",「你好，{hero}！」,你好！,안녕하세요,Unknown\n'
            'b,良い朝です,Good morning!,早安！,早上好！,좋은 아침,Invented Name\n'
            'c,本を取る,Take %s.,拿起來。,拿起来。,책을 집어,Unknown\n'
            'd,準備中,,等一下。,请等一下。,잠깐만,Unknown\n'
            'e,次へ,"First line.\nSecond line.","第一行。\n第二行。",,다음,Unknown\n',
            encoding='utf-8-sig',
        )
        packed_ui = (
            'keys,ko,ja,繁體中文,简体中文,en\r\n'
            'button,저장,セーブ,[b]儲存[/b],[b]保存[/b],[b]Save[/b]\r\n'
            'back,돌아가기,戻る,[i]返回[/i],返回,[b]Back[/b]\r\n'
            'help,도움말,ヘルプ,說明,Help,Help\r\n'
            'score,점수,点数,分數：%d,得分：%d,Score: %d\r\n'
        )
        pck_story = 'id,ja,zh-Hant,original\nline,お帰り,歡迎回來,Welcome home!\n'
        _build_pck_v2(str(game / 'fixture.pck'), {
            f'res://{locales}/ui.csv': packed_ui.encode('utf-8-sig'),
            f'res://{locales}/story_packed.csv': pck_story.encode('utf-8'),
        })
        project = Project('godot-csv', projects_dir=root / 'projects')
        project.add_or_update_installation(str(game), engine='godot')

        result = GodotAdapter().extract(project, str(game))
        self.assertEqual(result['pck_entries_read'], 2)
        self.assertEqual((result['existing_chinese'], result['missing']), (7, 2))
        self.assertIs(project.stats()['chinese_localization']['has_chinese'], True)
        scenes = load_json(project.contexts_path)['scenes']
        self.assertEqual([scene['file'] for scene in scenes],
                         [f'{locales}/story_intro.csv', f'{locales}/story_packed.csv'])
        dialogue = [row for scene in scenes for row in scene['entries']]
        self.assertEqual([(r['text'], r['dst']) for r in dialogue], [
            ('Hello, {hero}!', '「你好，{hero}！」'), ('Good morning!', '早上好！'), ('Take %s.', ''),
            ('First line.\nSecond line.', '第一行。\n第二行。'), ('Welcome home!', '歡迎回來'),
        ])
        self.assertTrue(all((r['kind'], r['role'], r['speaker'], r['speaker_known']) ==
                            ('dialogue', '未知人物', None, False) for r in dialogue))
        ui = load_json(project.ui_path)['items']
        self.assertEqual([(r['text'], r['dst'], r['kind'], r['role']) for r in ui], [
            ('[b]Save[/b]', '[b]保存[/b]', 'ui', '界面'), ('[b]Back[/b]', '', 'ui', '界面'),
            ('Help', '說明', 'ui', '界面'), ('Score: %d', '得分：%d', 'ui', '界面'),
        ])
        self.assertEqual(project.load_cache(), {r['text']: r['dst'] for r in dialogue + ui if r['dst']})
        self.assertTrue(all(r['translation_source'] == 'builtin' for r in dialogue + ui if r['dst']))

    def test_ordinary_csv_keeps_legacy_scan_even_in_story_file(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'story_ordinary.csv').write_text(
            'id,source,description\n'
            'Not a source key,"Legacy menu text",Another legacy line\n'
            'Standalone legacy row\n'
            'id2,INTERNAL_ID,res://image.png\n',
            encoding='utf-8',
        )
        proj = _FakeProj(str(root))
        GodotAdapter().extract(proj, str(root))
        self.assertEqual(load_json(proj.contexts_path)['scenes'], [])
        self.assertEqual([(r['text'], r['dst'], r['type']) for r in load_json(proj.ui_path)['items']], [
            ('Legacy menu text', '', 'godot_csv'), ('Another legacy line', '', 'godot_csv'),
            ('Standalone legacy row', '', 'godot_csv'),
        ])

    def test_locale_csv_without_english_uses_japanese_source_only(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'ui.csv').write_text('key,ko,ja,zh-Hant\n1,설명,説明,說明\n2,다음,,下一頁\n', encoding='utf-8')
        (root / 'zh_only.csv').write_text('key,zh-CN\n1,只有译文\n', encoding='utf-8')
        proj = _FakeProj(str(root))
        GodotAdapter().extract(proj, str(root))
        self.assertEqual([(r['text'], r['dst']) for r in load_json(proj.ui_path)['items']], [('説明', '說明')])

    def test_encrypted_directory_reason_has_no_ocr_redirect(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'sealed.pck').write_bytes(struct.pack('<4sIIIIIQ', b'GDPC', 2, 4, 2, 0, 1, 0))
        proj = _FakeProj(str(root))
        result = GodotAdapter().extract(proj, str(root))
        self.assertTrue(result['sealed'])
        self.assertIn('中文情况未知', result['reason'])
        self.assertIn('封包目录已加密，无法离线提取', result['reason'])
        self.assertNotIn('OCR', result['reason'])
        failure, = load_json(proj.audit_path)['failed_files']
        self.assertEqual(failure['reason'], 'encrypted_directory')


    def test_survivor_wuxia_embedded_binary_pck_has_unknown_coverage(self):
        # SurvivorWuxia.exe: only an embedded PCK v4, with compiled resources.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        name = b"res://ui.zh.translation\0"
        header = struct.pack("<4sIIIIIQQ", b"GDPC", 4, 4, 7, 2, 0, 40, 40)
        pck = header + struct.pack("<II", 1, len(name)) + name + bytes(36)
        (root / "SurvivorWuxia.exe").write_bytes(b"MZ" + pck + struct.pack("<Q4s", len(pck), b"GDPC"))
        proj = _FakeProj(str(root))
        result = GodotAdapter().extract(proj, str(root))
        self.assertEqual(result["compiled_binary_entries"], 1)
        self.assertEqual(result["ui_items"], 0)
        self.assertTrue(result["sealed"])
        audit = json.loads(Path(proj.audit_path).read_text(encoding="utf-8"))
        self.assertTrue(audit["scan"]["sealed"])
        self.assertIsNone(audit["missed_count"])
        for clue in ("PCK v4", "中文情况未知"):
            self.assertIn(clue, result["reason"])

    def test_zero_extract_reason_identifies_unreadable_resources(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "empty_godot")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)
            ad = GodotAdapter()
            res = ad.extract(_FakeProj(pdir), gdir)
            self.assertEqual(res["ui_items"], 0)
            self.assertIn("可读文本资源", res.get("reason", ""))



if __name__ == "__main__":
    unittest.main()
