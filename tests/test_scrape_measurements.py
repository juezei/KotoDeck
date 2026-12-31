"""Offline batch measurements with archived Steam appdetails names."""
import json
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from core.library import batch_scrape, http_client
from core.library.project import Project
from tests.test_scraper_title_provenance import _STEAM_NAMES


class PreviewMeasurements(unittest.TestCase):
    def test_separate_request_counts_and_repeatable_preview(self):
        def response(req, **kwargs):
            params = parse_qs(urlsplit(req.full_url).query)
            aid, locale = params['appids'][0], params['l'][0]
            data = dict(name=_STEAM_NAMES[int(aid)][locale], steam_appid=int(aid), type='game')
            return json.dumps({aid: dict(success=True, data=data)}).encode(), 'application/json', req.full_url

        root = self.enterContext(tempfile.TemporaryDirectory())
        projects = []
        for aid, names in _STEAM_NAMES.items():
            project = Project(str(aid), projects_dir=root)
            project.save_meta(name=names['english'], steam_app_id=str(aid))
            projects.append(project)
        self.enterContext(patch.object(batch_scrape, 'get_default_catalog', return_value=None))
        self.enterContext(patch.object(http_client, 'pooled_direct_request', side_effect=response))
        for _ in range(2):
            report = batch_scrape.preview_batch_scrape(projects, sources=['steam'], apply_cover=False)
            self.assertFalse(report['source_errors'])
            self.assertEqual(report['failed'], 0)
            self.assertEqual(report['timing']['count'], 2)
            for item in report['items']:
                self.assertEqual(item['requests_by_host'], {'store.steampowered.com': 4})
            times = sorted(item['elapsed_ms'] for item in report['items'])
            self.assertEqual(times, [report['timing']['p50_ms'], report['timing']['p95_ms']])
            self.assertGreaterEqual(report['timing']['total_ms'], max(times))
            self.assertTrue(all(not project.meta.get('title_zh') for project in projects))

    def test_nearest_rank_and_empty_batch(self):
        items = [dict(elapsed_ms=value) for value in range(20, 0, -1)]
        result = batch_scrape._preview_timings(items, 0)
        self.assertEqual((result['p50_ms'], result['p95_ms']), (10, 19))
        self.assertIsNone(batch_scrape._preview_timings([], 0)['p95_ms'])
