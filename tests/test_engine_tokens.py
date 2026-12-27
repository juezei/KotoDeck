"""D3 控制符回归。只使用自制片段。"""
import unittest

from core.common import get_token_regex, tokens, validate


class EngineTokensTest(unittest.TestCase):
    def test_wolf_complete_commands_and_arguments(self):
        commands = [
            r"\cself[1]", r"\self[0]", r"\CDB[2,\v[\cself[1]],4]", r"\udb[0,1,2]",
            r"\sdb[0,1,2]", r"\sys[5]", r"\r[花,はな]", r"\font[MS Gothic]",
            r"\c[1]", r"\f[12]", r"\i[9]", r"\n[2]", r"\space[3]", r"\ax[-2]",
            r"\ay[1]", r"\@", r"\!", r"\E", r"\-", r"\>", r"\<", r"\.", r"\^", r"\\",
            "{name}", "%1",
        ]
        self.check_round_trip("wolf", commands)
        self.assertEqual(tokens(r"\EHello", "wolf"), [r"\E"])
        for original, changed in (
            (r"\cself[1]", r"\v[1]"), (r"\cself[1]", "[1]"), (r"\C[1]", r"\c[1]"),
            (r"\cdb[0,\v[1],2]", r"\cdb[0,\v[1],3]"), (r"\font[MS Gothic]", r"\font[宋体]"),
            (r"\E", r"\!"), (r"\\c[1]", r"\c[1]"), (r"\v[1]", r"\v[1]]"),
        ):
            with self.subTest(original=original, changed=changed):
                self.assertIsNotNone(validate(original + "花", changed + "鲜花", "wolf"))
        self.assertIsNotNone(validate(r"\cdb[0,\v[1]花", r"\cdb[0,\v[1]鲜花", "wolf"))

    def test_kag_quoted_attributes_escapes_and_directives(self):
        commands = [
            '[emb exp="f.names[0] + \']\'"]', "[ruby text='よみ]かた']", '[wrap text="word"]',
            r'[custom val="a\"]b" flag=true]', '[image\n storage="x y.png"]',
            "[r]", "[p]", "[l]", "[[", "{name}",
        ]
        self.check_round_trip("kirikiri", commands)
        self.assertEqual(tokens("[emb exp=&f.name[2]]", "kirikiri"), ["[emb exp=&f.name[2]]"])
        self.assertIsNone(validate("\ufeff@if exp=x\nYes\n@endif", "\ufeff@if exp=x\n好\n@endif", "kirikiri"))
        src = '@link target="*yes"\nYes\n@endlink'
        self.assertIsNone(validate(src, src.replace("Yes", "同意"), "Kirikiri"))
        for changed in ('@link target="*no"\n同意\n@endlink', '同意\n@link target="*yes"\n@endlink'):
            self.assertIsNotNone(validate(src, changed, "kirikiri"))
        self.assertIsNotNone(validate('[[link]Yes', '[link]同意', 'kirikiri'))
        self.assertIsNotNone(validate('[link target="x]Yes[endlink]', '[link target="x]好[endlink]', 'kirikiri'))

    def check_round_trip(self, engine, commands):
        src = "花".join(commands) + "花"
        dst = "鲜花".join(commands) + "鲜花"
        self.assertEqual(get_token_regex(engine).findall(src), commands)
        self.assertEqual(tokens(src, engine), commands)
        self.assertIsNone(validate(src, dst, engine))
        for index, token in enumerate(commands):
            with self.subTest(engine=engine, token=token):
                self.assertIsNotNone(validate(src, dst.replace(token, "", 1), engine))
                self.assertIsNotNone(validate(src, dst.replace(token, token * 2, 1), engine))
                changed = commands.copy()
                changed[index], changed[index - 1] = changed[index - 1], changed[index]
                self.assertIsNotNone(validate(src, "鲜花".join(changed) + "鲜花", engine))

    def test_kag_pairing_branches_and_text_scope(self):
        src = '[if exp="f.on"][link target="*yes"]Yes[endlink][else]No[endif]'
        dst = src.replace("Yes", "同意").replace("No", "拒绝")
        self.assertIsNone(validate(src, dst, "kirikiri"))
        for bad in (
            dst.replace("*yes", "*no"), dst.replace("f.on", "f.off"),
            dst.replace("同意[endlink]", "[endlink]同意"), dst.replace("[else]拒绝", "拒绝[else]"),
            dst.replace("[endlink]", ""), dst.replace("[endif]", "[endif][endif]"),
            dst.replace("[endlink][else]", "[else][endlink]"), "移出" + dst,
        ):
            with self.subTest(bad=bad):
                self.assertIsNotNone(validate(src, bad, "kirikiri"))
        for bad in (
            "[link]Yes", "Yes[endlink]", "[link][nowait]Yes[endlink][endnowait]",
            "[if]Yes[else]No[else]No[endif]", "[else]Yes", "[if]Yes[else]No[elsif]No[endif]",
        ):
            with self.subTest(bad=bad):
                self.assertIsNotNone(validate(bad, bad.replace("Yes", "是"), "kirikiri"))

    def test_existing_engines_keep_unordered_placeholder_comparison(self):
        for engine in (None, "renpy", "rpgmaker", "unity", "tyrano", "other"):
            with self.subTest(engine=engine):
                self.assertIsNone(validate("[b]Hello[a]", "[a]你好[b]", engine))
                self.assertEqual(tokens("[b]Hello[a]", engine), ["[a]", "[b]"])
