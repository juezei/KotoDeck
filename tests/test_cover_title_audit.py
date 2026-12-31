import unittest

from scripts.audit_cover_title import audit, load_samples, replay_local_ranking, score


class HistoricalAuditTests(unittest.TestCase):
    def test_local_candidates_from_recorded_folder_names(self):
        samples = load_samples()
        rows = replay_local_ranking(samples)
        report = audit(rows)
        for split, cover, title in [('dev', 26, 9), ('holdout', 11, 7)]:
            for field, total in [('cover', cover), ('title', title)]:
                metric = report[split][field]['top3_recall']
                self.assertEqual((metric['hits'], metric['denominator']), (total, total))
        office = next(r for r in samples if r['id'] == 'dec23-15')
        self.assertEqual(office['observed']['folder'], 'Peeping Office Worker v1.1.2')
        office['observed']['folder'] = 'Immoral-Bathhouse'
        changed = audit(replay_local_ranking(samples))['all']
        self.assertEqual(changed['cover']['top3_recall']['hits'], 36)
        self.assertEqual(changed['title']['top3_recall']['hits'], 15)

    def test_historical_splits_and_evidence(self):
        rows = load_samples()
        report = audit(rows)
        self.assertEqual([report[s]['works'] for s in ('all', 'dev', 'holdout')], [39, 28, 11])
        self.assertEqual(len({r['observed']['source'] for r in rows}), 39)
        for row in rows:
            self.assertEqual(row['title_answers'] is not None, bool(row['title_evidence']))
            self.assertRegex(row['observed']['cover'], r'^[a-f0-9]{64}$')
            self.assertNotIn('cover_candidates', row['observed'])
            self.assertNotIn('title_candidates', row['observed'])
        for group in report.values():
            for field in ('cover', 'title'):
                ranking = group[field]['top3_recall']
                self.assertIsNone(ranking['rate'])
                self.assertIsNone(ranking['hits'])
                self.assertEqual(ranking['missing'], group[field]['positive'])

    def test_historical_scores_and_unknown_writes(self):
        report = audit(load_samples())
        cover = report['all']['cover']
        title = report['all']['title']
        self.assertEqual(cover['unknown_ids'], ['dec23-19', 'dec23-31'])
        self.assertEqual(cover['auto_precision']['denominator'], 39)
        self.assertEqual(cover['judged_auto_precision']['denominator'], 37)
        self.assertEqual(cover['auto_coverage']['hits'], 37)
        self.assertEqual(cover['card_title_damage']['denominator'], 0)
        self.assertEqual(title['unknown'], 22)
        self.assertEqual(title['negative'], 1)
        self.assertEqual(title['wrong_write_ids'], ['dec23-42'])
        self.assertEqual(title['auto_precision']['denominator'], 29)
        self.assertEqual(title['auto_precision']['missing'], 12)
        self.assertEqual(title['judged_auto_precision']['rate'], 16 / 17)
        self.assertEqual(title['auto_coverage']['hits'], 16)
        self.assertEqual(title['blank_reasons'], {'search_only': 10})
        self.assertIsNone(cover['auto_precision']['rate'])
        self.assertIsNone(title['auto_precision']['rate'])
        self.assertEqual(report['dev']['title']['judged_auto_precision']['rate'], 1)
        self.assertEqual(report['holdout']['title']['auto_precision']['rate'], 7 / 8)
        self.assertEqual(report['holdout']['cover']['auto_precision']['hits'], 11)

    def test_labels_cannot_change_archived_outputs(self):
        first, second, *_ = load_samples()
        first['cover_answers'] = second['cover_answers']
        first['title_answers'] = second['title_answers']
        for field in ('cover', 'title'):
            result = score([first], field)
            self.assertEqual(result['wrong_write_ids'], ['dec23-01'])
            self.assertEqual(result['auto_coverage']['rate'], 0)
            self.assertIsNone(result['top3_recall']['rate'])

    def test_duplicate_work_or_invalid_split_is_rejected(self):
        first, second, *_ = load_samples()
        with self.assertRaises(ValueError):
            audit([first, dict(second, original=first['original'].upper())])
        with self.assertRaises(ValueError):
            audit([first, dict(second, id=first['id'])])
        with self.assertRaises(ValueError):
            audit([dict(first, split='other')])


