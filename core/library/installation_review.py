"""Bind a user's installation choice to the identity evidence they reviewed."""
import hashlib
import json
import os

from .local_anchors import extract_local_game_anchors
from .name_parser import parse_release_name
from .project_lifecycle import ProjectConflict


def stamp_candidates(match, directory, anchors, projects):
    rows = match.get('candidate_projects')
    if not rows:
        return
    rows.sort(key=lambda row: (row['id'], row['game_dir']))
    for row in rows:
        project = projects.get(row['id'])
        if not project or not project.id:
            continue
        meta = project.meta
        evidence = [os.path.normcase(directory), anchors, match['fingerprint'], match['content_sig'], row,
                    meta.get('fingerprint'), meta.get('installation_revision'), meta.get('created_at'),
                    meta.get('active_installation_id'), meta.get('release_id'), meta.get('internal_title')]
        data = json.dumps(evidence, sort_keys=True).encode('utf-8')
        row['candidate_revision'] = hashlib.sha256(data).hexdigest()


def check_selection(request, directory, engine, project_id, projects):
    from .identity import match_existing_project
    revision = request.get('candidate_revision')
    if revision is None:
        return  # Older callers still pass through the installation's ownership and ID checks.
    match = match_existing_project(directory, engine, projects)
    for row in match.get('candidate_projects', []):
        if row['id'] == project_id and revision and row.get('candidate_revision') == revision and not row['conflict_reason']:
            return
    raise ProjectConflict('候选项目或安装证据已变化，请重新扫描并核对', 'installation_changed')


def has_store_number(directory, engine):
    from .import_hygiene import resolve_meaningful_dir_name
    anchors = extract_local_game_anchors(directory, engine)
    return bool(anchors.get('steam_app_id') or anchors.get('rj_code')
                or parse_release_name(resolve_meaningful_dir_name(directory)).get('rj_code'))
