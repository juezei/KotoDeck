"""Replay #171 and the 2026-12-31 purge/reimport findings using isolated projects."""
from pathlib import Path
import unittest
from unittest.mock import patch

from core import common
from core.library import project, project_purge, work_groups
from core.library.project_lifecycle import trash_revision
import test_work_groups


class GroupLifecycleTests(unittest.TestCase):
    request = test_work_groups.WorkGroupsTests.request
    reconcile = test_work_groups.WorkGroupsTests.reconcile
    legacy_card = test_work_groups.WorkGroupsTests.legacy_card
    scarlet_cards = test_work_groups.WorkGroupsTests.scarlet_cards
    renpy = test_work_groups.WorkGroupsTests.renpy

    def setUp(self):
        test_work_groups.WorkGroupsTests.setUp(self)
        self.enterContext(patch('server.project_helpers.ensure_auto_cover'))
        self.enterContext(patch('server.routes_trash._is_running', return_value=False))
        self.registry = self.projects / '_work_groups.json'

    def link(self, primary, *members):
        preview = self.reconcile(primary=primary, sources=members)
        self.assertFalse(preview['conflicts'])
        self.reconcile('apply', members, primary=primary, token=preview['token'])

    def cards(self):
        return {p['id']: p for p in self.request('projects')['projects']}

    def trash(self, pid):
        self.request(f'projects/{pid}/delete', confirm=True)
        return dict(project_id=pid, trash_revision=trash_revision(common.load_json(self.projects / pid / 'meta.json')))

    def purge(self, item):
        response = self.request('projects/trash/permanent-delete', items=[item], confirm_permanent_delete=True)
        return response['results'][0]

    def batch(self, *paths):
        result = self.request('library/batch-open', auto_group_versions=False,
                              items=[dict(game_dir=path, force_new=True) for path in paths])
        self.assertEqual((result['imported'], result['merged'], result['failed']), (len(paths), 0, 0), result)
        return result['touched_ids']

    def check_rebuild(self, index, *, unlink=False):
        paths = [self.renpy(folder, 'Moon', app_id='810001') for folder in ('Moon v1.0', 'Moon v2.0')]
        ids = self.batch(*paths)
        self.link(*ids)
        if unlink:
            self.reconcile('unlink', primary=ids[0])
        survivor = project.Project(ids[1 - index])
        survivor.update_cache({'Start Game': '手工译文'}, source='manual', status='locked')
        survivor.save_meta(title_zh='', title_zh_confirmed=True, confirmed_store_ids={'steam': '810001'})
        item = self.trash(ids[index])
        self.assertTrue(self.purge(item)['ok'])
        # Only the generated fixture changes, exactly as in the direction 1 report.
        Path(paths[index], 'steam_appid.txt').write_text('920002', encoding='ascii')
        self.assertEqual(self.batch(paths[index]), [ids[index]])
        for _ in range(2):
            rows = self.cards()
            self.assertEqual({pid: row['work_group_id'] for pid, row in rows.items()}, dict.fromkeys(ids, ''))
            self.assertEqual(rows[ids[index]]['steam_app_id'], '920002')
            self.assertEqual(rows[ids[index]]['game_dir'], paths[index])
            self.assertEqual(project.Project(survivor.id).get_cached('Start Game'), '手工译文')
            self.assertFalse(project.Project(ids[index]).get_cached('Start Game'))
            self.assertEqual(survivor.meta['title_zh'], '')
            self.assertEqual(survivor.meta['confirmed_store_ids'], {'steam': '810001'})
        self.assertEqual(work_groups.work_groups(self.projects), {})

    def test_rebuild_primary(self):
        self.check_rebuild(0)

    def test_rebuild_member(self):
        self.check_rebuild(1)

    def test_unlink_then_rebuild(self):
        self.check_rebuild(1, unlink=True)

    def scarlet_group(self):
        self.scarlet_cards()
        self.link('scarlet_en', 'scarlet_40', 'scarlet_41')

    def test_trash_and_restore_preserve_each_relationship(self):
        self.scarlet_group()
        before = self.registry.read_bytes()
        for pid in ('scarlet_en', 'scarlet_40'):
            item = self.trash(pid)
            remaining = self.cards()
            self.assertNotIn(pid, remaining)
            expected = '' if pid == 'scarlet_en' else 'scarlet_en'
            self.assertEqual({p['work_group_id'] for p in remaining.values()}, {expected})
            result = self.request('projects/trash/batch-restore', items=[dict(item, confirm_similar=True)])
            self.assertEqual(result['succeeded'], 1)
            self.assertEqual([row['work_group_id'] for row in self.cards().values()], ['scarlet_en'] * 3)
            self.assertEqual(before, self.registry.read_bytes())

    def test_purge_primary_dissolves_trio_without_promoting_a_member(self):
        self.scarlet_group()
        self.assertTrue(self.purge(self.trash('scarlet_en'))['ok'])
        self.assertEqual(work_groups.work_groups(self.projects), {})
        self.assertEqual([row['work_group_id'] for row in self.cards().values()], ['', ''])

    def test_purge_member_retry_before_and_after_registry_replace(self):
        self.scarlet_group()
        item = self.trash('scarlet_40')
        original = project_purge.write_checked_json
        before = self.registry.read_bytes()

        def fail_group_write(path, data, **kwargs):
            # Windows runners can expose TEMP via its 8.3 alias.
            if path.samefile(self.registry):
                raise PermissionError('busy')
            return original(path, data, **kwargs)

        with patch.object(project_purge, 'write_checked_json', fail_group_write):
            result = self.purge(item)
        self.assertFalse(result['ok'])
        self.assertTrue(result['retryable'])
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertTrue((self.projects / 'scarlet_40/meta.json').exists())
        with patch.object(project_purge, '_remove_project_files', side_effect=PermissionError('busy')):
            self.assertTrue(self.purge(item)['purge_started'])
        self.assertEqual(work_groups.work_groups(self.projects), {'scarlet_en': ['scarlet_en', 'scarlet_41']})
        with patch.object(project_purge, 'write_checked_json', side_effect=AssertionError('redundant write')):
            self.assertTrue(self.purge(item)['ok'])
        self.assertEqual(self.cards()['scarlet_41']['work_group_id'], 'scarlet_en')

    def test_corrupt_or_newer_registry_is_visible_and_blocks_purge_before_marking(self):
        self.scarlet_group()
        item = self.trash('scarlet_40')
        before = self.registry.read_bytes()
        for content in (b'{bad', b'{"schema_version":2,"groups":{}}', b'{"groups":{},"groups":{}}'):
            self.registry.write_bytes(content)
            with self.assertLogs('core.library.work_groups', 'WARNING'):
                cards = self.cards()
            for row in cards.values():
                self.assertFalse(row['work_group_id'])
                self.assertIn('归并记录', row['work_group_warning'])
            self.assertEqual(self.purge(item)['code'], 'work_group_unreadable')
            self.assertFalse(common.load_json(self.projects / 'scarlet_40/meta.json').get('purge_started'))
            self.assertEqual(self.registry.read_bytes(), content)
        self.registry.write_bytes(before)
        self.assertTrue(self.purge(item)['ok'])

    def test_legacy_group_rechecked_on_partial_and_full_reads_and_can_be_unlinked(self):
        self.scarlet_group()
        p = project.Project('scarlet_41')
        project.Project('scarlet_en').save_meta(confirmed_store_ids={'steam': '810001'})
        initial = p.meta
        prior = self.registry.read_bytes()
        for changes, reason in [
            ({'steam_app_id': '920002'}, '编号冲突'),
            ({'engine': 'unity'}, '引擎'),
            ({'game_dir': project.Project('scarlet_en').meta['game_dir']}, '路径'),
            ({'internal_title': 'Scarlet Law 2'}, '续作'),
            ({'name': 'Sun', 'original_title': 'Sun', 'internal_title': 'Sun', 'fingerprint': ''}, '证据'),
        ]:
            with self.subTest(reason=reason):
                common.save_json(p.meta_path, {**initial, **changes})
                before = Path(p.meta_path).read_bytes()
                for row in [*self.cards().values(), *project.list_projects(project_ids={'scarlet_40'})]:
                    self.assertEqual(row['work_group_id'], '')
                    self.assertIn(reason, row['work_group_warning'])
                    self.assertEqual(row['work_group_owner_id'], 'scarlet_en')
                self.assertIn(reason, '；'.join(self.reconcile()['conflicts']))
                self.assertEqual(self.registry.read_bytes(), prior)
                self.assertEqual(Path(p.meta_path).read_bytes(), before)
        self.reconcile('unlink')
        self.assertFalse(any(row.get('work_group_warning') for row in self.cards().values()))
