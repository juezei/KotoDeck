from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.runtime_sources import import_missed
from core.ocr.live_ocr_storage import append_ocr_history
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
        save_json(self.a / 'nexttrans_missed.json', {'A0': '', 'New': '', 'Known': ''})
        p.update_cache({'Known': '已知'}, source='manual', status='locked')
        self.assertEqual(import_missed(p, self.a), dict(imported=1, known_positions=1, translated=1, repeated=0))
        self.assertEqual(import_missed(p, self.a)['imported'], 0)
        self.adapter.extract(p, str(self.a))
        self.assertEqual(set(p.extracted_sources()), {'A0', 'A1', 'New', 'Known'})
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
        self.assertEqual(set(p.extracted_sources()), {'A0', 'A1', 'New', 'Known'})
        self.assertEqual(p.get_cached('Known'), '已知')
        self.assertEqual(p.stats()['coverage_summary']['narration'], 2)
        for region in ('A', 'B', 'A'):
            append_ocr_history(p, src='Reading', dst='', region_id=region, region_name=region, cache_hit=False, source='ocr')
        regions = load_json(p.runtime_path)['observations']['ocr']
        self.assertEqual([regions[k]['Reading']['count'] for k in ('A', 'B')], [2, 1])
        self.assertNotIn('Reading', p.extracted_sources())
        from core.library.runtime_sources import review_observations
        review = review_observations(p, {})
        self.assertEqual(sum(row['review'] for row in review['items']), 2)
        review_observations(p, dict(installation=review['installation'], region='A', confirm='Reading'))
        self.adapter.extract(p, str(self.a))
        self.assertEqual(p.extracted_sources().count('Reading'), 1)
        self.assertEqual(load_json(p.ui_path)['items'][-1]['origin'], 'ocr')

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
