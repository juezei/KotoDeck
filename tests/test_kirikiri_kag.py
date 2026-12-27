"""自制 KAG 脚本夹具，仅测试编码和文本解析。"""
import codecs
import json
import unittest

from adapters.kirikiri.kag import decode_script, parse_script


class DecodeScriptTests(unittest.TestCase):
    def test_bom_and_explicit_encodings_preserve_newlines(self):
        text = "*序章|雨\r\n静かな朝。[p]\r次の頁。\n"
        for encoding, bom in (
            ("utf-8", codecs.BOM_UTF8), ("utf-16-le", codecs.BOM_UTF16_LE),
            ("utf-16-be", codecs.BOM_UTF16_BE), ("cp932", b""),
        ):
            with self.subTest(encoding=encoding):
                raw = text.encode(encoding)
                self.assertEqual(decode_script(bom + raw), (text, encoding))
                self.assertEqual(decode_script(raw, encoding), (text, encoding))
                self.assertEqual(decode_script(bom + raw, encoding), (text, encoding))

    def test_no_bom_with_script_syntax(self):
        text = "*start\n日本語[p]"
        for encoding in ("utf-8", "utf-16-le", "utf-16-be", "cp932"):
            with self.subTest(encoding=encoding):
                self.assertEqual(decode_script(text.encode(encoding)), (text, encoding))
        self.assertEqual(decode_script(b"Hello[p]"), ("Hello[p]", "utf-8"))

    def test_ambiguous_decoding_requires_choice(self):
        data = b"\xc2\xa1[p]"
        with self.assertRaisesRegex(ValueError, "歧义"):
            decode_script(data)
        for name in ("utf-8", "cp932"):
            self.assertEqual(decode_script(data, name), (data.decode(name), name))

    def test_invalid_bytes_and_conflicting_bom(self):
        for data, encoding in (
            (b"", "auto"), (b"\xff\xfeA", "auto"), (b"\xfe\xfe\x01", "auto"),
            (b"\x00\x01\x02\x03", "auto"), (b"\x81", "cp932"), (b"\xff", "utf-8"),
            (b"hello", "latin1"), (codecs.BOM_UTF8 + b"hello", "utf-16-le"),
        ):
            with self.subTest(data=data, encoding=encoding), self.assertRaisesRegex(ValueError, "[一-龥]"):
                decode_script(data, encoding)


