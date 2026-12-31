"""方向 1 的替换路径回归。直接调用路由，项目与安装均位于临时目录。"""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from adapters import get_adapter
from core import common
from core.library import project
from core.library.chinese_localization import review_installation
from core.library.installations import _make_install_id
from core.library.project_lifecycle import ProjectConflict
from core.library.runtime_sources import read_runtime, record
from core.runtime.launch_service import launch_game_project
from core.translation.pipeline import upgrade_project_version
from server import routes_library, routes_projects


FIXTURES = Path(__file__).parent / 'fixtures'


class ProjectRelocationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.projects = self.root / 'projects'
        self.projects.mkdir()
        for module in (common, project):
            self.enterContext(patch.object(module, 'PROJECTS_DIR', str(self.projects)))
        self.settings = Mock()
        self.handler = Mock()

    def game(self, folder, *, exe='Sun.exe', steam='', line='Good morning, Sun!'):
        directory = self.root / folder
        (directory / 'game').mkdir(parents=True)
        (directory / 'game/script.rpy').write_text(f'label start:\n    "{line}"\n', encoding='utf-8')
        (directory / exe).write_bytes(b'MZ stub')
        if steam:
            (directory / 'steam_appid.txt').write_text(steam, encoding='ascii')
        return directory

    def response(self):
        status, body = self.handler._send_json.call_args.args
        self.assertEqual(status, 200, body)
        self.handler.reset_mock()
        return body

    def open(self, path, **options):
        routes_projects.handle_projects_collection_post(
            self.handler, '/api/projects/open', dict(game_dir=str(path), **options), save_settings_fn=self.settings)
        return self.response()['project']

    def relocate(self, proj, path):
        routes_projects.handle_project_meta_post(
            self.handler, proj, get_adapter(proj.meta['engine']), proj.meta['game_dir'], 'relocate',
            {'path': str(path)}, load_settings_fn=dict, save_settings_fn=self.settings)
        return self.response()

    def batch(self, path, **options):
        routes_library.handle_library_post(
            self.handler, '/api/library/batch-open', {'items': [dict(game_dir=str(path), **options)]},
            save_settings_fn=self.settings)
        return self.response()

    def test_sun_reopen_launch_and_extract_use_only_f(self):
        old = self.game('E/Sun')
        new = self.game('F/Sun', exe='Dawn.exe', line='Welcome to the new day!')
        pid = self.open(old)['id']
        proj = project.Project(pid)
        adapter = get_adapter('renpy')
        adapter.extract(proj, str(old))
        record(proj, ['Old observation'], 'ocr', region='1,2,3,4')
        paths = [Path(p) for p in proj.extraction_paths(proj.meta)]
        before = [p.read_bytes() for p in paths]
        proj.save_meta(hook_installed=True, mounted_cache_digest='old')
        proj.update_cache({'Old': '手工'}, source='manual', status='locked')
        result = self.open(new, relocate_project_id=pid)
        fresh = project.Project(pid, must_exist=True)
        key = _make_install_id(str(new))
        for data in (result, fresh.meta, fresh.stats()):
            [active] = data['installations']
            self.assertEqual(data['active_installation_id'], key)
            self.assertEqual(active['id'], key)
            for row in (data, active):
                self.assertEqual(row['game_dir'], str(new))
                self.assertEqual(row['exe_path'], str(new / 'Dawn.exe'))
                self.assertEqual(row['engine'], 'renpy')
            self.assertEqual(data['last_extract_at'], 0)
        self.assertFalse(fresh.meta['hook_installed'])
        self.assertFalse(fresh.meta['mounted_cache_digest'])
        self.assertEqual(fresh.extracted_sources(), ())
        self.assertEqual(read_runtime(fresh)['observations'], {})
        self.assertIn('Old', fresh.get_locked_keys())
        manager = Mock()
        manager.launch.return_value = {'pid': 1}
        for install_id in ('', key):
            launch_game_project(fresh, settings={}, body={'install_id': install_id, 'auto_mount': False},
                                process_manager=manager)
            self.assertEqual(manager.launch.call_args.args[1], str(new / 'Dawn.exe'))
        adapter.extract(fresh, fresh.meta['game_dir'])
        self.assertEqual(fresh.extracted_sources(), ('Welcome to the new day!',))
        for path in (fresh.contexts_path, fresh.ui_path, fresh.audit_path):
            self.assertEqual(common.load_json(path)['installation_id'], key)
        self.assertEqual([p.read_bytes() for p in paths], before)

    def test_released_path_repeated_force_new_and_collision(self):
        old = self.game('E/Sun')
        pid = self.open(old)['id']
        self.open(self.game('F/Sun'), relocate_project_id=pid)
        with patch.object(project.time, 'time', return_value=1800000000):
            result = self.batch(old, force_new=True)
            self.assertEqual((result['imported'], result['skipped'], result['failed']), (1, 0, 0))
            [second] = result['touched_ids']
            self.open(self.game('G/Sun'), relocate_project_id=second)
            third = self.open(old, force_new=True)['id']
        self.assertEqual(len({pid, second, third}), 3)
        for game, expected in [('E/Sun', third), ('F/Sun', pid), ('G/Sun', second)]:
            self.assertEqual(project.find_project_by_dir(str(self.root / game)).id, expected)
        self.assertEqual(self.batch(old, force_new=True)['skipped'], 1)

    def test_replace_only_active_and_keep_manual_values(self):
        # #168 的真实入库目录、中文标题与 Steam 编号，取自仓库脱敏记录。
        samples = common.load_json(FIXTURES / 'metadata/cover_title_samples.json')
        sample = next(s for s in samples if s['id'] == 'dec23-15')
        folder = sample['observed']['folder']
        steam = sample['url'].split('/apps/')[1].split('/')[0]
        old = self.game('E/' + folder, exe='Preferred.exe', steam=steam)
        new = self.game('F/' + folder, exe='Preferred.exe', steam=steam)
        (new / 'Game.exe').write_bytes(b'MZ stub')
        proj = project.Project(self.open(old / 'Preferred.exe')['id'])
        other = proj.add_or_update_installation(str(self.game('G/' + sample['original'])), activate=False)
        key = proj.meta['active_installation_id']
        proj.rename_installation(key, '人工备注')
        review = review_installation(proj, key, manual_source='community', evidence='人工核对')
        manual = dict(name=sample['original'], name_confirmed=True, title_zh='', title_zh_source='manual',
                      title_zh_confirmed=True, cover_source='manual_cleared', steam_app_id='',
                      confirmed_store_ids={'steam': ''}, original_title=sample['observed']['title'],
                      original_title_confirmed=True, note='保留', launch_args='--windowed')
        proj.save_meta(**manual)
        result = self.relocate(proj, new)
        fresh = project.Project(proj.id)
        active, sibling = fresh.get_installations()
        self.assertEqual(sibling, other)
        self.assertEqual(active['id'], _make_install_id(str(new)))
        self.assertEqual(active['exe_path'], str(new / 'Preferred.exe'))
        self.assertEqual(active['custom_label'], '人工备注')
        self.assertEqual(active['chinese_localization'], review)
        self.assertEqual(result['project']['chinese_localization'], review)
        self.assertEqual({k: fresh.meta[k] for k in manual}, manual)
        self.assertEqual({h['installation_id'] for h in active['id_evidence']}, {active['id']})
        self.assertEqual(active['version'], '1.1.2')

    def test_conflict_or_occupied_directory_changes_nothing(self):
        old = self.game('E/Sun', steam='810001')
        proj = project.Project(self.open(old)['id'])
        sibling = self.game('F/Sun')
        proj.add_or_update_installation(str(sibling), activate=False)
        occupied = self.game('G/Sun')
        self.open(occupied, force_new=True)
        conflict = self.game('H/Sun', steam='920002')
        before = Path(proj.meta_path).read_bytes()
        self.settings.reset_mock()
        for target in (conflict, sibling, occupied):
            with self.subTest(target=target), self.assertRaises(ProjectConflict):
                self.open(target, relocate_project_id=proj.id)
            self.assertEqual(Path(proj.meta_path).read_bytes(), before)
        self.settings.assert_not_called()

    def test_legacy_scarlet_law_rebind_and_repeat_explicit_exe(self):
        directory = self.projects / 'legacy'
        shutil.copytree(FIXTURES / 'legacy/v095_project', directory)
        meta = common.load_json(directory / 'meta.json')
        meta.update(id='legacy', game_dir=str(self.root / 'missing/ScarletLaw-0.9.5-pc'))
        common.save_json(directory / 'meta.json', meta)
        proj = project.Project('legacy')
        self.assertIn('美咲が待ってるよ。', proj.extracted_sources())
        new = self.game('F/ScarletLaw-0.9.5-pc', exe='Game.exe')
        selected = new / 'ScarletLaw.exe'
        selected.write_bytes(b'MZ stub')
        for _ in range(2):
            self.relocate(proj, selected)
            proj = project.Project('legacy')
            [active] = proj.get_installations()
            self.assertEqual(active['exe_path'], str(selected))
            self.assertEqual(active['id'], proj.meta['active_installation_id'])
            self.assertEqual(proj.extracted_sources(), ())
            self.assertEqual(proj.get_cached('美咲が待ってるよ。'), '美崎在等你呢。')
            self.assertEqual(proj.meta['note'], meta['note'])
            self.assertEqual(proj.meta['installation_revision'], 1)

    def test_upgrade_keeps_old_installation(self):
        old, new = self.game('E/Sun'), self.game('F/Sun')
        proj = project.Project(self.open(old)['id'])
        upgrade_project_version(proj, str(new), {}, vault_dir=str(self.root / 'vault'), migrate_saves=False,
                                auto_extract=False, auto_translate=False, auto_mount=False)
        self.assertEqual({i['game_dir'] for i in proj.get_installations()}, {str(old), str(new)})
        self.assertEqual(proj.meta['active_installation_id'], _make_install_id(str(new)))

    def test_project_id_collision_does_not_reuse_an_unassigned_cache(self):
        old = self.game('E/Sun')
        reserved = self.projects / project.make_project_id(str(old))
        reserved.mkdir()
        common.save_json(reserved / 'translation_cache.json', {'Old': '原库'})
        row = self.open(old, force_new=True)
        self.assertNotEqual(row['id'], reserved.name)
        self.assertEqual(row['cache_size'], 0)
        self.assertFalse((reserved / 'meta.json').exists())

    def test_retry_repairs_pre_fix_split_and_preserves_f_snapshot(self):
        old = self.game('E/Sun')
        new = self.game('F/Sun', line='A different story.')
        proj = project.Project(self.open(old)['id'])
        old_id = proj.meta['active_installation_id']
        # v0.20.32 只改顶层路径后，用户已在 F 重新提取。
        proj.save_meta(game_dir=str(new), exe_path='', hook_installed=False)
        get_adapter('renpy').extract(proj, str(new))
        paths = proj.extraction_paths(proj.meta)
        before = Path(proj.meta_path).read_bytes()
        with patch.object(project, 'save_json', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.relocate(proj, new / 'game')
        self.assertEqual(Path(proj.meta_path).read_bytes(), before)
        result = self.relocate(proj, new / 'game')
        fresh = project.Project(proj.id)
        self.assertEqual(result['result']['relocated_to'], str(new))
        self.assertEqual(fresh.meta['active_installation_id'], _make_install_id(str(new)))
        self.assertEqual(fresh.meta['text_primary_installation'], old_id)
        self.assertEqual(fresh.extraction_paths(fresh.meta), paths)
        self.assertEqual(fresh.extracted_sources(), ('A different story.',))
        self.assertGreater(fresh.stats()['last_extract_at'], 0)
        self.assertIsNone(project.find_project_by_dir(str(old)))

    def test_reattach_released_path_rechecks_its_extraction(self):
        old = self.game('E/Sun')
        new = self.game('F/Sun')
        for directory in (old, new):
            (directory / 'game/options.rpy').write_text('define config.save_directory = "SunCampaign"')
        proj = project.Project(self.open(old)['id'])
        old_id = proj.meta['active_installation_id']
        get_adapter('renpy').extract(proj, str(old))
        reports = proj.meta['text_extractions']
        reports[old_id]['fingerprint'] = 'previous contents'
        proj.save_meta(text_extractions=reports)
        self.open(new, relocate_project_id=proj.id)
        result = self.batch(old)
        self.assertEqual((result['merged'], result['skipped']), (1, 0))
        fresh = project.Project(proj.id)
        self.assertEqual(fresh.meta['active_installation_id'], old_id)
        self.assertTrue(fresh.stats().get('snapshot_stale'))
        self.assertEqual(fresh.stats()['last_extract_at'], 0)

    def test_replace_second_installation_by_older_version(self):
        base = self.game('D/Sun v1.0')
        old = self.game('E/Sun v3.0')
        new = self.game('F/Sun v2.0')
        proj = project.Project(self.open(base)['id'])
        first, = proj.get_installations()
        proj.add_or_update_installation(str(old))
        self.open(new, relocate_project_id=proj.id)
        fresh = project.Project(proj.id)
        sibling, moved = fresh.get_installations()
        self.assertEqual(first, sibling)
        self.assertEqual(moved['version'], '2.0')
        self.assertEqual(moved['game_dir'], str(new))
        self.assertEqual(moved['id'], fresh.meta['active_installation_id'])
        self.assertIsNone(project.find_project_by_dir(str(old)))

    def test_retry_after_legacy_relocation_without_f_extraction(self):
        old = self.game('E/Sun')
        new = self.game('F/Sun')
        proj = project.Project(self.open(old)['id'])
        get_adapter('renpy').extract(proj, str(old))
        proj.save_meta(game_dir=str(new), exe_path='')
        self.open(new, relocate_project_id=proj.id)
        fresh = project.Project(proj.id)
        self.assertEqual(fresh.meta['last_extract_at'], fresh.stats()['last_extract_at'])
        self.assertEqual(fresh.meta['last_extract_at'], 0)
        self.assertEqual(fresh.extracted_sources(), ())
