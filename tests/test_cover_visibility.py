"""Offline card tests. KOTODECK_COVER_SAMPLES points only to 封面名字对照/covers."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

from core.library import batch_scrape, cover_storage, metadata_scraper
from core.library.cover_candidates import card_score, steam_cover_assets
from core.library.cover_visibility import cover_layout, detect_title_regions
from core.library.project import Project
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_translator import _download_best_cover
from server.routes_project_media import handle_project_media_post


_FIXTURES = Path(__file__).parent / 'fixtures' / 'metadata'
_RECORDS = json.loads((_FIXTURES / 'cover_title_samples.json').read_bytes())
_PUB = next(row for row in _RECORDS if row['id'] == 'dec23-16')
_SAMPLES = os.getenv('KOTODECK_COVER_SAMPLES')


def png(image):
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def lettering(size, position, background=(0, 0, 0, 0)):
    image = Image.new('RGBA', size, background)
    ImageDraw.Draw(image).text(position, 'Summer Pockets', fill='white', font=ImageFont.load_default(size=35))
    return png(image)


class CardGeometryTests(TestCase):
    def test_native_text_boxes_supplement_low_contrast_strokes(self):
        raw = png(Image.new('L', (400, 250), 128))
        result = {'lines': [{'text': 'Summer Pockets', 'box': [2, 12, 138, 30]},
                            {'text': '', 'box': [5, 5, 30, 30]},
                            {'text': 'invalid', 'box': [350, 20, 70, 50]}]}
        with (patch('core.library.cover_visibility.is_native_bridge_configured', return_value=True),
              patch('core.library.cover_visibility.native_ocr_bytes', side_effect=[result, None])):
            self.assertEqual(detect_title_regions(raw), [[0, .04, .355, .176]])
            self.assertEqual(detect_title_regions(raw), [])

    def test_transparent_lettering_and_unknown_boundaries(self):
        for portrait, size in ((False, (616, 353)), (True, (600, 900))):
            with self.subTest(portrait=portrait):
                edge = detect_title_regions(lettering(size, (1, 2)))
                middle = detect_title_regions(lettering(size, (130, 150)))
                self.assertTrue(middle)
                self.assertTrue(cover_layout(*size, edge, portrait=portrait)['crop_risk'])
                self.assertTrue(cover_layout(*size, edge, portrait=portrait)['contain'])
                self.assertFalse(cover_layout(*size, middle, portrait=portrait)['contain'])
                self.assertTrue(cover_layout(*size, middle, portrait=portrait, complete=True)['contain'])
                self.assertTrue(cover_layout(*size, [], portrait=portrait)['contain'])
                asset = dict(cover_width=size[0], cover_height=size[1])
                layout = {'cover_portrait': portrait}
                self.assertGreater(card_score(layout, dict(asset, title_regions=middle)),
                                   card_score(layout, dict(asset, title_regions=edge)))
        self.assertEqual(detect_title_regions(png(Image.new('RGB', (460, 215), 'gray'))), [])

    def test_recorded_summer_pockets_keeps_title_evidence_scoped_to_one_image(self):
        record = json.loads((_FIXTURES / 'summer_pockets_cover.json').read_bytes())
        with patch.object(metadata_scraper, '_http_get_json', return_value=record['steam']):
            row, = metadata_scraper.scrape_steam_by_appid('897220')
        row.update(cover_title_visible=False, cover_url=row['cover_assets'][0]['cover_url'])
        result = evaluate_scrape_candidates({'steam_app_id': '897220'}, [row])
        self.assertEqual(result['best']['cover_role'], '商店横幅')
        self.assertEqual(result['candidates'][0]['cover_url'], result['best']['cover_url'])
        self.assertNotIn('cover_title_visible', result['candidates'][0])
        self.assertNotIn('cover_title_visible', result['best'])
        self.assertIs(result['best']['cover_assets'][1]['cover_title_visible'], False)

    def test_clear_during_alternative_download_then_restore_portrait(self):
        with TemporaryDirectory() as directory:
            project = Project('rebirth_pub', projects_dir=directory)
            # Legacy migration would otherwise parse random temp suffixes like _3 as sequels.
            project.save_meta(name=_PUB['original'], original_title=_PUB['original'], steam_app_id='3236900',
                              external_ids={'steam': '3236900'}, game_dir=directory, engine='generic')
            assets = steam_cover_assets('3236900', _PUB['url'], edition=_PUB['original'])
            row = dict(source='steam', external_id='3236900', original_title=_PUB['original'],
                       cover_assets=assets, cover_url=assets[0]['cover_url'])
            evaluation = evaluate_scrape_candidates(project.meta, [row])
            self.assertEqual(evaluation['status'], 'matched', evaluation['candidates'][0]['reasons'])

            def read(request, **kwargs):
                if request.full_url == _PUB['url']:
                    cover_storage.delete_project_cover(project)
                return lettering((616, 353), (1, 2), '#18315f'), 'image/png', request.full_url

            with patch.object(metadata_scraper, '_urlopen_read', side_effect=read) as fetch:
                detail = {}
                self.assertFalse(_download_best_cover(project, row['cover_url'], evaluation, detail=detail))
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(detail['cover_status'], 'manual_protected')
                self.assertFalse(evaluation.get('invalid_images'))
                self.assertFalse(detail.get('cover_source_errors'))
            self.assertTrue(project.stats()['cover_manually_cleared'])
            self.assertFalse(project.cover_path())
            with patch('server.project_helpers.ensure_auto_cover') as restore:
                handle_project_media_post(Mock(), project, directory, 'cover',
                                          {'action': 'restore_auto', 'cover_portrait': True})
                restore.assert_called_once_with(project, directory, auto_scrape=True, cover_portrait=True)


@skipUnless(_SAMPLES, '需授权的历史封面目录 KOTODECK_COVER_SAMPLES')
class ArchivedCardTests(TestCase):
    def read_sample(self, number, digest):
        path, = Path(_SAMPLES).glob(f'{number:02d}_*')
        raw = path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest, path.name)
        return raw

    def test_exact_dec23_twenty_project_banners_in_both_layouts(self):
        # The comparison exports in covers/ differ from the actual API snapshots.
        root = Path(_SAMPLES).parent / '测试输出/projects'
        if not root.is_dir():
            self.skipTest('需 12 月 23 日历史接口快照')
        digests = []
        for path in root.glob('*/meta.json'):
            cover = json.loads(path.read_text(encoding='utf-8-sig')).get('cover')
            if not cover or Path(cover).name != cover:
                continue
            image = path.with_name(cover)
            if not image.is_file() or not image.resolve().is_relative_to(root.resolve()):
                continue
            with Image.open(image) as photo:
                if photo.size != (460, 215):
                    continue
            raw = image.read_bytes()
            digests.append(hashlib.sha256(raw).hexdigest())
            regions = detect_title_regions(raw)
            self.assertTrue(regions)
            for portrait in (False, True):
                self.assertTrue(cover_layout(460, 215, regions, portrait=portrait)['contain'])
        self.assertEqual(len(digests), 20)
        self.assertEqual(hashlib.sha256(''.join(sorted(digests)).encode()).hexdigest(),
                         '1b50db6884fccaed6aff00cf67e8463a31da7081977bcf85851b6c31f7c6b2c9')

    def test_historical_steam_banners_and_portrait(self):
        pub = detect_title_regions(self.read_sample(16, _PUB['sha256']))
        self.assertTrue(any(left < 0.05 and top < 0.15 and right > 0.3 and bottom > 0.35
                            for left, top, right, bottom in pub))
        island = next(row for row in _RECORDS if row['id'] == 'dec23-07')  # Happy Island Fantasy
        centered = detect_title_regions(self.read_sample(7, island['sha256']))
        self.assertTrue(any(left < 0.4 and right > 0.65 and bottom > 0.9 for left, _, right, bottom in centered))
        for regions in (pub, centered):
            for portrait in (False, True):
                self.assertTrue(cover_layout(460, 215, regions, portrait=portrait)['contain'])
        # 出会い朝霧煙草の残り香と夜明けの君, 600x900. The old 1.15 rule cut the lower text.
        raw = self.read_sample(22, 'f8731fbbca138207e2c5d2017baa6b4df86c0d9775fa19b8d5ae6e6513532830')
        regions = detect_title_regions(raw)
        self.assertTrue(any(top > 0.6 and bottom > 0.93 for _, top, _, bottom in regions))
        self.assertTrue(cover_layout(600, 900, regions, portrait=True)['crop_risk'])

    def test_local_scarlet_law_preserves_right_edge(self):
        raw = self.read_sample(30, 'cb643871df7ce0a3200d239c9c5597d7a197dcf9bd97cd136f4f2c619bbd2a85')
        evidence = cover_storage.image_evidence(raw, 'local')
        regions = evidence['title_regions']
        self.assertTrue(any(right > 0.95 and top > 0.5 for _, top, right, _ in regions))
        self.assertTrue(cover_layout(1920, 1080, regions)['contain'])

    def test_rebirth_pub_auto_and_batch_rank_same_size_art_before_single_publish(self):
        # Shift the same recorded banner inside two equal canvases to isolate position from resolution.
        raw = self.read_sample(16, _PUB['sha256'])
        with Image.open(io.BytesIO(raw)) as source:
            for portrait, size, center in ((False, (616, 353), (70, 64)), (True, (600, 900), (70, 340))):
                art = []
                for position in [(0, 0), center]:
                    canvas = Image.new('RGB', size, '#232323')
                    canvas.paste(source, position)
                    art.append(png(canvas))
                for batch in (True, False):
                    with self.subTest(portrait=portrait, batch=batch), TemporaryDirectory() as directory:
                        self.check_publication(directory, portrait, size, batch, art)

    def check_publication(self, directory, portrait, size, batch, art):
        project = Project('rebirth_pub', projects_dir=directory)
        project.save_meta(name=_PUB['original'], original_title=_PUB['original'], steam_app_id='3236900',
                          external_ids={'steam': '3236900'}, game_dir=directory, engine='generic',
                          title_zh_kind='manual', title_zh='')
        assets = steam_cover_assets('3236900', _PUB['url'], edition=_PUB['original'])
        first = assets[2 if portrait else 0]
        second = dict(first, cover_url=first['cover_url'] + '?variant=center')
        rejected = [dict(first, cover_role='社区封面', cover_url=first['cover_url'] + '?community'),
                    dict(first, cover_external_id='897220', cover_url=first['cover_url'].replace('3236900', '897220'))]
        row = dict(source='steam', external_id='3236900', original_title=_PUB['original'],
                   cover_assets=[first, *rejected, second], cover_url=first['cover_url'])
        urls = [first['cover_url'], second['cover_url']]
        evaluation = evaluate_scrape_candidates(dict(project.meta, cover_portrait=portrait), [row])
        self.assertEqual(evaluation['best']['cover_url'], urls[0])
        responses = [(data, 'image/png', url) for data, url in zip(art, urls)]
        with (patch.object(metadata_scraper, '_urlopen_read', side_effect=responses) as read,
              patch.object(cover_storage, 'publish_project_cover', wraps=cover_storage.publish_project_cover) as publish,
              patch.object(batch_scrape, 'get_default_catalog')):
            if batch:
                plan = batch_scrape.preview_batch_scrape([project], cover_portrait=portrait,
                                                        search_fn=lambda **kw: {'results': [row]})
                read.assert_not_called()
                result = batch_scrape.apply_batch_scrape_plan({project.id: project}, plan['items'], projects_dir=directory)
                self.assertEqual(result['details'][0]['cover_status'], 'applied')
            else:
                with (patch.object(batch_scrape, 'search_metadata', return_value={'results': [row]}),
                      patch('core.library.title_translator.fill_hidden_search_title_zh', return_value=False),
                      patch.dict(os.environ, KOTODECK_DISABLE_AUTO_SCRAPE='0')):
                    self.assertTrue(batch_scrape.auto_apply_best_online_match(project, cover_portrait=portrait))
            self.assertEqual([call.args[0].full_url for call in read.call_args_list], urls)
            publish.assert_called_once()
        meta = project.meta
        self.assertEqual(meta['cover_url_remote'], urls[1])
        self.assertEqual(meta['title_zh'], '')
        info = project.stats()['cover_evidence']
        self.assertEqual(info['sha256'], hashlib.sha256(art[1]).hexdigest())
        self.assertFalse(cover_layout(*size, info['title_regions'], portrait=portrait)['crop_risk'])
