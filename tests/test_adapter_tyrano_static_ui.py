"""Synthetic display evidence for Tyrano settings, HTML and finite JS labels."""
from pathlib import Path
import tempfile
import unittest

from adapters.tyrano.adapter import TyranoAdapter
from adapters.tyrano.script_ui import ScriptUI, _embedded, _literals, script_items
from core.common import iter_source_texts, load_json
from core.library.project import Project
from 测试.官中对照试验.official_comparison.gold_original_tyrano import _wordless, read


class TyranoStaticUITests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / 'game/resources/app'
        (self.game / 'tyrano').mkdir(parents=True)
        (self.game / 'data/scenario').mkdir(parents=True)
        self.write('tyrano/lang.js', 'const lang={word:{\nconfirm:"Confirm"\n},};')
        self.write('index.html', '<html><body><button>Back</button></body></html>')

    def write(self, rel, text):
        path = self.game / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def extract(self):
        project = Project('ui', projects_dir=self.root / 'projects')
        project.save_meta(engine='tyrano', game_dir=str(self.game))
        result = TyranoAdapter().extract(project, str(self.game))
        entries = [e for _, e in iter_source_texts(load_json(project.contexts_path), load_json(project.ui_path))]
        return result, entries

    def test_settings_require_literal_assignment_and_emb_display(self):
        self.write('data/scenario/config.ks',
                   "[iscript]\ntf.text_sample = 'Preview message.';\n"
                   "tf.unused_label = 'Never displayed.';\n[endscript]\n"
                   '[emb exp="tf.text_sample"]\n[ptext text="Settings"]\n')
        result, entries = self.extract()
        self.assertEqual(result['failed_count'], 0)
        self.assertEqual({e['text'] for e in entries}, {'Preview message.', 'Settings', 'Back', 'Confirm'})
        rows, paths = read({'id': 'sky'}, self.root / 'game')
        self.assertEqual({r['src'] for r in rows}, {e['text'] for e in entries})
        self.assertIn(self.game / 'index.html', paths)
        preview, = [e for e in entries if e['text'] == 'Preview message.']
        self.assertEqual((preview['kind'], preview['file']), ('ui', 'config.ks'))

    def test_emb_rejects_unshown_dynamic_reassigned_and_commented_strings(self):
        template = '[iscript]\n%s\n[endscript]\n[emb exp="tf.preview"]'
        for code in ("tf.other = 'Not shown';", "// tf.preview = 'Comment';",
                     "tf.preview = 'Prefix' + suffix;", "tf.preview = getText();",
                     "tf.preview = 'Old'; tf.preview = getText();",
                     "tf.preview = 'Old'; tf.preview += suffix;"):
            with self.subTest(code=code):
                self.assertEqual(list(_embedded((template % code).splitlines())), [])
        self.assertEqual(list(_embedded((template % "tf.preview = 'Good';").splitlines())),
                         [('tf.preview', 'Good')])

    def test_html_retains_error_controls_and_ignores_code_style_svg_and_comments(self):
        self.write('index.html', '<html><head><title>Not a label</title></head><body>'
                   '<dialog>Loading failed.<br><span>Try again.</span>'
                   '<button>Reload</button><button hidden>Continue</button></dialog>'
                   '<script>const secret = "Script text";</script><style>CSS text</style>'
                   '<svg><g><text>Artwork text</text></g></svg><!-- Comment text -->'
                   '<button aria-label="Help"></button></body></html>')
        _, entries = self.extract()
        self.assertEqual({e['text'] for e in entries},
                         {'Confirm', 'Loading failed.', 'Try again.', 'Reload', 'Continue', 'Help'})
        rows, _ = read({'id': 'sky'}, self.root / 'game')
        self.assertEqual({r['src'] for r in rows}, {e['text'] for e in entries})

    def test_finite_accessibility_map_combines_only_literal_values_and_suffix(self):
        source = 'button.setAttribute("aria-label",({red:"Red",blue:"Blue"})[id]+" tone");'
        self.assertEqual(list(_literals(source)), ['Red tone', 'Blue tone'])
        for bad in ('// ' + source, "'" + source + "'", source.replace('blue:"Blue"', 'blue:getName()'),
                    source.replace('+" tone"', '+suffix'), source.replace('aria-label', 'data-label'),
                    'const labels={red:"Red",blue:"Blue"};'):
            with self.subTest(source=bad):
                self.assertEqual(list(_literals(bad)), [])

    def test_loaded_script_scope_and_unavailable_file_audit(self):
        self.write('data/others/ui.js', '''node.innerHTML='<button aria-label="Open">Go</button>';''')
        self.write('data/others/unused.js', "node.innerHTML='<p>Unused</p>';")
        items, failures = [], []
        collector = ScriptUI(self.game, items, failures)
        collector.scenario(['[loadjs storage="ui.js"]'], 'first.ks')
        collector.finish()
        self.assertEqual({e['text'] for e in items}, {'Open', 'Go', 'Back'})
        self.assertFalse(failures)
        self.assertEqual(list(script_items(self.game, {'../outside.js', 'absent.js'}, failures)), [])
        self.assertEqual(len(failures), 2)
        self.assertTrue(all(f['stage'] == 'loadjs' for f in failures))

    def test_existing_credits_and_direct_labels_remain(self):
        source = ('const c={endingCredits:[{heading:"Credits",lines:["A person","A team"]}]};'
                  'skip.setAttribute("aria-label","Skip ending");')
        self.assertEqual(list(_literals(source)), ['Credits', 'A person', 'A team', 'Skip ending'])

    def test_gold_refuses_missing_settings_display_evidence(self):
        self.write('data/scenario/config.ks', "[iscript]\ntf.text_sample = 'Invisible';\n[endscript]")
        with self.assertRaisesRegex(ValueError, 'display evidence'):
            read({'id': 'sky'}, self.root / 'game')

    def test_independent_wordless_gold_expands_audited_palette_and_guards_changes(self):
        self.write('data/others/eve/config.js',
                   'const c={endingCredits:[\n{heading:"People",lines:["A team"],good:true}\n],\n};')
        game = ('''shell.innerHTML='<button aria-label="Start">Begin</button>';'''
                'document.body.append(shell);'
                'button.setAttribute("aria-label",({red:"Red",blue:"Blue",green:"Green",'
                'yellow:"Yellow",purple:"Purple",aqua:"Aqua"})[id]+" tone");')
        self.write('data/others/eve/game.js', game)
        scene = '[loadjs storage="eve/config.js"]\n[loadjs storage="eve/game.js"]'
        rows = list(_wordless(scene, self.game / 'data/others'))
        self.assertEqual({value for _, value in rows},
                         {'Start', 'Begin', 'People', 'A team', 'Red tone', 'Blue tone',
                          'Green tone', 'Yellow tone', 'Purple tone', 'Aqua tone'})
        self.assertEqual({value for position, value in rows if ':tone:' in position},
                         {value for value in _literals(game) if value.endswith(' tone')})
        self.write('data/others/eve/game.js', game.replace('aqua:', 'white:'))
        with self.assertRaisesRegex(ValueError, 'palette changed'):
            list(_wordless(scene, self.game / 'data/others'))


if __name__ == '__main__':
    unittest.main()