class ParseScriptTests(unittest.TestCase):
    def test_word_wrap_speaker_repeated_label_and_clicks(self):
        source = (
            '*town|Test title\r\n[er]\\\r\n[nowait]\\\r\n'
            '[wrap text="＜Moon"]＜Moon [wrap text="Fox＞"]Fox＞\r\n[endnowait]\\\r\n'
            '[wrap text="　Good"]　Good  [wrap text="morning."]morning.[l]'
            '[backlay][image storage="sun.png"][wrap text="Ready?"]Ready?[p]\r\n'
            '*town|\r\n[er]\\\r\n[wrap text="The"]The [wrap text="day."]day.[p]'
        )
        scenes, stats = parse_script(source, "scenario/open.ks")
        self.assertEqual((scenes, stats), parse_script(source, "scenario/open.ks"))
        self.assertEqual(stats["kind"], "story")
        self.assertEqual(stats["unknown_tags"], {})
        self.assertEqual([s["line"] for s in scenes], [1, 7])
        self.assertEqual([s["label"] for s in scenes], ["town", "town"])
        self.assertEqual([s["count"] for s in scenes], [2, 1])
        self.assertEqual(len({s["scene_id"] for s in scenes}), 2)
        entries = [e for s in scenes for e in s["entries"]]
        self.assertEqual([e["line"] for e in entries], [6, 6, 9])
        self.assertEqual(len({e["id"] for e in entries}), 3)
        self.assertEqual([e["text"] for e in entries], ["Good morning.", "Ready?", "The day."])
        self.assertEqual([e["speaker"] for e in entries], ["Moon Fox", "Moon Fox", None])
        self.assertEqual([e["type"] for e in entries], ["dialogue", "dialogue", "narration"])
        self.assertEqual([t["offset"] for t in entries[0]["tags"]], [0, 5, 13])
        json.dumps([scenes, stats])

    def test_link_only_visible_choices_and_line_numbers(self):
        source = (
            '*選択|表示名\n進む？[l][link target="*a" exp="f.x[0] = 1"]はい[endlink]'
            '[link\n target=\'*b\']いいえ[endlink]\n@link target=*c\n待つ\n@endlink\n'
            '@jump storage=hidden.ks target=*hidden\n[button graphic=save hint="Save"]'
        )
        scenes, stats = parse_script(source, "select.ks")
        entries = scenes[0]["entries"]
        self.assertEqual([e["text"] for e in entries], ["進む？", "はい", "いいえ", "待つ"])
        self.assertEqual([e["line"] for e in entries], [2, 2, 3, 5])
        self.assertTrue(all(e["type"] == "choice" for e in entries[1:]))
        self.assertEqual(stats["choices"], 3)
        self.assertIn('*a', entries[1]["tags"][0]["raw"])

    def test_comments_tjs_macros_ignore_and_jump_excluded(self):
        text = (
            '  ; comment[p]\n\t// skip\n@macro name=ui\n*bad\nsecret[p]\n@endmacro\n'
            '[macro name=outer][macro name=inner]secret[endmacro]hidden[endmacro]\n'
            '@iscript\nvar a = "[endscript]"; // [endscript]\nvar b = [1, 2];\n@endscript\n'
            '[iscript]f.x = "not a line";[endscript][ignore exp="true"]hidden[p][endignore]\n'
            '[eval exp="f.i = a[1]"][jump target="*branch"]\n'
            '@unknown name="not a speaker"\nVisible[p]'
        )
        scenes, stats = parse_script(text, "main.ks")
        self.assertEqual(stats["scripts"], 2)
        self.assertEqual(stats["macros"], 3)
        self.assertEqual(stats["unknown_tags"], {"unknown": 1})
        self.assertEqual(stats["entries"], 1)
        self.assertEqual(scenes[0]["label"], "start")
        entry = scenes[0]["entries"][0]
        self.assertEqual(entry["text"], "Visible")
        self.assertIsNone(entry["speaker"])

    def test_code_and_asset_paths_are_not_dialogue(self):
        text = (
            '*start\nvar names = ["internal"];\nf.title = names[0];\nkag.update();\n'
            'folder/art.png[p]Read on[jump target="*internal"]'
        )
        scenes, _ = parse_script(text, "main.ks")
        self.assertEqual([e["text"] for e in scenes[0]["entries"]], ["Read on"])
        self.assertNotIn("internal", json.dumps(scenes))

    def test_nested_conditions_and_inline_metadata(self):
        source = (
            '*a\n[if exp="f.items[0]"]春[r][ruby text="そら"]空[emb exp="f.a"]'
            '[Effect note="a]b"][p]\n@if exp=f.b\n東[p]\n@else\n西[p]\n@endif\n'
            '[else]冬[p][endif]終[p]'
        )
        scenes, stats = parse_script(source, "season.ks")
        self.assertEqual(stats["unknown_tags"], {"effect": 1})
        entries = scenes[0]["entries"]
        self.assertEqual([e["text"] for e in entries], ["春空", "東", "西", "冬", "終"])
        self.assertEqual([t["offset"] for t in entries[0]["tags"]], [1, 1, 2, 2, 2])
        self.assertEqual(entries[0]["tags"][1]["raw"], '[ruby text="そら"]')
        self.assertNotEqual(entries[1]["branch"], entries[2]["branch"])
        self.assertEqual(len(entries[2]["conditions"]), 2)
        self.assertNotIn("branch", entries[4])
        json.dumps([scenes, stats])

    def test_escapes_and_continuation(self):
        text = '[[ABC] [font face="test\\"]value"]Good[r]day[p]con\\\ntinue[p]'
        scenes, _ = parse_script(text, "scene.ks")
        self.assertEqual([e["text"] for e in scenes[0]["entries"]], ["[ABC] Good day", "continue"])

    def test_system_macro_and_non_script(self):
        for path, body, kind in (
            ("scenario/macros.ks", "@macro name=a\nlabel[p]\n@endmacro", "macro"),
            ("SYSTEM\\window.KS", "開く[p]", "system"),
            ("scenario/menu.ks", "開く[p]", "system"),
            ("scenario/first.ks", "[button target=*menu hint=Save][s]", "system"),
            ("scenario/first.ks", "*start\n開く[p]", "story"),
            ("startup.tjs", "anything[p]", "unsupported"),
            ("data.scn", "anything[p]", "unsupported"),
            ("noise.ks", "plain data without markers", "system"),
        ):
            with self.subTest(path=path):
                scenes, stats = parse_script(body, path)
                self.assertEqual(stats["kind"], kind)
                self.assertEqual(bool(scenes), kind == "story")

    def test_unclosed_constructs_do_not_leak(self):
        for tail in ('[link target=*bad]secret', '[macro name=bad]secret', '@iscript\nsecret', '[bad x="secret'):
            with self.subTest(tail=tail):
                scenes, stats = parse_script("ok[p]\n" + tail, "broken.ks")
                self.assertEqual([e["text"] for e in scenes[0]["entries"]], ["ok"])
                self.assertGreater(stats["malformed"], 0)
