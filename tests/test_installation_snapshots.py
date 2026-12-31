from pathlib import Path
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.runtime_sources import import_missed, record, review_observations
from core.project import Project
from server.workbench_queries import list_project_scenes


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.p = Project('paper', projects_dir=self.root / 'projects')
        self.adapter = get_adapter('renpy')
        self.a, self.b = self.root / 'A', self.root / 'B'
        for path, count in ((self.a, 2), (self.b, 3)):
            path.mkdir()
            script = 'label start:\n' + ''.join(f'    "{path.name}{i}"\n' for i in range(count))
            (path / 'story.rpy').write_text(script)
        self.key = self.p.add_or_update_installation(str(self.a), engine='renpy')['id']
        self.adapter.extract(self.p, str(self.a))

    def test_version_and_runtime(self):
        p = self.p
        def stamp():
            docs = [load_json(path) for path in (p.contexts_path, p.ui_path, p.audit_path)]
            identities = {(data['installation_id'], data['fingerprint']) for data in docs}
            self.assertEqual(len(identities), 1)
            return identities.pop()

        identity_a = stamp()
        self.assertEqual(identity_a[0], self.key)
        (self.a / 'nexttrans_missed.json').write_text(
            json.dumps({'A0': '', 'New': '', 'Known': '', '\ud800': ''}), encoding='utf-8')
        p.update_cache({'Known': '已知'}, source='manual', status='locked')
        self.assertEqual(import_missed(p, self.a), dict(imported=3, repeated=0, status='refreshed'))
        self.assertEqual(import_missed(p, self.a)['imported'], 0)
        review_observations(p, dict(installation=self.key, confirm='New', source='runtime_missed'))
        self.adapter.extract(p, str(self.a))
        self.assertEqual(set(p.extracted_sources()), {'A0', 'A1', 'New'})
        self.assertEqual(p.stats()['missing'], 3)
        key_b = p.add_or_update_installation(str(self.b), engine='renpy')['id']
        self.assertEqual(p.stats()['total_unique'], 0)
        self.assertEqual(list_project_scenes(p)['total'], 0)
        self.assertIn('待提取', p.stats()['last_extract_reason'])
        self.adapter.extract(p, str(self.b))
        self.assertEqual(p.extracted_sources(), ('B0', 'B1', 'B2'))
        self.assertEqual(stamp()[0], key_b)
        self.assertNotEqual(stamp()[1], identity_a[1])
        p.activate_installation(self.key)
        self.assertEqual(stamp(), identity_a)
        self.assertEqual(set(p.extracted_sources()), {'A0', 'A1', 'New'})
        self.assertEqual(p.get_cached('Known'), '已知')
        self.assertEqual(p.stats()['coverage_summary']['narration'], 2)
        for region in ('A', 'B', 'A'):
            record(p, ['Reading'], 'ocr', region=region, installation=self.key)
        regions = load_json(p.runtime_path)['observations']['ocr']
        self.assertEqual([regions[k]['Reading']['count'] for k in ('A', 'B')], [2, 1])
        self.assertNotIn('Reading', p.extracted_sources())
        review = review_observations(p, {})
        self.assertEqual(sum(row['review'] for row in review['items']), 2)
        review_observations(p, dict(installation=review['installation'], region='A', confirm='Reading'))
        self.adapter.extract(p, str(self.a))
        self.assertEqual(p.extracted_sources().count('Reading'), 1)
        self.assertEqual(load_json(p.ui_path)['items'][-1]['origin'], 'ocr')

    def test_charlie_ocr_position_survives_reextract_and_observation_clear(self):
        from server.workbench_queries import get_scene_entries, search_entries
        # The Charlie’s Trial, excerpt from the archived observation regression.
        text = 'Charlie always said no, and always ended up saying yes.'
        region = '10,20,610,180'
        for box in (region, '14,22,620,180'):
            record(self.p, [text], 'ocr', installation=self.key, region=box)
        review_observations(self.p, dict(installation=self.key, confirm=text, source='ocr', region=region))

        def locate():
            [item] = search_entries(self.p, text, 'all', 1, 50, positions=True)['items']
            [entry] = get_scene_entries(self.p, item['scene_index'], scene_id=item['scene_id'],
                                        position_id=item['position_id'], origin='ocr')['items']
            self.assertEqual((entry['src'], entry['ocr_region'], entry['id']), (text, region, item['position_id']))
            self.assertEqual(item['ocr_region'], region)
            return item['position_id']

        original = locate()
        review_observations(self.p, dict(installation=self.key, op='clear', confirm=True))
        (self.a / 'other.rpy').write_text('translate schinese strings:\n    old "Extra"\n    new "Extra"\n')
        self.adapter.extract(self.p, str(self.a))
        self.assertEqual(locate(), original)
        self.assertEqual(self.p.extracted_sources().count(text), 1)
        self.p.add_or_update_installation(str(self.b), engine='renpy')
        self.adapter.extract(self.p, str(self.b))
        self.assertFalse(search_entries(self.p, text, 'all', 1, 50, positions=True)['items'])

    def test_legacy_unassigned_runtime_file_is_backed_up_and_not_bound(self):
        other = self.p.add_or_update_installation(str(self.b), engine='renpy')['id']
        projects = self.root / 'projects'
        legacy_dir = projects / 'legacy_unassigned'
        legacy_dir.mkdir()
        save_json(legacy_dir / 'meta.json', dict(id=legacy_dir.name, engine='renpy',
                                                game_dir=str(self.b), installations=self.p.get_installations(),
                                                active_installation_id=other, lifecycle_generation=4))
        old = legacy_dir / 'runtime_sources.json'
        save_json(old, dict(version=1, installation=self.key, texts={'Old': 'runtime_missed'}, observations={}))
        before = old.read_bytes()
        legacy = Project(legacy_dir.name, projects_dir=projects)
        self.assertEqual(legacy.meta['text_primary_installation'], 'unassigned')
        [backup] = legacy.meta['unassigned_backups']
        self.assertEqual((legacy_dir / backup).read_bytes(), before)
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(review_observations(legacy, {})['installation'], other)
        self.assertEqual(review_observations(legacy, {})['total'], 0)
        self.assertEqual(legacy.extracted_sources(), ())

    def test_failure_and_cancellation_restore_snapshot(self):
        p = self.p
        files = [Path(f) for f in (p.meta_path, p.ui_path, p.contexts_path, p.audit_path)]
        before = [f.read_bytes() for f in files]
        (self.a / 'story.rpy').write_text('label start:\n    "Changed"\n')
        stop = threading.Event()
        with patch.object(p, 'save_meta', side_effect=ValueError('disk')):
            with self.assertRaisesRegex(ValueError, 'disk'):
                self.adapter.extract(p, str(self.a))
        self.assertEqual(before, [f.read_bytes() for f in files])
        with patch.object(p, 'save_meta', side_effect=lambda **kw: stop.set()):
            self.assertEqual(self.adapter.extract_with_progress(p, str(self.a), lambda _: None, stop), {})
        self.assertEqual(before, [f.read_bytes() for f in files])
        with self.assertRaisesRegex(ValueError, '切换|改变'):
            self.adapter.extract(p, str(self.b))
        self.assertEqual(before, [f.read_bytes() for f in files])
        p.activate_installation(self.key)
        self.assertTrue(p.stats()['snapshot_stale'])

    def review(self, token='preview'):
        return self.adapter.extract_with_progress(self.p, str(self.a), lambda _: None, None, review=token)

    def test_reextract_preview_undo_and_late_edits(self):
        from core.library.extraction_review import undo_extraction
        old = self.p.extracted_sources()
        text = 'Charlie always said no, and always ended up saying yes.'
        (self.a / 'story.rpy').write_text(f'label start:\n    "{text}"\n')
        result = self.review()['review']
        self.assertEqual(result['removed_sources'], 2)
        self.assertEqual(result['after']['positions'], 1)
        self.assertEqual(self.p.extracted_sources(), old)
        self.review(result['token'])
        self.p = Project('paper', projects_dir=self.root / 'projects')
        self.assertEqual(self.p.extracted_sources(), (text,))
        self.p.update_cache({text: '人工确认'}, source='manual', status='locked')
        undo_extraction(self.p, self.p.stats()['extraction_undo_token'])
        self.assertEqual(self.p.extracted_sources(), old)
        self.assertEqual(self.p.get_cached(text), '人工确认')
        token = self.review()['review']['token']
        self.review(token)
        saved = [{'name': 'Alpha', 'var': '', 'zh': '阿尔法'}]
        save_json(self.p.glossary_path, saved)
        with self.assertRaisesRegex(ValueError, '无法撤回'):
            undo_extraction(self.p, token)
        with self.assertRaisesRegex(ValueError, '预览已过期'):
            self.review(token)
        self.assertEqual(load_json(self.p.glossary_path), saved)

    def test_authorized_charlie_preview_replay_and_restore(self):
        from core.library.extraction_review import undo_extraction
        from scripts.audit_text import SAMPLES
        root = os.getenv('KOTODECK_REAL_SAMPLES')
        if not root or not (game := Path(root, SAMPLES['charlie'][1])).is_dir():
            self.skipTest('需 Charlie 授权隔离样本 KOTODECK_REAL_SAMPLES')
        p = Project('charlie', projects_dir=self.root / 'projects')
        p.add_or_update_installation(str(game), engine='renpy')
        self.adapter.extract(p, str(game))
        original = p.extracted_sources()
        self.assertGreater(len(original), 200)
        cards = load_json(p.glossary_path)
        preview = self.adapter.extract_with_progress(p, str(game), lambda _: None, None, review='preview')['review']
        self.assertEqual(preview['before'], preview['after'])
        self.assertEqual(preview['removed_sources'], 0)
        self.adapter.extract_with_progress(p, str(game), lambda _: None, None, review=preview['token'])
        undo_extraction(p, preview['token'])
        self.assertEqual(p.extracted_sources(), original)
        self.assertEqual(load_json(p.glossary_path), cards)

    def test_a_b_a_during_extraction_rejects_late_commit(self):
        original = self.adapter._extract

        def switch(*args):
            result = original(*args)
            self.p.add_or_update_installation(str(self.b), engine='renpy')
            self.p.activate_installation(self.key)
            return result

        before = Path(self.p.contexts_path).read_bytes()
        with patch.object(self.adapter, '_extract', side_effect=switch), self.assertRaisesRegex(ValueError, '改变'):
            self.adapter.extract(self.p, str(self.a))
        self.assertEqual(Path(self.p.contexts_path).read_bytes(), before)
