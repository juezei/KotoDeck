"""Rebind one active installation without moving any game or snapshot files."""
import os
from pathlib import Path

from .chinese_localization import FIELD, classify, _manually_reviewed
from .fingerprints import compute_content_signature_from_dir
from .id_evidence import active_fields
from .import_hygiene import find_best_game_exe, resolve_meaningful_dir_name
from .installations import _make_install_id, compute_game_fingerprint, installation_version, snapshot_updates
from .local_anchors import extract_local_game_anchors
from .name_parser import parse_release_name
from .path_normalizer import normalize_game_root_dir
from .project_lifecycle import INSTALLATION_OWNERSHIP_LOCK, ProjectConflict, canonical_path, iter_project_records
from .work_identity import conflicting_ids


def _active_index(meta, installations):
    active = meta.get('active_installation_id')
    matches = [i for i, row in enumerate(installations) if active and row.get('id') == active]
    if not matches and meta.get('game_dir'):
        path = canonical_path(meta['game_dir'])
        matches = [i for i, row in enumerate(installations) if canonical_path(row['game_dir']) == path]
    if len(matches) != 1:
        raise ProjectConflict('无法确定当前安装，请先核对版本', 'installation_changed')
    return matches[0]


def _launcher(directory, engine, selected, previous):
    if selected:
        return os.path.abspath(selected)
    # 保留用户选中的相对启动路径。旧版绝对路径可能位于游戏目录外。
    if previous.get('exe_path'):
        old_exe = Path(previous['exe_path'])
        old_dir = Path(previous['game_dir'])
        if old_exe.is_relative_to(old_dir):
            candidate = Path(directory) / old_exe.relative_to(old_dir)
            if candidate.is_file() and Path(canonical_path(candidate)).is_relative_to(canonical_path(directory)):
                return str(candidate)
    return find_best_game_exe(directory, engine)


def _replacement(previous, directory, engine, selected):
    exe = _launcher(directory, engine, selected, previous)
    label = resolve_meaningful_dir_name(directory)
    parsed = parse_release_name(label)
    anchors = extract_local_game_anchors(directory, engine)
    target = dict(previous, id=_make_install_id(directory), game_dir=directory, engine=engine, exe_path=exe,
                  label=label, version=installation_version(directory, engine, exe, parsed) or previous.get('version', ''),
                  edition=parsed.get('edition') or previous.get('edition', ''),
                  platform=parsed.get('platform') or previous.get('platform', ''))
    for key in ('internal_title', 'developer', 'id_evidence'):
        target[key] = anchors[key]
    if not _manually_reviewed(previous.get(FIELD)):
        target[FIELD] = classify(target, previous=previous, refresh=True)
    return target


def replace_active_installation(proj, game_dir, engine, exe_path):
    with proj.write_scope():
        meta = proj.meta
        engine = engine or meta.get('engine') or 'generic'
        directory = normalize_game_root_dir(game_dir, engine)
        if not directory or not os.path.isdir(directory):
            raise ValueError(f'目录不存在：{directory}')
        installations = proj.get_installations()
        index = _active_index(meta, installations)
        target = _replacement(installations[index], directory, engine, exe_path)
        if reason := conflicting_ids(meta, target):
            raise ProjectConflict(reason, 'installation_id_conflict')
        path = canonical_path(directory)
        for i, row in enumerate(installations):
            if i != index and (row.get('id') == target['id'] or canonical_path(row['game_dir']) == path):
                raise ProjectConflict('目录已属于本作品的另一安装，请切换版本', 'installation_path_conflict')
        installations[index] = target
        updates = active_fields(meta, target)
        if 'id_evidence' in meta:
            updates['id_evidence'] = target['id_evidence']
        updates.update(snapshot_updates(meta, directory, engine))
        updates.update(installations=installations, active_installation_id=target['id'],
                       game_dir=directory, engine=engine, exe_path=target['exe_path'],
                       fingerprint=compute_game_fingerprint(directory, engine),
                       content_sig=compute_content_signature_from_dir(directory, engine),
                       hook_installed=False, mounted_cache_digest='')
        with INSTALLATION_OWNERSHIP_LOCK:
            for record in iter_project_records(proj.projects_dir):
                if record.id != proj.id and path in record.paths:
                    raise ProjectConflict('目录已属于其他项目', 'installation_path_conflict', project_id=record.id)
            proj.save_meta(**updates)
