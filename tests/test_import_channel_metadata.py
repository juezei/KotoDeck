"""Telegram Desktop 批次的原始名称、旧封面证据与重复图标回放。"""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from core.library import cover_extractor, project
from core.library.batch_scrape_helpers import compute_safe_meta_patch, has_display_title, query_variants
from core.library.chinese_detector import extract_local_chinese_title
from core.library.name_parser import parse_release_name
from core.library.title_candidates import project_title_summary


class ChannelMetadataTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(project, 'PROJECTS_DIR', str(self.root / 'projects')))

    def test_black_souls_advert_does_not_create_a_chinese_title_or_id(self):
        original = 'BLACK SOULS II 简体中文版--更多游戏，欢…'
        parsed = parse_release_name(original + ' RJ123456')
        self.assertEqual((parsed['canonical_name'], parsed['rj_code']), ('BLACK SOULS II', ''))
        data = self.root / original / 'www' / 'data'
        data.mkdir(parents=True)
        (data / 'System.json').write_text(json.dumps(dict(gameTitle=original, locale='zh_CN')))
        item = project.open_or_create_project(str(data.parents[1]), 'rpgmaker')
        self.assertEqual((item.meta['name'], item.meta['title_zh']), ('BLACK SOULS II', ''))
        self.assertEqual(query_variants(item.meta), ['BLACK SOULS II'])
        legacy = dict(title_zh='简体中文版 更多游戏，欢…', title_zh_kind='local')
        self.assertEqual(project_title_summary(legacy)['title_zh'], '')
        self.assertFalse(has_display_title(legacy))
        item.save_meta(**legacy, name=original, original_title=original.replace('--', ' '))
        summary = item.stats()
        self.assertEqual((summary['title_zh'], summary['original_title'], summary['name']), ('', 'BLACK SOULS II', 'BLACK SOULS II'))
        self.assertEqual(item.meta['name'], original)
        item.save_meta(name_confirmed=True, original_title_confirmed=True)
        self.assertEqual(item.stats()['original_title'], original.replace('--', ' '))
        self.assertEqual(item.stats()['name'], original)
        legacy['title_zh_confirmed'] = True
        self.assertEqual(project_title_summary(legacy)['title_zh'], legacy['title_zh'])

    def test_removes_promo_only_and_retains_evidence(self):
        title = '黑暗之魂 II 简体中文版--更多游戏，欢迎关注'
        game = self.root / title
        game.mkdir()
        self.assertEqual(extract_local_chinese_title(str(game), 'generic'), '黑暗之魂 II')
        candidate = dict(title_zh=title, title_zh_kind='official', source='steam')
        patch_data = compute_safe_meta_patch(project.Project('souls'), candidate)['meta_updates']
        self.assertEqual(patch_data['title_zh'], '黑暗之魂 II')
        self.assertEqual(patch_data['title_candidates'][0]['original_text'], title)
        for name in ['想玩更多游戏', '故事--更多游戏的秘密', '夏日狂想曲--欢迎回家']:
            self.assertEqual(project_title_summary(dict(title_zh=name, title_zh_kind='local'))['title_zh'], name)

    def test_known_mv_and_mz_digests_do_not_surface_as_cached_art(self):
        for key, prefix in [('gal', 'e1875cdc887d'), ('cube', 'ac4d25acfcba')]:
            item = project.Project(key)
            (Path(item.dir) / 'cover.png').write_bytes(b'cached')
            item.save_meta(engine='rpgmaker', cover='cover.png', cover_source='icon', cover_is_icon=True,
                           cover_evidence={'sha256': prefix + '0' * 52})
            self.assertFalse(item.stats()['has_cover'])
            item.save_meta(cover_source='manual')
            self.assertTrue(item.stats()['has_cover'])

    def test_shared_gal_and_cube_icons_yield_placeholders_and_manual_art_wins(self):
        from core.library.cover_storage import publish_project_cover
        raw = self.root / 'original.png'
        Image.effect_noise((192, 192), 60).save(raw)
        items = []
        for name in ['ギャルベヤ', '3D魔方rmmv']:
            game = self.root / name
            icon = game / 'www/icon/icon.png'
            icon.parent.mkdir(parents=True)
            icon.write_bytes(raw.read_bytes())
            item = project.open_or_create_project(str(game), 'rpgmaker')
            self.assertTrue(cover_extractor.extract_and_save_auto_cover(item, str(game)))
            items.append(item)
        gal, cube = items
        self.assertEqual(project.list_projects(project_ids={gal.id})[0]['cover_url'], '')
        self.assertFalse(cube.cover_path())
        publish_project_cover(cube, raw.read_bytes(), '.png', source='manual')
        self.assertEqual({r['id']: r['has_cover'] for r in project.list_projects()}, {gal.id: False, cube.id: True})
        reopened = project.Project(gal.id)
        self.assertFalse(reopened.stats()['has_cover'])
        self.assertFalse(cover_extractor.extract_and_save_auto_cover(reopened, gal.meta['game_dir']))
        self.assertEqual(reopened.meta['placeholder_icon_sha256'], sha256(raw.read_bytes()).hexdigest())
        publish_project_cover(reopened, raw.read_bytes(), '.png', source='steam')
        self.assertTrue(reopened.stats()['has_cover'])

    def test_shared_legacy_icons_without_digest_survive_peer_replacement(self):
        for key, name in [('gal', 'ギャルベヤ'), ('cube', '3D魔方rmmv')]:
            item = project.Project(key)
            (Path(item.dir) / 'cover.png').write_bytes(b'legacy shared image')
            item.save_meta(name=name, engine='rpgmaker', cover='cover.png', cover_is_icon=True)
        self.assertFalse(any(row['has_cover'] for row in project.list_projects()))
        item.save_meta(cover_source='manual')
        self.assertFalse(project.Project('gal').cover_path())

    def test_template_file_does_not_fall_through_to_an_exe_icon(self):
        game = self.root / '3D魔方rmmv'
        icon = game / 'www/icon/icon.png'
        icon.parent.mkdir(parents=True)
        Image.effect_noise((192, 192), 60).save(icon)
        item = project.open_or_create_project(str(game), 'rpgmaker')
        digest = sha256(icon.read_bytes()).hexdigest()
        with patch.object(cover_extractor, 'RPGM_DEFAULT_ICON_SHA256_PREFIXES', (digest[:12],)), \
                patch('core.library.pe_icon_extractor.extract_exe_icon_png') as exe:
            self.assertFalse(cover_extractor.extract_and_save_auto_cover(item, str(game)))
            exe.assert_not_called()
            Image.effect_noise((640, 360), 60).save(game / 'cover.jpg')
            self.assertTrue(cover_extractor.extract_and_save_auto_cover(item, str(game)))
        self.assertFalse(item.meta['cover_is_icon'])
        self.assertEqual(sha256(icon.read_bytes()).hexdigest(), digest)
