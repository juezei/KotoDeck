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
from core.library.metadata_selection import verified_cover_rows
from core.library.title_translator import _download_best_cover
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.project import Project
from server import settings_store
from server.routes_project_media import handle_project_media_post
from test_cover_submission import _image
from test_scraper_title_provenance import _DLSITE_CODE, _DLSITE_COVER, _DLSITE_NAMES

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
            self.assertEqual(parsed['best']['cover_edition_title'], 'Summer Pockets')
            self.assertEqual(parsed['best']['cover_external_id'], 'v20424')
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

    def test_card_layout_drives_gallery_preview_and_automatic_download(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        for portrait, role in [(False, '商店大胶囊'), (True, '商店竖图')]:
            with self.subTest(portrait=portrait), patch.object(batch_scrape, 'get_default_catalog'):
                preview = batch_scrape.preview_batch_scrape(
                    [self.proj], cover_portrait=portrait, search_fn=lambda **kw: {'results': [row]},
                )
                selected = preview['items'][0]['selected']
                self.assertEqual(selected['cover_role'], role)
                self.assertEqual(selected['cover_external_id'], '897220')
                self.assertEqual(selected['cover_edition_title'], 'Summer Pockets')
                self.assertNotIn('商店小胶囊', [asset['cover_role'] for asset in selected['cover_assets']])
                layout = {**self.proj.meta, 'cover_portrait': portrait}
                manual, = batch_scrape.rank_metadata_results_for_project(layout, [row])
                self.assertEqual(manual['cover_url'], selected['cover_url'])
                self.assertEqual(manual['cover_assets'][0]['cover_role'], role)
                self.assertEqual(len(manual['cover_assets']), 4)
                ev = evaluate_scrape_candidates(layout, [row])
                with patch.object(metadata_scraper, 'download_cover_to_project') as download:
                    self.assertTrue(_download_best_cover(self.proj, selected['cover_url'], ev))
                    self.assertEqual(download.call_args.args[1], selected['cover_url'])
        self.assertEqual(row['cover_assets'][0]['cover_role'], '商店大胶囊')
        self.assertNotIn('cover_portrait', self.proj.meta)

    def test_title_visibility_and_bad_dimensions_cannot_bypass_identity_or_role(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        capsule, header, vertical, tiny = row['cover_assets']
        # Counterexamples use the recorded Steam header as the readable alternative.
        row['cover_assets'] = [dict(capsule, cover_title_visible=False), header,
                               dict(vertical, cover_width='600', cover_height=0), tiny,
                               dict(capsule, cover_external_id='3418570'), dict(capsule, cover_role='样品图'),
                               dict(capsule, cover_release_id='r102263')]
        images = verified_cover_rows(self.proj.meta, [row])
        self.assertEqual([image['cover_url'] for image in images],
                         [header['cover_url'], capsule['cover_url'], vertical['cover_url']])

    def test_release_image_persists_after_manual_choice_without_leaking_to_other_images(self):
        with patch.object(metadata_scraper, '_http_post_json', return_value=_RECORD['vndb']):
            assets, errors = cover_channels.lookup_cover_channels(self.proj.meta, {'vndb'}, 2)
        self.assertFalse(errors)
        handler = Mock()
        asset, = assets
        with patch.object(metadata_scraper, '_urlopen_read', return_value=(_image(), 'image/png', asset['cover_url'])):
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'cover', asset)
        evidence = Project(self.proj.id, projects_dir=self.root).stats()['cover_evidence']
        self.assertEqual((evidence['source'], evidence['external_id'], evidence['role'], evidence['method']),
                         ('vndb', 'v20424', '数字发行图', 'manual'))
        self.assertEqual((evidence['release_id'], evidence['edition']), ('r71942', 'Summer Pockets'))
        url = _RECORD['steam']['897220']['data']['header_image'].replace('897220', '3418570')
        with patch.object(metadata_scraper, '_urlopen_read', return_value=(_image(), 'image/png', url)):
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'cover', {'cover_url': url})
        info = self.proj.meta['cover_evidence']
        self.assertEqual((info['source'], info['external_id'], info['role']), ('steam', '3418570', '商店横幅'))
        self.assertEqual((info['release_id'], info['edition']), ('', ''))
        self.assertEqual(self.proj.meta['steam_app_id'], '897220')

    def test_failed_release_art_uses_fallback_evidence_and_undo_restores_previous_evidence(self):
        old = {'source': 'icon', 'role': '应用图标'}
        self.proj.save_meta(cover_evidence=old)
        with (patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']),
              patch.object(metadata_scraper, '_http_post_json', return_value=_RECORD['vndb']),
              patch.object(metadata_scraper, 'scrape_vndb', return_value=[])):
            data = metadata_scraper.search_metadata('Summer Pockets', sources=['vndb', 'steam'],
                                                     target_meta=self.proj.meta, include_cover_channels=True)
        header = _RECORD['steam']['897220']['data']['header_image']
        with (patch.object(batch_scrape, 'get_default_catalog'),
              patch.object(metadata_scraper, '_urlopen_read', side_effect=[OSError(), OSError(), (_image(), 'image/png', header)])):
            preview = batch_scrape.preview_batch_scrape([self.proj], search_fn=lambda **kw: data)
            selected = preview['items'][0]['selected']
            self.assertEqual(selected['cover_release_id'], 'r71942')
            result = batch_scrape.apply_batch_scrape_plan(
                {self.proj.id: self.proj}, [{'project_id': self.proj.id, 'candidate': selected}], projects_dir=str(self.root),
            )
            self.assertEqual(result['details'][0]['cover_status'], 'applied')
            evidence = self.proj.meta['cover_evidence']
            self.assertEqual((evidence['external_id'], evidence['edition'], evidence['role'], evidence['release_id']),
                             ('897220', 'Summer Pockets', '商店横幅', ''))
            self.assertEqual(batch_scrape.undo_batch_scrape(result['batch_id'], projects_dir=str(self.root))['restored'], 1)
            self.assertEqual(self.proj.meta['cover_evidence'], old)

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

    def test_dlsite_main_and_manual_sample_retain_store_entry_and_edition(self):
        product = {'workno': _DLSITE_CODE, 'work_name': _DLSITE_NAMES[''], 'image_main': {'url': _DLSITE_COVER}}
        with patch.object(metadata_scraper, '_http_get_json', return_value=[product]):
            row, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
        candidate = evaluate_scrape_candidates({'rj_code': _DLSITE_CODE}, [row])['best']
        self.assertEqual((candidate['cover_role'], candidate['cover_external_id'], candidate['cover_edition_title']),
                         ('主图', _DLSITE_CODE, _DLSITE_NAMES['']))
        sample = candidate['cover_url'].replace('img_main', 'img_smp1')
        manual = dict(source='dlsite', external_id=_DLSITE_CODE, cover_role='样品图', cover_url=sample,
                      cover_edition_title=candidate['cover_edition_title'])
        self.assertFalse(verified_cover_rows({}, [manual]))
        with patch.object(metadata_scraper, '_urlopen_read', return_value=(_image(), 'image/png', sample)):
            handle_project_media_post(Mock(), self.proj, str(self.game_dir), 'cover', manual)
        info = self.proj.meta['cover_evidence']
        self.assertEqual((info['role'], info['external_id'], info['edition'], info['release_id']),
                         ('样品图', _DLSITE_CODE, _DLSITE_NAMES[''], ''))

    def test_metadata_search_uses_requested_card_layout_without_modifying_project(self):
        with patch.object(metadata_scraper, '_http_get_json', return_value=_RECORD['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        handler = Mock()
        with (patch('server.routes_project_media.get_default_catalog'),
              patch('server.routes_project_media.search_metadata', return_value={'results': [row]})):
            handle_project_media_post(handler, self.proj, str(self.game_dir), 'metadata-search',
                                      {'cover_portrait': True, 'include_cover_channels': True})
        response = handler._send_json.call_args.args[1]
        self.assertEqual(response['results'][0]['cover_role'], '商店竖图')
        self.assertEqual(response['cover_lookup_token'], cover_storage.cover_lookup_token(self.proj.meta))
        self.assertNotIn('cover_portrait', self.proj.meta)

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
            with patch.object(metadata_scraper, '_urlopen_read', return_value=(b'broken', 'image/jpeg', url)):
                result = batch_scrape.apply_batch_scrape_plan(
                    {self.proj.id: self.proj}, [{'project_id': self.proj.id, 'candidate': {'cover_url': url}}],
                    projects_dir=str(self.root))
                self.assertEqual(result['details'][0]['cover_status'], 'invalid_image')
            for error, status in [(ValueError('bad image'), 'download_failed'),
                                  (HTTPError(url, 429, 'Rate limited', {}, None), 'channel_unavailable')]:
                with patch.object(batch_scrape, 'download_cover_to_project', side_effect=error):
                    result = batch_scrape.apply_batch_scrape_plan(
                        {self.proj.id: self.proj}, [{'project_id': self.proj.id, 'candidate': {'cover_url': url}}],
                        projects_dir=str(self.root))
                self.assertEqual(result['details'][0]['cover_status'], status)
        cover_storage.delete_project_cover(self.proj)
        self.assertEqual(cover_lookup_outcome(self.proj, {}, {}, True)['cover_status'], 'manual_protected')
