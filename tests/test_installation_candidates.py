"""Admission tests with the same isolated HTTP server as the identity suite."""
import json
from pathlib import Path
import unittest

from core.library import project
import test_installation_identity as identity


class CandidateTests(unittest.TestCase):
    setUp = identity.InstallationIdentityTests.setUp
    post = identity.InstallationIdentityTests.post
    open = identity.InstallationIdentityTests.open
    batch = identity.InstallationIdentityTests.batch
    renpy = identity.InstallationIdentityTests.renpy
    assert_pending = identity.InstallationIdentityTests.assert_pending

    def test_moon_candidate_order_and_explicit_choice(self):
        from core.identity import match_existing_project
        config = 'define config.save_directory = "studio_moon_project"'
        ids = ['810001', '920002']
        for key in ids:
            self.open(self.renpy(key + '/Moon', config=config, app_id=key), force_new=True)
        game = self.renpy('C/Moon v2.0', config=config)
        projects = project.list_project_objects()
        for order in (projects, projects[::-1]):
            match = match_existing_project(game, 'renpy', order)
            self.assertFalse(match['auto_merge'])
            self.assertEqual(sorted(p['steam_app_id'] for p in match['candidate_projects']), ids)
        pending = self.assert_pending(game, 'ambiguous_candidates')
        first, second = pending['candidate_projects']
        self.assertEqual(self.batch(game, attach_to_project_id=second['id'],
                                    candidate_revision=first['candidate_revision'])['failed'], 1)
        self.assertEqual(self.batch(game, attach_to_project_id=second['id'],
                                    candidate_revision=second['candidate_revision'])['merged'], 1)
        self.assertEqual(len(project.Project(first['id']).get_installations()), 1)
        self.assertEqual(len(project.Project(second['id']).get_installations()), 2)

    def test_same_batch_missing_number_first_or_last(self):
        # 历史真实目录 #171 与评估 Moon 的编号对照，同批内交换顺序。
        for i, title in enumerate(('猩红法则0.4.0', 'Moon')):
            config = f'define config.save_directory = "campaign_{i}"'
            games = [self.renpy(f'{i}/{j}/{title}', config=config, app_id=number)
                     for j, number in enumerate(('', '81000' + str(i), '92000' + str(i)))]
            items = [{'game_dir': game} for game in (games if i == 0 else games[::-1])]
            result = self.post('library/batch-open', items=items)
            self.assertEqual((result['merged'], result['imported']), (0, 2))
            [pending] = result['pending_confirmations']
            self.assertEqual(len(pending['candidate_projects']), 2)
            self.assertIsNone(project.find_project_by_dir(games[0]))

    def test_recorded_peeping_office_worker_aliases_require_a_choice(self):
        samples = Path(__file__).parent / 'fixtures/metadata/cover_title_samples.json'
        row = next(row for row in json.loads(samples.read_text('utf-8')) if row['original'] == 'Peeping Office Worker')
        for prefix in ('first', 'second'):
            self.open(self.renpy(prefix + '/' + row['original']), force_new=True)
        update = self.renpy(row['observed']['folder'])
        pending = self.assert_pending(update, 'ambiguous_candidates')
        self.assertEqual(len(pending['candidate_projects']), 2)
        target = pending['candidate_projects'][0]
        project.Project(target['id']).save_meta(developer='Updated studio')
        result = self.batch(update, attach_to_project_id=target['id'], candidate_revision=target['candidate_revision'])
        self.assertEqual(result['errors'][0]['code'], 'installation_changed')
        self.assertIsNone(project.find_project_by_dir(update))
        self.assertEqual(self.batch(update, force_new=True)['imported'], 1)
