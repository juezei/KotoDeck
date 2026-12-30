"""Cover discovery and publication using recorded Summer Pockets store fields."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from unittest import TestCase
from unittest.mock import Mock, patch

from core.library import batch_scrape, cover_channels, cover_storage, metadata_scraper
from core.library.cover_extractor import extract_and_save_auto_cover, trusted_local_art
from core.library.cover_report import cover_lookup_outcome
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.project import Project
from server import settings_store
from server.routes_project_media import handle_project_media_post
from test_cover_submission import _image

_RECORD = json.loads(Path(__file__).with_name('fixtures').joinpath('metadata/summer_pockets_cover.json').read_text())


class CoverChannelsTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.game_dir = self.root / 'game'
        self.game_dir.mkdir()
        self.proj = Project('summer_pockets', projects_dir=self.root)
        cover = Path(self.proj.dir) / 'cover.png'
        cover.write_bytes(_image())
        self.proj.save_meta(internal_title='Summer Pockets', steam_app_id='897220',
                            external_ids={'steam': '897220', 'vndb': 'v20424'},
                            confirmed_store_ids={'steam': '897220'}, release_id='r71942',
                            game_dir=str(self.game_dir), engine='generic', cover=cover.name, cover_is_icon=True)

    def test_recorded_steam_has_same_appid_formats(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        art = row['cover_assets']
        self.assertEqual([(a['cover_width'], a['cover_height']) for a in art], [(616, 353), (460, 215), (600, 900), (231, 87)])
        self.assertTrue(all('/apps/897220/' in a['cover_url'] for a in art))
        self.assertEqual(art[1]['cover_url'], _RECORD['steam']['897220']['data']['header_image'])
        mismatch = evaluate_scrape_candidates({**self.proj.meta, 'steam_app_id': '3418570'}, [row])
        self.assertIsNone(mismatch['best'])
        self.assertEqual(mismatch['candidates'][0]['cover_assets'], art)

    def test_vndb_release_precedes_steam_and_rejects_other_edition(self):
        with (patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']),
              patch.object(metadata_scraper, '_http_post_json', return_value=_RECORD['vndb']) as request,
              patch.object(metadata_scraper, 'scrape_vndb', return_value=[])):
            data = metadata_scraper.search_metadata('Summer Pockets', sources=['vndb', 'steam'],
                                                     target_meta=self.proj.meta, include_cover_channels=True)
            parsed = evaluate_scrape_candidates(self.proj.meta, data['results'])
            self.assertEqual(parsed['best']['cover_release_id'], 'r71942')
            self.assertEqual(parsed['best']['cover_url'], _RECORD['vndb']['results'][0]['images'][0]['url'])
            self.assertEqual(request.call_args.args[1]['filters'][1], ['id', '=', 'r71942'])
            stale = {**self.proj.meta, 'release_id': 'r102263'}
            assets, errors = cover_channels.lookup_cover_channels(stale, {'vndb'}, 2)
            self.assertEqual(assets, [])
            self.assertIn('编号不一致', errors['vndb_release'])
            matched_meta = {**stale, 'internal_title': 'Summer Pockets REFLECTION BLUE', 'steam_app_id': '3418570',
                            'external_ids': {'steam': '3418570', 'vndb': 'v20424'}, 'confirmed_store_ids': {'steam': '3418570'}}
            assets, errors = cover_channels.lookup_cover_channels(matched_meta, {'vndb'}, 2)
            self.assertEqual(errors, {})
            self.assertEqual(assets[0]['cover_url'], _RECORD['vndb']['results'][1]['images'][0]['url'])

    def test_recorded_steam_candidate_cannot_publish_redirect_for_other_appid(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        selected = row['cover_assets'][0]
        url = selected['cover_url']
        other_app = url.replace('/897220/', '/3418570/')
        with patch.object(metadata_scraper, '_urlopen_read', return_value=(_image(), 'image/png', other_app)):
            with self.assertRaisesRegex(ValueError, 'Steam AppID 不一致'):
                metadata_scraper.download_cover_to_project(self.proj, url, cover_source='steam', candidate=selected)
        self.assertTrue(self.proj.meta['cover_is_icon'])

    def test_saved_batch_preview_cannot_apply_after_installation_switch(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        with patch.object(batch_scrape, 'get_default_catalog'):
            preview = batch_scrape.preview_batch_scrape([self.proj], search_fn=lambda **kw: {'results': [row]})
            candidate = preview['items'][0]['selected']
            self.proj.save_meta(active_installation_id='inst_other')
            with patch.object(batch_scrape, 'download_cover_to_project') as download:
                result = batch_scrape.apply_batch_scrape_plan(
                    {self.proj.id: self.proj}, [{'project_id': self.proj.id, 'candidate': candidate}],
                    projects_dir=str(self.root),
                )
            download.assert_not_called()
        self.assertEqual(result['details'][0]['cover_status'], 'needs_review')

    def test_grid_key_and_identity_gates_and_masked_settings(self):
        data = {'success': True, 'data': [{'url': 'https://cdn.steamgriddb.com/grid/sample.png', 'width': 600, 'height': 900}]}
        with patch.object(cover_channels, '_grid_json', return_value=data) as call:
            with patch.object(cover_channels, 'load_json', return_value={}):
                self.assertEqual(cover_channels.lookup_cover_channels(self.proj.meta, {'steamgriddb'}, 2), ([], {'steamgriddb': '未配置'}))
            call.assert_not_called()
            with patch.object(cover_channels, 'load_json', return_value={'steamgriddb_api_key': 'test-key'}):
                assets, errors = cover_channels.lookup_cover_channels({'steam_app_id': '897220'}, {'steamgriddb'}, 2)
                self.assertFalse(assets)
                self.assertIn('待核验', errors['steamgriddb'])
                call.assert_not_called()
                for meta, path in [(self.proj.meta, 'grids/steam/897220'), ({'steamgriddb_game_id': '42'}, 'grids/game/42')]:
                    assets, errors = cover_channels.lookup_cover_channels(meta, {'steamgriddb'}, 2)
                    call.assert_called_with(path, 'test-key', 2)
                    self.assertEqual(errors, {})
                    self.assertEqual(assets[0]['cover_role'], '社区封面')
        path = str(self.root / 'settings.json')
        cfg = settings_store.save_settings({'steamgriddb_api_key': 'key-to-hide'}, path)
        self.assertEqual(settings_store.public_settings(cfg)['steamgriddb_api_key'], '****')
        self.assertEqual(settings_store.save_settings({'steamgriddb_api_key': '****'}, path)['steamgriddb_api_key'], 'key-to-hide')
        self.assertEqual(settings_store.save_settings({'steamgriddb_api_key': ''}, path)['steamgriddb_api_key'], '')

    def test_manual_clear_persists_and_old_download_cannot_publish_after_resume(self):
        handler = Mock()
        url = _RECORD['steam']['897220']['data']['header_image']
        def delayed_download(*args, **kwargs):
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'cover', {'action': 'delete'})
            self.assertTrue(Project(self.proj.id, projects_dir=self.root).stats()['cover_manually_cleared'])
            self.assertFalse(extract_and_save_auto_cover(self.proj, str(self.game_dir)))
            self.assertTrue(cover_storage.restore_automatic_cover(self.proj))
            return _image(), 'image/png', url
        with patch.object(metadata_scraper, '_urlopen_read', side_effect=delayed_download):
            with self.assertRaisesRegex(ValueError, '封面已更改'):
                metadata_scraper.download_cover_to_project(self.proj, url, cover_source='steam')
        self.assertFalse(self.proj.cover_path())

    def test_automatic_publishes_invalidate_revision_and_old_cover_submission(self):
        old = self.proj.meta
        raw = _image()
        for _ in range(2):
            before = self.proj.meta
            before_url = self.proj.stats()['cover_url']
            cover_storage.publish_project_cover(self.proj, raw, '.png', source='local',
                                                expected_cover_revision=before.get('cover_revision') or '')
            self.assertNotEqual(self.proj.meta['cover_revision'], before.get('cover_revision'))
            self.assertNotEqual(self.proj.stats()['cover_url'], before_url)
            with self.assertRaisesRegex(ValueError, '封面已更改'):
                cover_storage.publish_project_cover(self.proj, raw, '.png', source='local',
                                                    expected_cover_revision=before.get('cover_revision') or '')

        handler = Mock()
        url = _RECORD['steam']['897220']['data']['header_image']
        body = {'cover_url': url, 'cover_lookup_token': cover_storage.cover_lookup_token(self.proj.meta)}
        with patch.object(metadata_scraper, '_urlopen_read', return_value=(raw, 'image/png', url)) as read:
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'cover', body)
            self.assertEqual(handler._send_json.call_args.args[0], 200)
            published = self.proj.meta
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'cover', body)
            self.assertEqual(handler._send_json.call_args.args[0], 409)
            self.assertEqual(self.proj.meta, published)
            self.assertNotEqual(published['cover_revision'], old.get('cover_revision'))
            read.assert_called_once()

    def test_trusted_local_art_and_batch_categories(self):
        local = self.game_dir / 'folder.jpg'
        local.write_bytes(_image('JPEG'))
        raw = local.read_bytes()
        asset, = trusted_local_art(self.game_dir, 'generic')
        self.assertEqual(asset['cover_reason'], '安装根目录封面')
        self.assertTrue(extract_and_save_auto_cover(self.proj, str(self.game_dir), replace_existing=True))
        self.assertEqual(self.proj.meta['cover_evidence']['external_id'], 'folder.jpg')
        self.assertEqual(local.read_bytes(), raw)
        cover_storage.delete_project_cover(self.proj, manual=False)
        choices = [(dict(), 'no_result'), ({'errors': {'steam': '429'}}, 'channel_unavailable'),
                   ({'cover_assets': [{'cover_url': 'sample'}]}, 'needs_review')]
        for aggregate, status in choices:
            self.assertEqual(cover_lookup_outcome(self.proj, aggregate, {}, True)['cover_status'], status)
        url = _RECORD['steam']['897220']['data']['header_image']
        with patch.object(batch_scrape, 'get_default_catalog'):
            for error, status in [(ValueError('bad image'), 'download_failed'),
                                  (HTTPError(url, 429, 'Rate limited', {}, None), 'channel_unavailable')]:
                with patch.object(batch_scrape, 'download_cover_to_project', side_effect=error):
                    result = batch_scrape.apply_batch_scrape_plan(
                        {self.proj.id: self.proj}, [{'project_id': self.proj.id, 'candidate': {'cover_url': url}}],
                        projects_dir=str(self.root))
                self.assertEqual(result['details'][0]['cover_status'], status)
        cover_storage.delete_project_cover(self.proj)
        self.assertEqual(cover_lookup_outcome(self.proj, {}, {}, True)['cover_status'], 'manual_protected')