class MetricTests(unittest.TestCase):
    # 仅检验算式的抽象值，不进入历史样本。
    def test_ranking_cutoff_multiple_answers_and_blank(self):
        rows = [
            {'id': 1, 'title_answers': ['A', 'B'], 'observed': {
                'title_candidates': ['C', 'D', 'B'], 'title': None, 'search_title_zh': 'A',
            }},
            {'id': 2, 'title_answers': ['C'], 'observed': {
                'title_candidates': ['D', 'B', 'A', 'C'], 'title': 'C', 'title_kind': 'official',
            }},
            {'id': 3, 'title_answers': ['D'], 'observed': {
                'title_candidates': [], 'title': 'A', 'aliases': ['D'],
            }},
        ]
        result = score(rows, 'title')
        self.assertEqual(result['top3_recall']['rate'], 1 / 3)
        self.assertEqual(result['auto_precision']['rate'], 1 / 2)
        self.assertEqual(result['auto_coverage']['rate'], 1 / 3)
        self.assertEqual(result['title_hits']['search_title_zh'], 1)
        self.assertEqual(result['title_hits']['alias'], 1)
        self.assertEqual(result['title_hits']['official'], 1)

    def test_unknown_negative_and_missing_observation(self):
        rows = [
            {'id': 1, 'cover_answers': None, 'observed': {'cover': 'A'}},
            {'id': 2, 'cover_answers': [], 'observed': {'cover': 'B', 'cover_type': 'template'}},
            {'id': 3, 'cover_answers': [], 'observed': {'cover': None}},
        ]
        result = score(rows, 'cover')
        self.assertEqual(result['unjudged_write_ids'], [1])
        self.assertEqual(result['wrong_write_ids'], [2])
        self.assertEqual(result['cover_types']['template'], 1)
        self.assertEqual(result['judged_auto_precision']['rate'], 0)
        self.assertIsNone(result['auto_coverage']['rate'])
        self.assertIsNone(result['top3_recall']['rate'])
        rows = [{'id': 4, 'cover_answers': ['A'], 'observed': {'cover_candidates': ['A']}}]
        result = score(rows, 'cover')
        self.assertEqual(result['top3_recall']['rate'], 1)
        self.assertIsNone(result['auto_coverage']['rate'])
        self.assertIsNone(result['auto_precision']['rate'])
        self.assertEqual(result['blank_reasons'], {})


