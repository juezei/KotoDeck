"""Offline regression for reports using the Dec 23 holdout and archived Steam names."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from core.library import analytics, batch_scrape, cover_storage, http_client, metadata_scraper, title_translator
from core.library.cover_report import cover_lookup_outcome
from core.library.project import Project
from tests.test_scraper_title_provenance import _STEAM_NAMES


class BatchReportTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.proj = Project('sample', projects_dir=self.root)
        for module in (analytics, batch_scrape, title_translator):
            self.enterContext(patch.object(module, 'get_default_catalog'))
        self.enterContext(patch.object(analytics, '_save_batch_history', return_value=''))
        self.enterContext(patch.object(http_client, 'source_circuit')).is_open.return_value = False
        self.enterContext(patch.object(http_client, 'pooled_direct_request', side_effect=AssertionError('offline')))
        path = Path(__file__).parent / 'fixtures/metadata/cover_title_samples.json'
        self.case = next(row for row in json.loads(path.read_text(encoding='utf-8')) if row['original'] == '時姦勇者')
        self.proj.save_meta(name=self.case['original'], rj_code=self.case['anchor'])

    def test_legacy_community_outage_is_not_an_image_error(self):
        for channel in ('bangumi_reviews', 'bangumi_board', 'steam_reviews_tchinese'):
            with self.subTest(channel=channel):
                result = cover_lookup_outcome(self.proj, {'errors': {channel: 'timeout'}}, {}, True)
                self.assertEqual(result['cover_status'], 'no_result')
                self.assertFalse(result.get('cover_source_errors'))

    def test_actual_and_preview_separate_usage_from_shared_search(self):
        self.proj.save_meta(name='Butterfly Soup', original_title='Butterfly Soup', rj_code='', developer='Brianna Lei')
        row = dict(source='bangumi', external_id='242738', original_title='Butterfly Soup', developer='Brianna Lei',
                   title_zh='蝴蝶汤', title_zh_kind='community')
        with (patch.object(metadata_scraper, 'scrape_bangumi', return_value=[row]),
              patch('core.library.community_usage._read', side_effect=TimeoutError('offline replay'))):
            for run, key in ((batch_scrape.preview_batch_scrape, 'items'), (analytics.batch_scrape_projects, 'details')):
                report = run([self.proj], sources=['bangumi'])
                item, = report[key]
                self.assertEqual(item['cover_status'], 'no_result')
                self.assertEqual(set(item['community_source_errors']), {'bangumi_reviews', 'bangumi_board'})
                self.assertEqual(report['community_source_errors'], item['community_source_errors'])
                self.assertFalse(item.get('title_source_errors'))
                self.assertFalse(item.get('cover_source_errors'))
                self.assertEqual(item['title_top3'][0]['text'], '蝴蝶汤')
                self.assertEqual(report['title_report']['needs_confirm'], 1)
                self.assertFalse(self.proj.meta.get('title_zh'))

    def test_holdout_locale_outage_and_no_image(self):
        def product(url, **kwargs):
            if 'locale=zh_TW' in url:
                raise TimeoutError('timeout')
            return [dict(workno=self.case['anchor'], work_name=self.case['observed']['title'])]

        with patch.object(metadata_scraper, '_http_get_json', side_effect=product):
            for run, key in ((batch_scrape.preview_batch_scrape, 'items'), (analytics.batch_scrape_projects, 'details')):
                result = run([self.proj], sources=['dlsite'])
                item, = result[key]
                self.assertEqual(item['cover_status'], 'no_result')
                self.assertEqual(item['title_top3'], self.case['title_answers'])
                self.assertIn('timeout', item['title_source_errors'].values())
                self.assertIn('timeout', result['title_report']['items'][0]['reason'])
                self.assertFalse(item.get('adopted_title'))
                self.assertFalse(self.proj.meta.get('title_zh'))

    def test_failed_cover_lookup_survives_metadata_write(self):
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'])
        response = dict(results=[row], cover_source_errors={'vndb_release': '429'})
        with patch.object(analytics, 'search_metadata', return_value=response):
            report = analytics.batch_scrape_projects([self.proj])
        item, = report['details']
        self.assertEqual(item['cover_status'], 'channel_unavailable')
        self.assertNotIn('429', report['title_report']['items'][0]['reason'])

    def test_preview_apply_and_direct_timings_and_real_store_title(self):
        names = _STEAM_NAMES[2358720]
        self.proj.save_meta(name=names['english'], rj_code='', steam_app_id='2358720')

        def response(req, **kwargs):
            lang = parse_qs(urlsplit(req.full_url).query)['l'][0]
            data = dict(name=names[lang], steam_appid=2358720, type='game')
            return json.dumps({'2358720': dict(success=True, data=data)}).encode(), 'application/json', req.full_url

        with patch.object(http_client, 'pooled_direct_request', side_effect=response):
            preview = batch_scrape.preview_batch_scrape([self.proj], sources=['steam'], apply_cover=False)
            item, = preview['items']
            self.assertFalse(item.get('adopted_title'))
            self.assertEqual(item['title_top3'][0]['text'], names['schinese'])
            applied = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj}, [item], apply_cover=False,
                                                           projects_dir=self.root)
            direct = analytics.batch_scrape_projects([self.proj], sources=['steam'], apply_cover=False, only_missing=False)
        self.assertEqual(applied['details'][0]['adopted_title']['text'], names['schinese'])
        self.assertFalse(direct['details'][0].get('adopted_title'))
        for report in (preview, applied, direct):
            timing = report['timing']
            self.assertEqual(timing['count'], 1)
            self.assertEqual(timing['p50_ms'], timing['p95_ms'])
            self.assertEqual(timing['requests']['count'], 0 if report is applied else 4)
            if report is not applied:
                self.assertGreaterEqual(timing['requests']['p95_ms'], timing['requests']['p50_ms'])

    def test_only_community_timeout_neither_retries_nor_taints_one_click(self):
        response = dict(results=[], errors={'bangumi_reviews': 'timeout'})
        with (patch.object(title_translator, 'search_metadata', return_value=response),
              patch.object(title_translator, 'extract_local_chinese_title', return_value='')):
            report = title_translator.resolve_chinese_titles([self.proj])
        self.assertFalse(report['retryable_ids'])
        self.assertEqual(report['details'][0]['cover_status'], 'no_result')
        self.assertEqual(report['details'][0]['community_source_errors'], response['errors'])
        self.assertNotIn('timeout', report['title_report']['items'][0]['reason'])

    def test_holdout_original_fallback_and_conflicting_release_are_never_auto_applied(self):
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   title_zh=self.case['observed']['title'], title_zh_kind='official')
        with patch.object(analytics, 'search_metadata', return_value=dict(results=[row])):
            result = analytics.batch_scrape_projects([self.proj], apply_cover=False)
        self.assertFalse(self.proj.meta.get('title_zh'))
        self.assertFalse(result['details'][0].get('adopted_title'))
        self.proj.save_meta(release_id='r123')
        other = dict(row, release_id='r456', title_zh='其他版本', cover_url=self.case['url'])
        with patch.object(analytics, 'search_metadata', return_value=dict(results=[other])):
            report = analytics.batch_scrape_projects([self.proj], only_missing=False)
        self.assertEqual(report['needs_confirm'], 1)
        self.assertFalse(self.proj.meta.get('title_zh'))
        self.assertFalse(self.proj.meta.get('cover'))
        self.assertEqual(report['details'][0]['cover_status'], 'needs_review')

    def test_manual_clear_and_id_conflicts_win_after_title_only_preview(self):
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   title_zh='候选中文名', title_zh_kind='official')
        plan = batch_scrape.preview_batch_scrape([self.proj], apply_cover=False, search_fn=lambda **kw: dict(results=[row]))
        for manual in ('', '手工译名'):
            self.proj.save_meta(title_zh=manual, title_zh_kind='manual', title_zh_confirmed=True)
            result = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj}, plan['items'], apply_cover=False,
                                                          projects_dir=self.root)
            self.assertEqual(self.proj.meta['title_zh'], manual)
            self.assertFalse(result['details'][0].get('adopted_title'))
        self.proj.save_meta(rj_code='RJ01055128')
        result = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj}, plan['items'], apply_cover=False,
                                                      projects_dir=self.root)
        self.assertFalse(result['updated'])
        self.assertEqual(self.proj.meta['rj_code'], 'RJ01055128')

    def test_actual_cover_is_published_fallback_even_on_catalog_failure(self):
        urls = [self.case['url'] + '?asset=' + str(i) for i in range(4)]
        assets = [dict(cover_url=url, cover_source='dlsite', cover_external_id=self.case['anchor']) for url in urls]
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   cover_assets=assets, cover_url=urls[0])

        def download(project, url, **options):
            if url == urls[0]:
                raise TimeoutError('timeout')
            project.save_meta(cover='test.jpg', cover_url_remote=url, cover_source='dlsite')
            return 'test.jpg'

        analytics.get_default_catalog.return_value.record_from_project.side_effect = OSError('catalog offline')
        with (patch.object(analytics, 'search_metadata', return_value=dict(results=[row])),
              patch.object(batch_scrape, 'download_cover_to_project', side_effect=download)):
            result = analytics.batch_scrape_projects([self.proj])
        item, = result['details']
        self.assertEqual(item['status'], 'failed')
        self.assertEqual([asset['cover_url'] for asset in item['cover_top3']], urls[:3])
        self.assertEqual(item['adopted_cover']['cover_url'], urls[1])
        self.assertEqual(item['cover_status'], 'applied')
        self.assertIn('timeout', item['cover_source_errors'].values())

    def test_cover_service_failure_does_not_drop_verified_steam_result(self):
        names = _STEAM_NAMES[2358720]
        self.proj.save_meta(name=names['english'], rj_code='', steam_app_id='2358720')

        def response(url, **kwargs):
            lang = parse_qs(urlsplit(url).query)['l'][0]
            if lang == 'tchinese':
                raise TimeoutError('locale timeout')
            return {'2358720': dict(success=True, data=dict(name=names[lang], steam_appid=2358720, type='game'))}

        with (patch.object(metadata_scraper, '_http_get_json', side_effect=response),
              patch('core.library.cover_channels.lookup_cover_channels', side_effect=TimeoutError('art timeout'))):
            result = batch_scrape.preview_batch_scrape([self.proj], sources=['steam'])
        item, = result['items']
        self.assertEqual(item['proposed']['title_zh'], names['schinese'])
        self.assertEqual(item['title_source_errors'], {'steam:2358720:tchinese': 'locale timeout'})
        self.assertEqual(item['cover_source_errors'], {'cover': 'art timeout'})
        self.assertEqual(item['cover_status'], 'ready')
        self.assertFalse(self.proj.meta.get('title_zh'))

    def test_one_click_download_failure_is_not_a_title_failure(self):
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   cover_url=self.case['url'])
        with (patch.object(title_translator, 'search_metadata', return_value=dict(results=[row])),
              patch.object(title_translator, 'extract_local_chinese_title', return_value=''),
              patch.object(metadata_scraper, 'download_cover_to_project', side_effect=TimeoutError('art timeout'))):
            result = title_translator.resolve_chinese_titles([self.proj])
        item, = result['details']
        self.assertEqual(item['cover_status'], 'download_failed')
        self.assertIn('art timeout', item['cover_source_errors'].values())
        self.assertFalse(item['title_source_errors'])
        self.assertFalse(item.get('adopted_cover'))
        self.assertNotIn('timeout', result['title_report']['items'][0]['reason'])

    def test_preview_application_rejects_conflicting_id_even_without_token(self):
        row = dict(source='dlsite', external_id='RJ01055128', title_zh='退货兔子4', title_zh_kind='official')
        with patch.object(batch_scrape, 'download_cover_to_project') as download:
            result = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj},
                [dict(project_id=self.proj.id, candidate=row)], projects_dir=self.root)
        download.assert_not_called()
        self.assertEqual(result['failed'], 1)
        self.assertFalse(self.proj.meta.get('title_zh'))
        self.assertEqual(self.proj.meta['rj_code'], self.case['anchor'])

    def test_previously_cleared_cover_and_title_stay_empty(self):
        self.proj.save_meta(cover_source='manual_cleared', title_zh='', title_zh_kind='manual')
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   cover_url=self.case['url'], title_zh='候选中文名', title_zh_kind='official')
        with (patch.object(analytics, 'search_metadata', return_value=dict(results=[row])),
              patch.object(batch_scrape, 'download_cover_to_project') as download):
            report = analytics.batch_scrape_projects([self.proj], only_missing=False)
        download.assert_not_called()
        item, = report['details']
        self.assertEqual(item['cover_status'], 'manual_protected')
        self.assertEqual(item['title_outcome']['reason'], '用户主动清空')
        self.assertEqual(self.proj.meta['title_zh'], '')
        self.assertFalse(item.get('adopted_title'))
        self.assertFalse(item.get('adopted_cover'))

    def test_title_only_preview_expires_on_installation_revision(self):
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   title_zh='候选中文名', title_zh_kind='official')
        plan = batch_scrape.preview_batch_scrape([self.proj], apply_cover=False, search_fn=lambda **kw: dict(results=[row]))
        self.proj.save_meta(installation_revision=2)
        result = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj}, plan['items'], apply_cover=False,
                                                      projects_dir=self.root)
        self.assertFalse(self.proj.meta.get('title_zh'))
        self.assertEqual(result['failed'], 1)
        self.assertIn('重新预览', result['details'][0]['reason'])

    def test_cleared_fields_are_not_missing_work(self):
        self.proj.save_meta(title_zh='', title_zh_kind='manual')
        cover_storage.delete_project_cover(self.proj)
        for module, run in ((analytics, analytics.batch_scrape_projects), (batch_scrape, batch_scrape.preview_batch_scrape)):
            with self.subTest(module=module.__name__), patch.object(module, 'search_metadata') as search:
                result = run([self.proj])
                search.assert_not_called()
                self.assertEqual(result['total'], 0)

    def test_title_search_outage_preserves_cleared_cover_reason(self):
        cover_storage.delete_project_cover(self.proj)
        self.enterContext(patch.object(title_translator, 'extract_local_chinese_title', return_value=''))
        for module, run, key in ((analytics, analytics.batch_scrape_projects, 'details'),
                                 (batch_scrape, batch_scrape.preview_batch_scrape, 'items'),
                                 (title_translator, title_translator.resolve_chinese_titles, 'details')):
            with self.subTest(module=module.__name__), patch.object(module, 'search_metadata', side_effect=TimeoutError('timeout')):
                report = run([self.proj])
                item, = report[key]
                self.assertEqual(item['cover_status'], 'manual_protected')
                self.assertFalse(item.get('cover_source_errors'))
                self.assertIn('timeout', item['title_source_errors'].values())
                self.assertIn('timeout', item['title_outcome']['reason'])

    def test_manual_clear_during_download_is_not_a_bad_image_or_channel_failure(self):
        from tests.test_cover_submission import _image
        row = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'],
                   cover_url=self.case['url'])

        def clear_while_reading(request, **kwargs):
            cover_storage.delete_project_cover(self.proj)
            return _image(), 'image/png', request.full_url

        with (patch.object(title_translator, 'search_metadata', return_value=dict(results=[row])),
              patch.object(title_translator, 'extract_local_chinese_title', return_value=''),
              patch.object(metadata_scraper, '_urlopen_read', side_effect=clear_while_reading)):
            report = title_translator.resolve_chinese_titles([self.proj])
        item, = report['details']
        self.assertEqual(item['cover_status'], 'manual_protected')
        self.assertEqual(report['outcomes']['invalid_image'], 0)
        self.assertFalse(item.get('cover_source_errors'))
        self.assertFalse(report['retryable_ids'])
        self.assertFalse(item.get('adopted_cover'))
        self.assertFalse(self.proj.cover_path())

    def test_confirmed_fallback_does_not_cross_store_or_release(self):
        self.proj.save_meta(release_id='r123')
        first = dict(cover_url=self.case['url'], cover_source='dlsite', cover_external_id=self.case['anchor'],
                     cover_release_id='r123')
        other = dict(first, cover_url=first['cover_url'] + '?other', cover_release_id='r456')
        unrelated = dict(first, cover_url=first['cover_url'] + '?unrelated', cover_external_id='RJ01055128')
        row = dict(source='dlsite', external_id=self.case['anchor'], release_id='r123', **first,
                   cover_assets=[first, other, unrelated])
        with patch.object(batch_scrape, 'download_cover_to_project', side_effect=TimeoutError('timeout')) as download:
            report = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj},
                [dict(project_id=self.proj.id, candidate=row)], projects_dir=self.root)
        self.assertEqual([call.args[1] for call in download.call_args_list], [first['cover_url']])
        self.assertEqual(report['details'][0]['cover_status'], 'download_failed')

    def test_cover_only_outage_preserves_manual_title(self):
        self.proj.save_meta(title_zh='', title_zh_kind='manual')
        with patch.object(title_translator, 'search_metadata', side_effect=TimeoutError('art timeout')):
            result = title_translator.resolve_chinese_titles([self.proj])
        item, = result['details']
        self.assertEqual(item['cover_status'], 'channel_unavailable')
        self.assertIn('art timeout', item['cover_source_errors'].values())
        self.assertFalse(item.get('title_source_errors'))
        self.assertEqual(item['title_outcome']['reason'], '用户主动清空')

    def test_cleared_cover_does_not_trigger_cover_channel_or_retry(self):
        cover_storage.delete_project_cover(self.proj)
        response = dict(results=[], cover_source_errors={'vndb_release': 'timeout'})
        self.proj.save_meta(release_id='r123')
        self.enterContext(patch.object(title_translator, 'extract_local_chinese_title', return_value=''))
        for module, run, key in ((analytics, analytics.batch_scrape_projects, 'details'),
                                 (batch_scrape, batch_scrape.preview_batch_scrape, 'items'),
                                 (title_translator, title_translator.resolve_chinese_titles, 'details')):
            with self.subTest(module=module.__name__), patch.object(module, 'search_metadata', return_value=response) as search:
                result = run([self.proj])
                self.assertFalse(search.call_args.kwargs['include_cover_channels'])
                self.assertEqual(result[key][0]['cover_status'], 'manual_protected')
                self.assertFalse(result['cover_source_errors'])
                self.assertFalse(result.get('retryable_ids'))

    def test_apply_keeps_scoped_query_failures(self):
        candidate = dict(source='dlsite', external_id=self.case['anchor'], original_title=self.case['original'])
        selection = dict(project_id=self.proj.id, candidate=candidate, title_source_errors={'dlsite:zh_TW': 'timeout'},
                         community_source_errors={'bangumi_reviews': 'offline'}, cover_source_errors={'vndb_release': '429'})
        result = batch_scrape.apply_batch_scrape_plan({self.proj.id: self.proj}, [selection], projects_dir=self.root)
        item, = result['details']
        self.assertEqual(item['cover_status'], 'channel_unavailable')
        self.assertEqual(result['cover_source_errors'], {'vndb_release': '429'})
        self.assertEqual(result['community_source_errors'], {'bangumi_reviews': 'offline'})
        self.assertIn('timeout', item['title_outcome']['reason'])
        self.assertNotIn('offline', item['title_outcome']['reason'])
        self.assertNotIn('429', item['title_outcome']['reason'])
