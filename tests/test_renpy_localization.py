"""Temporary Ren'Py fixtures modeled on the three Chinese comparison reports."""
from pathlib import Path
import pickle
import struct
import tempfile
import unittest
import zlib

from adapters import get_adapter
from adapters.renpy.extractor import extract_renpy_game
from adapters.renpy.rpyc_reader import _DummyNode, extract_from_rpyc_and_rpa
from core.common import load_json
from core.project import Project
from tests.test_rpyc_reader import _build_rpc2_bytes, _write_rpa3


def node(kind, line, **fields):
    return _DummyNode(_renpy_type='renpy.ast.' + kind, linenumber=line, **fields)


def rpc2(*slots):
    data = bytearray(b'RENPY RPC2' + bytes(12 * (len(slots) + 1)))
    for index, statements in enumerate(slots):
        compressed = zlib.compress(pickle.dumps(({}, statements), protocol=2))
        struct.pack_into('<III', data, 10 + index * 12, index + 1, len(data), len(compressed))
        data.extend(compressed)
    return bytes(data)


class RenPyLocalizationTests(unittest.TestCase):
    def test_compiled_player_input_preserves_character_variable_and_interpolation(self):
        self.write('actor.rpyc', rpc2([
            node('Define', 1, varname='p', code='Character("[hero]")'),
            node('Define', 2, varname='phone', code='Character("[hero](Phone)")'),
            node('Define', 3, varname='npc', code='Character("[someone](Phone)")'),
            node('Label', 4, name='start', block=[
                node('Python', 5, code='hero = renpy.input("Name")'),
                node('Say', 6, who='p', what='Hello there'),
                node('Say', 7, who='phone', what='Calling now'),
                node('Say', 8, who='npc', what='Who is this?'),
            ]),
        ]))
        self.extract()
        self.assertEqual([(e['speaker_id'], e['speaker']) for e in self.entries[:2]],
                         [('p', '[hero]'), ('phone', '[hero](Phone)')])
        self.assertIsNone(self.entries[2]['speaker_id'])

    def test_same_turn_requires_an_adjacent_nvl_speaker_with_matching_callback(self):
        self.write('script.rpy', '''define a = Character("Anna", kind=nvl, callback=chat)
define b = Character("Bo", kind=nvl, callback=chat)
define cSame = Character(None, kind=nvl, callback=chat)
define otherSame = Character(None, kind=nvl, callback=other)
label start:
    a "Hello there"
    cSame "Still here"
    b "..."
    cSame "New turn"
    cSame "One more"
    otherSame "Different callback"
    b "Last line"
label elsewhere:
    cSame "New label"
''')
        self.extract()
        turns = {row['text']: row.get('speaker_id') for row in self.entries}
        self.assertEqual(turns['Still here'], 'a')
        self.assertEqual(turns['New turn'], 'b')
        self.assertEqual(turns['One more'], 'b')
        self.assertIsNone(turns['Different callback'])
        self.assertIsNone(turns['New label'])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = root / 'novel/game'
        self.game.mkdir(parents=True)
        self.project = Project('story', projects_dir=root / 'projects')
        self.project.save_meta(engine='renpy', game_dir=str(self.game.parent))
        self.adapter = get_adapter('renpy')

    def write(self, rel, script):
        path = self.game / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(script.encode('utf-8') if isinstance(script, str) else script)

    def extract(self):
        result = self.adapter.extract(self.project, str(self.game.parent))
        scenes = load_json(self.project.contexts_path)['scenes']
        self.entries = [row for scene in scenes for row in scene['entries']]
        self.ui = load_json(self.project.ui_path)['items']
        return result

    def test_active_ui_declarations_and_shadowed_compiled_literals(self):
        self.write('story.rpy', '''define m = Character("Mai")
label start:
    m "[mc]?!"
    menu .answer:
        "Go back":
            pass
    $ ui = ["Look around"]  # "Stale"
translate chinese strings:
    old "Inactive"
    new "过时"
''')
        self.write('story.rpyc', rpc2([node('SLDisplayable', 12, positional=['"Stale"'])]))
        self.write('extra.rpyc', rpc2([node('SLDisplayable', 7, positional=['get("Check bag")'])]))
        self.write('tl/chinese/story.rpy', '''translate chinese strings:
    old "Stale"
    new "过时"
    old "Look around"
    new "环顾四周"
    old "Check bag"
    new "查看背包"
    old "Inactive"
    new "过时"
''')
        self.write('tl/chinese/common.rpy', '''translate chinese strings:
    old "Show history"
    new "显示历史"
    old "No translation"
    new ""
''')
        self.extract()
        self.assertEqual([r['text'] for r in self.entries], ['[mc]?!', 'Go back'])
        self.assertEqual({r['text']: r['dst'] for r in self.ui if r['type'] == 'ui_ts'},
                         {'Look around': '环顾四周', 'Check bag': '查看背包', 'Show history': '显示历史'})

    def test_my_bully_messages_in_branches_history_and_script(self):
        # My Bully CSV ch2ep1:110, phone:2901/2906 and ch2ep3:1118. Calls are synthetic.
        self.write('ch2ep1.rpy', '''label start:
    $ send_phone_message(e, "About that...")
    $ send_phone_message(e, _("WOW"))
    $ send_phone_message(e, text="hey, [mc]")
    $ send_phone_message(e, dynamic_text)
    $ send_phone_message(e, "images/ch2ep3_202.jpg")
    "images/ch2ep3_202.jpg"
    "About that..."
''')
        self.write('phone.rpy', '''init python:
    if flag:
        send_phone_message(e, "WOW")
    else:
        send_phone_message(
            e, "hey, [mc]" if second else "OK")
    profile = "Find the hidden button."
''')
        self.write('tl/chinese/phone.rpy', '''translate chinese strings:
    old "About that..."
    new "关于那件事……"
    old "WOW"
    new "哇"
    old "hey, [mc]"
    new "嗨，[mc]"
    old "Unused orphan"
    new "过期"
''')
        result = self.extract()
        self.assertEqual(result['tl_imported'], 3)
        self.assertEqual([(e['text'], e['dst']) for e in self.entries], [('About that...', '关于那件事……')])
        self.assertEqual([(e['line'], e['text'], e['dst']) for e in self.ui], [
            (2, 'About that...', '关于那件事……'), (3, 'WOW', '哇'), (4, 'hey, [mc]', '嗨，[mc]'),
            (3, 'WOW', '哇'), (5, 'hey, [mc]', '嗨，[mc]'), (5, 'OK', ''), (7, 'Find the hidden button.', ''),
        ])
        self.assertEqual(len({row['position_id'] for row in self.ui}), len(self.ui))
        self.assertTrue(all(row['translation_source'] == 'builtin' for row in self.ui if row['dst']))

    def test_my_place_compiled_identifiers_and_strings_across_files(self):
        # MY PLACE IS CURSED: two RPC2 slots, Translate/TranslateSay, menu and PhoneTexting UI.
        say = node('Say', 8, who='PLAYER', what='Same line')
        second = node('Say', 12, who='PLAYER', what='Same line')
        self.write('Class_Version060.rpyc', rpc2([
            node('Label', 2, name='start', block=[say, second, node('Menu', 20, items=[('Leave', 'True', [])]),
                                                 node('Say', 21, what='[PlayerName]!')])
        ], [node('Label', 2, name='start', block=[
            node('Translate', 8, identifier='start_a', language=None, block=[say]),
            node('TranslateSay', 12, identifier='start_b', language=None, what=second.what),
        ])]))
        self.write('PhoneTexting.rpyc', rpc2([
            node('Python', 9, code=node('PyCode', 9, source='send_phone_message(e, "hey")\nnotify(_("Ready"))')),
        ]))
        self.write('tl/schinese/all.rpyc', rpc2([
            node('TranslateSay', 1, identifier='start_b', language='schinese', what='第二处'),
            node('Translate', 4, identifier='start_a', language='schinese', block=[node('Say', 5, what='第一处')]),
            node('Translate', 7, identifier='old', language='schinese', block=[node('Say', 8, what='过期')]),
            node('Init', 9, block=[node('TranslateString', n, language='schinese', old=src, new=dst)
                                   for n, src, dst in [(10, 'Leave', '离开'), (11, 'hey', '嗨'), (12, 'Ready', '好了')]]),
        ]))
        report = self.extract()
        self.assertEqual([row['dst'] for row in self.entries], ['第一处', '第二处', '离开'])
        self.assertEqual([(row['text'], row['dst']) for row in self.ui], [('hey', '嗨'), ('Ready', '好了')])
        self.assertEqual((report['rpyc_files'], report['tl_imported']), (2, 4))
        preview = self.adapter.localization_preview(str(self.game), offset=1, limit=1)
        self.assertTrue(preview['has_more'])
        self.assertEqual(preview['rows'][0]['dst'], '第一处')

    def test_butterfly_archive_traditional_and_loose_override(self):
        # Butterfly Soup archive layout and a short excerpt from 4_min:2134.
        _write_rpa3(self.game / 'archive.rpa', {
            '4_min.rpy': b'label end:\n    "- Any food artificially\n    colored to look blue."\n    "One"\n    "Two"\n',
            'screens.rpy': b'screen about():\n    textbutton _("About") action Return()\n',
            'tl/traditional_chinese/4_min.rpy': b'translate traditional_chinese end_a:\n    # "One"\n    "Old"\n',
            'tl/traditional_chinese/4_min.rpyc': rpc2([node('TranslateString', 7, old='Two', new='舊版')]),
            'tl/traditional_chinese/screens.rpyc': rpc2([node('TranslateString', 4, old='About', new='關於')]),
            'tl/japanese/4_min.rpy': 'translate japanese strings:\n    old "Two"\n    new "二"'.encode(),
        })
        self.write('tl/traditional_chinese/4_min.rpy', r'''translate traditional_chinese end_a:
    # "One"
    "第一句"
translate traditional_chinese end_b:
    # "- Any food artificially\n    colored to look blue."
    "染藍的食物。"
''')
        report = self.extract()
        self.assertEqual(report['coverage_summary']['scripts'], 2)
        self.assertEqual([row['dst'] for row in self.entries], ['染藍的食物。', '第一句', ''])
        self.assertEqual([(r['text'], r['dst']) for r in self.ui], [('About', '關於')])
        self.assertEqual(self.entries[0]['end_line'], 3)
        self.assertEqual(self.entries[1]['position_ordinal'], 1)

    def test_reextract_preserves_source_and_only_uses_current_pairs(self):
        self.project.update_cache({'Go': '人工', 'Untranslated': '历史'}, source='manual', status='locked')
        self.write('script.rpy', '''label start:
    "Go"
    "Untranslated"
    "No translation"
    "Old!"
    "Hello [mc]"
    "Empty"
    "Japanese"
    "Go"
''')
        self.write('tl/简体中文/script.rpy', '''# game/script.rpy:2
translate schinese start_1:
    # "Go"
    "出发"
# game/script.rpy:9
translate schinese start_2:
    # "Go"
    "走吧"
translate schinese strings:
    old "No translation"
    new "Different English"
    old "Old"
    new "旧句"
    old "Hello [mc]"
    new "你好"
    old "Empty"
    new " "
    old "Japanese"
    new "行きます"
''')
        self.write('tl/schinese/nexttrans_strings.rpy', 'translate schinese strings:\n    old "Empty"\n    new "旧导出"')
        self.extract()
        self.assertEqual([r['dst'] for r in self.entries], ['出发', '', '', '', '', '', '', '走吧'])
        self.assertEqual(self.project.load_cache()['Go'], '人工')
        self.write('tl/简体中文/script.rpy', '')
        self.extract()
        self.assertTrue(all(not r['dst'] and 'translation_source' not in r for r in self.entries))
        self.assertEqual(len(self.entries), 8)

    def test_compiled_archive_with_explicit_id_and_corrupt_neighbor(self):
        self.write('story.rpy', 'label start:\n    "Hello" id opening\n    "Hello"\n')
        _write_rpa3(self.game / 'archive.rpa', {
            'tl/tw/zh.rpyc': _build_rpc2_bytes(({}, [node('Translate', 1, language='tw', identifier='opening',
                                                         block=[node('Say', 2, what='你好')])])),
            'tl/tw/bad.rpyc': b'broken', 'tl/ja/bad.rpyc': b'ignored',
        })
        result = self.extract()
        self.assertEqual([e['dst'] for e in self.entries], ['你好', ''])
        self.assertEqual(result['rpyc_failed_count'], 1)
        self.assertEqual(result['coverage_summary']['failures'][0]['file'], 'tl/tw/bad.rpyc')

    def test_raw_single_say_and_inline_translations(self):
        self.write('story.rpyc', rpc2([node('Label', 1, name='start', block=[
            node('Say', 2, what='Hello'), node('Say', 3, what='Hello'),
        ])]))
        self.write('tl/cn/story.rpyc', rpc2([
            node('TranslateSay', 7, identifier='start_6a74df3e_1', language='cn', what='第二次'),
            node('TranslateSay', 9, identifier='start_6a74df3e', language='cn', what='第一次'),
        ]))
        self.write('inline.rpy', '''label next:
    "Before"
    "你还好吗？"
    "日本語"
translate schinese next_test:
    # "Before"
    "之前"
translate french next_test:
    "Avant"
''')
        self.write('extras.rpyc', rpc2([
            node('TranslateSay', 3, language=None, identifier='custom', what='Look'),
            node('TranslateSay', 4, language='zh', identifier='custom', what='看'),
            node('TranslateString', 5, language='zh', old='Orphan', new='过期'),
        ]))
        self.extract()
        self.assertEqual([(r['text'], r['dst']) for r in self.entries], [
            ('Before', '之前'), ('你还好吗？', '你还好吗？'), ('日本語', ''),
            ('Look', '看'), ('Hello', '第一次'), ('Hello', '第二次'),
        ])
        self.assertEqual(self.ui, [])

    def test_declared_phone_body_attachments_and_bare_calls(self):
        self.write('phone.rpy', '''init python:
    def send_phone_message(who, message, image=None):
        pass
label start:
    call send_phone_message("Recipient", "hey", "sticker") from _call_1
    $ send_phone_message("Recipient", action(), "sticker")
    $ send_phone_message("Recipient", "OK", "images/item.jpg")
    $ send_phone_message("Recipient", "[mc]?!")
    $ send_phone_message("Recipient", _("Hi [mc]"))
    $ send_phone_message("Recipient", "hey")
''')
        self.write('tl/chinese/phone.rpy', '''translate chinese strings:
    old "hey"
    new "嗨"
    old "OK"
    new "行"
    old "OK"
    new "好的"
    old "Hi [mc]"
    new "你好 [mc]"
''')
        self.extract()
        self.assertEqual([(r['text'], r['dst']) for r in self.ui], [
            ('hey', '嗨'), ('OK', ''), ('Hi [mc]', '你好 [mc]'), ('hey', '嗨'),
        ])

    def test_same_text_empty_translation_stays_empty_and_does_not_match_choice(self):
        self.write('story.rpy', '''label start:
    a "Same"
    a "Same"
    menu:
        "Same":
            pass
''')
        self.write('tl/zh_CN/story.rpy', '''# game/story.rpy:2
translate zh_CN first:
    # a "Same"
    a "相同"
# game/story.rpy:3
translate zh_CN second:
    # a "Same"
    a ""
''')
        self.extract()
        self.assertEqual([r['dst'] for r in self.entries], ['相同', '', ''])

    def test_direct_extractors_slot_two_and_compiled_phone_call(self):
        self.write('plain.rpy', 'label intro:\n    "First"\n')
        self.write('tl/chinese/plain.rpy', '''translate chinese intro_1:
    # "First"
    "首先"
''')
        result = extract_renpy_game(self.game)
        self.assertEqual(result['contexts']['scenes'][0]['entries'][0]['dst'], '首先')
        self.write('next.rpyc', rpc2([], [
            node('TranslateSay', 2, identifier='next_a', what='Welcome'),
            node('Call', 3, label='send_phone_message', arguments=node('ArgumentInfo', 3, arguments=[
                (None, 'a'), ('message', '"WOW"'), ('image', '"images/ch2ep3_202.jpg"')
            ])),
        ]))
        self.write('tl/chinese/next.rpyc', rpc2([], [
            node('TranslateSay', 6, identifier='next_a', language='chinese', what='欢迎'),
            node('TranslateString', 10, language='chinese', old='WOW', new='哇'),
        ]))
        compiled = extract_from_rpyc_and_rpa(self.game)
        self.assertEqual(compiled['contexts']['scenes'][0]['entries'][0]['dst'], '欢迎')
        self.assertEqual([(r['text'], r['dst']) for r in compiled['ui']['items']], [('WOW', '哇')])
        self.assertEqual(self.extract()['tl_imported'], 3)
        rows = self.adapter.localization_preview(str(self.game))['rows']
        self.assertEqual({row['src'] for row in rows}, {'First', 'Welcome', 'WOW'})
