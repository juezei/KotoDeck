"""Minimal recorded fields from the December 28 review plus counterexamples."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request

from core.library import metadata_scraper as scraper, http_client
from core.library.batch_scrape_helpers import apply_safe_meta_patch
from core.library.edition_lookup import select_release
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.metadata_selection import verified_cover_rows
from core.project import Project


class ReleaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.proj = Project('test', projects_dir=Path(self.enterContext(TemporaryDirectory())))

    def reflection_records(self):
        # Steam 两版来自归档响应。下载版摘自增强方案 §4.5 和下方发行记录回放。
        path = Path(__file__).with_name('fixtures') / 'metadata/summer_pockets_cover.json'
        records = json.loads(path.read_text(encoding='utf8'))['vndb']['results']
        records.append(dict(id='r72534', title='Summer Pockets REFLECTION BLUE - Download Edition',
                            official=True, patch=False, platforms=['win'], languages=[dict(lang='ja')],
                            vns=[dict(id='v20424', rtype='complete')],
                            extlinks=[dict(url='https://www.dlsite.com/soft/work/=/product_id/VJ013550.html')]))
        self.proj.save_meta(internal_title=records[1]['title'], external_ids={'vndb': 'v20424', 'steam': '3418570'},
                            steam_app_id='3418570', confirmed_store_ids={'steam': '3418570'})
        self.enterContext(patch.object(scraper, '_http_post_json', return_value={'results': records}))
        return records

    def test_related_download_edition_is_visible_but_not_a_shared_store_number(self):
        self.reflection_records()
        original, steam, download = select_release(self.proj, {})['items']
        self.assertTrue(original['reason'])
        self.assertTrue(download['reason'])
        link, = steam['release_links']
        self.assertEqual((link['relation'], link['release_id'], link['external_id']), ('related', 'r72534', 'VJ013550'))
        result = select_release(self.proj, {'choice': steam})['project']
        self.assertEqual(result['release_links'], [link])
        self.assertEqual(result['release_id'], 'r102263')
        self.assertEqual(result['id_sources']['steam_app_id']['release_id'], 'r102263')
        self.assertEqual(result['external_ids'], {'steam': '3418570', 'vndb': 'v20424'})
        self.assertFalse(result['rj_code'])
        candidate = dict(source='dlsite', external_id='VJ013550', original_title=steam['title'], developer='VISUAL ARTS / Key')
        evaluated = evaluate_scrape_candidates({**self.proj.meta, 'developer': candidate['developer']}, [candidate])
        self.assertIsNone(evaluated['best'])
        self.assertIn('另一发行版', evaluated['conflicts'][0]['reasons'][0])
        with self.assertRaises(ValueError):
            apply_safe_meta_patch(self.proj, candidate)
        self.assertEqual(self.proj.meta['release_links'], [link])
        self.proj.save_meta(active_installation_id='other')
        self.assertFalse(self.proj.stats()['release_links'])
        self.assertFalse(self.proj.meta['release_id'])

    def test_same_record_second_store_requires_explicit_choice_and_revalidation(self):
        records = self.reflection_records()
        # 边界变体：把下载版外链移到同一发行记录，模拟同一发行号含两店。
        dlsite = records.pop()['extlinks'][0]
        records[1]['extlinks'].append(dlsite)
        _, steam, download = select_release(self.proj, {})['items']
        self.assertFalse(download['reason'])
        self.assertEqual(steam['release_links'][0]['relation'], 'same_release')
        self.assertNotIn('dlsite', self.proj.meta['external_ids'])
        before = self.proj.meta
        for invalid in [dlsite['url'] + '.exe', dlsite['url'].replace('.com/', '.com.example/'),
                        dlsite['url'].replace('VJ013550', 'RJ318008')]:
            records[1]['extlinks'][-1] = dict(url=invalid)
            with self.assertRaises(ValueError):
                select_release(self.proj, {'choice': download})
            self.assertEqual(self.proj.meta, before)
        records[1]['extlinks'][-1] = dlsite
        records[1]['extlinks'].append(records[0]['extlinks'][0])
        self.assertTrue(all(row['reason'] for row in select_release(self.proj, {})['items']))
        records[1]['extlinks'].pop()
        selected = select_release(self.proj, {'choice': download})['project']
        self.assertEqual(selected['rj_code'], 'VJ013550')
        self.assertEqual(selected['steam_app_id'], '3418570')
        self.assertEqual(selected['id_sources']['rj_code']['url'], dlsite['url'])
        self.assertEqual(selected['external_ids'], {'dlsite': 'VJ013550', 'steam': '3418570', 'vndb': 'v20424'})

    def test_legacy_selected_release_requires_matching_second_store_link(self):
        self.reflection_records()
        self.proj.save_meta(release_id='r102263', developer='VISUAL ARTS / Key')
        candidate = dict(source='dlsite', external_id='VJ013550', original_title=self.proj.meta['internal_title'],
                         developer='VISUAL ARTS / Key')
        stale = dict(site='dlsite', relation='same_release', release_id='r72534', external_id='VJ013550')
        for links in (None, [], [stale]):
            self.proj.save_meta(release_links=links)
            before = self.proj.meta
            self.assertIsNone(evaluate_scrape_candidates(before, [candidate])['best'])
            with self.assertRaisesRegex(ValueError, '同一发行记录'):
                apply_safe_meta_patch(self.proj, candidate)
            self.assertEqual(self.proj.meta, before)
        self.proj.save_meta(release_links=[dict(stale, release_id='r102263')])
        apply_safe_meta_patch(self.proj, candidate)
        self.assertEqual(self.proj.meta['release_id'], 'r102263')
        self.assertEqual(self.proj.meta['rj_code'], 'VJ013550')

    def test_batch_undo_restores_release_pair_unless_later_reconfirmed(self):
        from core.library.batch_scrape_history import _batch_record, _undo_record
        self.reflection_records()
        choice = select_release(self.proj, {})['items'][1]
        select_release(self.proj, {'choice': choice})
        original = self.proj.meta
        updates = dict(release_id='', release_links=[], developer='VISUAL ARTS / Key')
        self.proj.save_meta(**updates)
        record = _batch_record(self.proj, original, updates, '', 1, False)
        self.assertTrue(_undo_record(self.proj, record))
        self.assertEqual(self.proj.meta['release_id'], 'r102263')
        self.assertEqual(self.proj.meta['release_links'], original['release_links'])
        self.proj.save_meta(**updates)
        self.proj.save_meta(release_id='r102263', release_links=[])
        self.assertTrue(_undo_record(self.proj, record))
        self.assertEqual(self.proj.meta['release_links'], [])

    def test_release_choice_expires_after_switch_back_and_does_not_confirm_other_hint(self):
        self.reflection_records()
        self.proj.save_meta(rj_code='VJ013550', id_evidence=[dict(site='dlsite', value='VJ013550', kind='document', file='README')])
        choice = select_release(self.proj, {})['items'][1]
        self.proj.save_meta(installation_revision=2)
        with self.assertRaises(ValueError):
            select_release(self.proj, {'choice': choice})
        fresh = select_release(self.proj, {})['items'][1]
        result = select_release(self.proj, {'choice': fresh})['project']
        self.assertNotIn('dlsite', result['external_ids'])
        self.assertEqual(result['id_sources']['rj_code']['method'], 'hint')

    def test_steam_detail_only_after_exact_title(self):
        name = 'Black Myth: Wukong'
        hit = dict(source='steam', external_id='2358720', original_title=name, developer='')
        details = dict(**{**hit, 'developer': 'Game Science'}, title_zh='黑神话：悟空', title_zh_kind='official')
        with (patch.object(scraper, 'scrape_steam', return_value=[hit, hit.copy()]),
              patch.object(scraper, 'scrape_steam_by_appid', return_value=[details]) as fetch):
            for title, dev, expected in [(name, 'Game Science', True), (name, '', False),
                                         (name, 'Other', False), (name + ' 2', 'Game Science', False)]:
                target = dict(internal_title=title, developer=dev)
                result = scraper.search_metadata(title, sources=['steam'], target_meta=target)
                self.assertEqual(len(result['results']), 1)
                ev = evaluate_scrape_candidates(target, result['results'])
                self.assertEqual(bool(ev['best']), expected)
                if expected:
                    self.assertEqual(ev['best']['title_zh'], '黑神话：悟空')
            self.assertEqual(fetch.call_count, 2)
            fetch.side_effect = TimeoutError('timeout')
            target = dict(original_title=name, developer='Game Science')
            result = scraper.search_metadata(name, sources=['steam'], target_meta=target)
            self.assertIn('steam:2358720', result['errors'])
            self.assertIsNone(evaluate_scrape_candidates(target, result['results'])['best'])
        for fields in ({'type': 'music'}, {'steam_appid': 845880}):
            with patch.object(scraper, '_http_get_json', return_value={'2358720': dict(success=True, data=fields)}):
                self.assertEqual(scraper.scrape_steam_by_appid('2358720'), [])

    def test_variants_and_version_exclusion(self):
        meta = dict(internal_title="The Witch's House", name='rpgvx-witchhouse')
        original = dict(source='bangumi', external_id='52337', original_title=meta['internal_title'])
        remake = dict(original, external_id='525135', original_title=meta['internal_title'] + ' MV')
        with patch.object(scraper, 'scrape_bangumi', side_effect=[[], [remake, original]]) as fetch:
            result = scraper.search_metadata(meta['internal_title'], sources=['bangumi'], target_meta=meta)
        self.assertEqual(fetch.call_args_list[0].args[0], meta['internal_title'])
        self.assertEqual(fetch.call_count, 2)
        ev = evaluate_scrape_candidates(meta, result['results'])
        self.assertEqual(ev['status'], 'needs_confirm')
        self.assertEqual(ev['candidates'][0]['external_id'], '52337')
        self.assertEqual(ev['candidates'][0]['matched_query'], fetch.call_args.args[0])
        self.assertEqual(ev['conflicts'][0]['external_id'], '525135')

    def test_community_detail_alias_never_becomes_official(self):
        base = dict(original_title='Summer Pockets', developer='VISUAL ARTS / Key')
        main = dict(source='bangumi', external_id='200763', original_title='Summer Pockets',
                    title_zh='夏日口袋', title_zh_kind='community')
        extra = dict(main, external_id='295957', original_title='Summer Pockets REFLECTION BLUE')
        detail = dict(id=200763, type=4, infobox=[dict(key='开发', value='VISUAL ARTS / Key')])
        with (patch.object(scraper, 'scrape_bangumi', return_value=[main, extra]),
              patch.object(scraper, '_urlopen_read', side_effect=lambda req, **kw: (b'', 'text/html', req.full_url)),
              patch.object(scraper, '_http_get_json', return_value=detail) as fetch):
            results = scraper.search_metadata('Summer Pockets', sources=['bangumi'], target_meta=base)['results']
            self.assertEqual(fetch.call_count, 1)
        best = evaluate_scrape_candidates(base, results)['best']
        self.assertEqual(best['title_zh'], '')
        self.assertEqual(best['aliases'], ['夏日口袋'])
        self.assertEqual(best['external_ids'], {'bangumi': '200763'})

    def test_release_mapping_is_one_explicit_store_at_a_time(self):
        def release(rid, name, url, langs):
            return dict(id=rid, title=name, official=True, patch=False, platforms=['win'],
                        vns=[dict(id='v20424', rtype='complete')], languages=[dict(lang=l) for l in langs],
                        extlinks=[dict(url=url)])
        base = 'Summer Pockets'
        enhanced = base + ' REFLECTION BLUE'
        r1 = release('r71942', base, 'https://store.steampowered.com/app/897220/', ['en', 'zh-Hans'])
        r2 = release('r102263', enhanced, 'https://store.steampowered.com/app/3418570/', ['en', 'ja', 'zh-Hans'])
        r3 = release('r72534', enhanced + ' - Download Edition',
                     'https://www.dlsite.com/soft/work/=/product_id/VJ013550.html', ['ja'])
        self.proj.save_meta(internal_title=base, external_ids={'vndb': 'v20424'})
        records = [r1, r2, r3, dict(r1, patch=True), dict(r2, official=False), dict(r3, platforms=['mac'])]
        with patch.object(scraper, '_http_post_json', return_value={'results': records}):
            rows = select_release(self.proj, {})['items']
            self.assertEqual([r['external_id'] for r in rows], ['897220', '3418570', 'VJ013550'])
            self.assertEqual(len(select_release(self.proj, {'language': 'zh-Hans'})['items']), 2)
            for row in rows[1:]:
                with self.assertRaises(ValueError):
                    select_release(self.proj, dict(choice=row))
            self.assertEqual(self.proj.meta['external_ids'], {'vndb': 'v20424'})
            select_release(self.proj, dict(choice=rows[0]))
        self.assertEqual(self.proj.meta['external_ids']['steam'], '897220')
        self.assertEqual(self.proj.meta['release_id'], 'r71942')
        art = [dict(source='steam', external_id=r['external_id'], release_id=r['release_id'], cover_url='image') for r in rows]
        self.assertEqual(verified_cover_rows(self.proj.meta, art), art[:1])

    def test_only_share_identical_inflight_requests(self):
        start, finish = threading.Event(), threading.Event()
        def fetch(req, **kwargs):
            start.set()
            finish.wait(3)
            return req.full_url
        with patch.object(http_client, '_request_with_retry', side_effect=fetch) as transport, ThreadPoolExecutor(3) as pool:
            def call(lang):
                return http_client.urlopen_read_with_retry(Request('https://example.org/appdetails?l=' + lang))
            first = pool.submit(call, 'en')
            self.assertTrue(start.wait(2))
            with patch.object(http_client.Future, 'result', autospec=True, side_effect=lambda f, timeout: finish.set() or 'shared'):
                self.assertEqual(call('en'), 'shared')
            first.result()
            call('ja')
            self.assertEqual(transport.call_count, 2)
