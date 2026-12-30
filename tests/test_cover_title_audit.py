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