class BatchAuditTests(unittest.TestCase):
    def setUp(self):
        self.samples = {row['id']: row for row in load_samples()}

    def test_archived_batch_replay_preserves_unknowns_and_fixed_denominators(self):
        from scripts.audit_cover_title import audit_batch_reports

        alien = self.samples['dec23-02']
        hero = self.samples['dec23-42']
        unknown = self.samples['dec23-39']
        name = alien['observed']['title']
        cold = {'result': {'details': [
            {'project_id': 'Alien_Tenant_Wants_Horny_Energy_bca68d', 'name': name,
             'status': 'updated', 'fields': ['title_zh', 'cover'], 'elapsed_ms': 20,
             'title_top3': [{'text': name}], 'adopted_title': {'text': name, 'kind': 'official'},
             'cover_top3': [{'cover_url': alien['url']}], 'adopted_cover': {'sha256': alien['observed']['cover']}},
            {'project_id': 'hero-test', 'name': '另一种显示名称', 'title_outcome': {'name': hero['original']},
             'status': 'updated', 'fields': ['title_zh', 'cover'],
             'elapsed_ms': 40, 'cover_status': 'applied', 'adopted_cover': {'cover_url': hero['url']},
             'adopted_title': {'text': hero['observed']['title']}, 'cover_top3': []},
            {'project_id': 'unknown-test', 'name': unknown['original'], 'status': 'updated', 'fields': ['title_zh'],
             'elapsed_ms': 30, 'adopted_title': {'text': unknown['original']}},
            {'project_id': 'other', 'name': self.samples['dec23-01']['original'], 'elapsed_ms': 999},
        ], 'timing': {'count': 4, 'p50_ms': 30, 'p95_ms': 999,
                      'requests': {'count': 20, 'p50_ms': 1, 'p95_ms': 99}}}}
        warm = {'preview': {'items': [
            {'project_id': 'Alien_Tenant_Wants_Horny_Energy_bca68d', 'name': name, 'elapsed_ms': 10,
             'proposed': {'title_zh': name}, 'cover_top3': [{'sha256': alien['observed']['cover']}],
             'title_top3': [{'text': '甲'}, {'text': '乙'}, {'text': '丙'}, {'text': name}]},
        ], 'timing': {'count': 1, 'p50_ms': 10, 'p95_ms': 10,
                      'requests': {'count': 4, 'p50_ms': 2, 'p95_ms': 8}}}}
        report = audit_batch_reports(cold, warm)
        self.assertEqual(report['works'], 11)
        c, w = report['cold'], report['warm']
        self.assertEqual(c['unmatched_project_ids'], ['other'])
        self.assertEqual(c['cover']['top3_recall'], dict(hits=0, denominator=11, missing=10, rate=None))
        self.assertIn(alien['id'], c['cover']['missing_top3_ids'])
        self.assertEqual(c['cover']['unjudged_write_ids'], [hero['id']])
        self.assertEqual(c['cover']['judged_auto_precision']['rate'], 1)
        self.assertEqual(c['cover']['auto_coverage']['missing'], 9)
        self.assertEqual(c['title']['wrong_write_ids'], [hero['id']])
        self.assertEqual(c['title']['unjudged_write_ids'], [unknown['id']])
        self.assertEqual(c['title']['judged_auto_precision']['rate'], 0.5)
        self.assertEqual((c['timing']['p50_ms'], c['timing']['p95_ms']), (30, 40))
        self.assertIsNone(c['timing']['requests'])
        self.assertEqual(w['mode'], 'preview')
        self.assertEqual(w['cover']['top3_recall']['hits'], 1)
        self.assertEqual(w['title']['top3_recall']['hits'], 0)
        self.assertEqual(w['title']['auto_precision']['denominator'], 0)
        self.assertEqual(w['title']['auto_coverage']['missing'], 7)
        self.assertEqual(w['timing']['requests']['p95_ms'], 8)

    def test_a_ranked_digest_hit_is_decidable_with_other_candidates_missing(self):
        from scripts.audit_cover_title import audit_batch_reports

        row = self.samples['dec23-27']
        entry = {'project_id': row['id'], 'cover_top3': [
            {'cover_url': row['url']}, {'sha256': row['observed']['cover'].upper()},
        ], 'status': 'failed', 'fields': ['cover']}
        report = audit_batch_reports({'details': [entry]}, {'items': []})['cold']
        self.assertEqual(report['cover']['top3_recall']['hits'], 1)
        self.assertNotIn(row['id'], report['cover']['missing_top3_ids'])
        self.assertEqual(report['cover']['unjudged_write_ids'], [row['id']])
        self.assertEqual(report['timing']['missing_elapsed_ids'], [row['id']])
        with self.assertRaisesRegex(ValueError, 'repeated'):
            audit_batch_reports({'details': [entry, dict(entry, project_id=row['original'])]}, {'items': []})

    def test_cli_reads_preview_and_task_result_wrappers(self):
        import contextlib
        import io
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.audit_cover_title import main

        with TemporaryDirectory() as root, contextlib.redirect_stdout(io.StringIO()) as output:
            cold, warm = Path(root) / 'cold.json', Path(root) / 'warm.json'
            cold.write_text(json.dumps({'status': 'done', 'result': {'details': []}}), encoding='utf-8')
            warm.write_text(json.dumps({'items': []}), encoding='utf-8-sig')
            main(['--cold', str(cold), '--warm', str(warm)])
        report = json.loads(output.getvalue())
        self.assertEqual(len(report['cold']['missing_work_ids']), 11)
        self.assertEqual(report['cold']['mode'], 'batch')
        self.assertEqual(report['warm']['mode'], 'preview')
        self.assertIsNone(report['warm']['timing']['p95_ms'])
