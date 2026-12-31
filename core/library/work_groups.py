"""Reconcile duplicate library cards without moving their installation data."""
from contextlib import ExitStack
import hashlib
import json
import logging
from pathlib import Path
import os
import threading

from core.common import load_json, save_json
from .project_cache import get_cache_lock
from .project_lifecycle import INSTALLATION_OWNERSHIP_LOCK, ProjectConflict, iter_project_records
from .scrape_matcher import normalize_developer, parse_work_title
from .storage_migration import HigherVersionDataError, PROJECT_META_SCHEMA_VERSION, check_json_schema_version
from .work_identity import conflicting_ids, documented_title_key, observed_ids

_LOCK = threading.RLock()
_LOG = logging.getLogger(__name__)


def _path(root):
    path = Path(root, '_work_groups.json')
    if path.is_symlink():
        raise ValueError('作品归并记录指向外部文件')
    return path


def work_groups(root):
    data = load_json(_path(root), {'groups': {}})
    if not isinstance(data, dict):
        raise ValueError('作品归并记录损坏')
    check_json_schema_version(data, '_work_groups.json', 1)
    groups = data.get('groups')
    from .project import PROJECT_ID_RE

    if not isinstance(groups, dict) or any(
        not isinstance(ids, list) or len(ids) < 2 or ids[0] != primary
        or any(not isinstance(pid, str) or not PROJECT_ID_RE.fullmatch(pid) for pid in ids)
        for primary, ids in groups.items()
    ):
        raise ValueError('作品归并记录损坏')
    members = [os.path.normcase(pid) for ids in groups.values() for pid in ids]
    if len(members) != len(set(members)):
        raise ValueError('作品归并记录存在重复归属')
    return groups


def _read_groups(root):
    try:
        return work_groups(root)
    except (OSError, ValueError, HigherVersionDataError) as exc:
        raise ProjectConflict(f'无法读取作品归并记录，请检查项目备份：{exc}', 'work_group_unreadable') from exc


def annotate_grouped_projects(items, root, records):
    active = {record.id for record in records}
    by_id = {row['id']: row for row in items}
    for row in items:
        row['work_group_id'] = ''
    try:
        groups = _read_groups(root)
    except ProjectConflict as exc:
        _LOG.warning('%s', exc)
        return items
    for primary, group in groups.items():
        # Surface all remaining cards if their selected primary is in the recycle bin.
        if primary in active:
            for pid in group:
                if pid in by_id:
                    by_id[pid]['work_group_id'] = primary
    return items


def _titles(meta):
    names = [meta.get(key) for key in ('internal_title', 'original_title', 'name', 'title_zh')]
    return [name for name in names if isinstance(name, str) and name.strip()]


def _evidence(left, right):
    a, b = left.meta, right.meta
    if not a.get('engine') or a['engine'] != b.get('engine'):
        return ''
    ids = observed_ids(a)
    if any(ids.get(site, set()) & other for site, other in observed_ids(b).items()):
        return '商店编号有共同记录'
    fp = a.get('fingerprint') or ''
    if fp and ':dir:' not in fp and fp == b.get('fingerprint'):
        return '引擎指纹一致'
    if a['engine'] == 'renpy' and all(any(documented_title_key(n) for n in _titles(meta)) for meta in (a, b)):
        return '命中历史 Scarlet Law 中英文作品名'
    ta = {parse_work_title(name)['base'] for name in _titles(a)}
    tb = {parse_work_title(name)['base'] for name in _titles(b)}
    if any(len(key) >= 3 for key in ta & tb):
        return '作品名称一致，需人工核对'
    return ''


def _conflicts(selected, records, *, check_other_ids=True):
    metas = [rec.meta for rec in selected]
    for meta in metas:
        check_json_schema_version(meta, 'meta.json', PROJECT_META_SCHEMA_VERSION)
    reasons = []
    if reason := conflicting_ids(*metas):
        reasons.append(reason)
    if len({meta.get('engine') for meta in metas}) > 1:
        reasons.append('引擎不同')
    if len({dev for meta in metas if (dev := normalize_developer(meta.get('developer')))}) > 1:
        reasons.append('开发商或社团不同')
    versions = set()
    for meta in metas:
        names = _titles(meta)
        # A display suffix such as （renpy·2版） is separate from the title.
        title = next((parse_work_title(name) for name in names if not documented_title_key(name)), {})
        versions.add((title.get('sequel', ''), title.get('edition', '')))
    if len(versions) > 1:
        reasons.append('续作或版本类型不同')
    owned = {}
    for rec in selected:
        for path in rec.paths:
            if path in owned:
                reasons.append(f'安装路径同时归属 {owned[path]} 与 {rec.id}')
            owned[path] = rec.id
    for path, owner in owned.items():
        parent = os.path.dirname(path)
        if os.path.basename(path).lower() == 'game' and parent in owned and owned[parent] != owner:
            reasons.append(f'安装根目录与 game 子目录分别归属 {owned[parent]} 与 {owner}')
    selected_ids = {rec.id for rec in selected}
    ids = [observed_ids(meta) for meta in metas]
    for rec in records.values():
        if rec.id not in selected_ids:
            if rec.paths & owned.keys():
                reasons.append(f'安装路径也被项目 {rec.id} 使用')
            if check_other_ids and any(known.get(site, set()) & values
                                       for site, values in observed_ids(rec.meta).items() for known in ids):
                reasons.append(f'编号也出现在项目 {rec.id}，请先核对归属')
    return list(dict.fromkeys(reasons))


def _row(record):
    meta = record.meta
    installs = meta.get('installations') or [{'game_dir': meta.get('game_dir', '')}]
    return {'id': record.id, 'name': meta.get('title_zh') or meta.get('name') or record.id,
            'installations': [{'path': row['game_dir'], 'version': row.get('version', '')} for row in installs],
            'ids': {site: sorted(values) for site, values in observed_ids(meta).items()}}


def _plan(root, primary, sources):
    from .project import validate_project_id

    for pid in (primary, *sources):
        validate_project_id(pid, projects_dir=root)
    records = {rec.id: rec for rec in iter_project_records(root)}
    groups = _read_groups(root)
    if primary not in records:
        raise ProjectConflict('主卡已移除，请刷新后重试', 'project_missing')
    existing = [pid for pid in groups.get(primary, [primary]) if pid in records]
    used = {pid: owner for owner, members in groups.items() if owner in records for pid in members}
    selected_ids = list(dict.fromkeys([*existing, *sources]))
    if any(pid not in records for pid in sources):
        raise ProjectConflict('组内项目已移除，请先取消归并或恢复项目', 'project_missing')
    selected = [records[pid] for pid in selected_ids if pid in records]
    reasons = _conflicts(selected, records) if sources else []
    if any(used.get(pid, primary) != primary for pid in selected_ids):
        reasons.append('项目已关联到另一张主卡')
    candidates = []
    for pid, record in records.items():
        if pid in used or pid == primary:
            continue
        if evidence := _evidence(records[primary], record):
            candidates.append({**_row(record), 'evidence': evidence,
                               'conflicts': _conflicts([*selected, record], records, check_other_ids=False)
                               if pid not in selected_ids else []})
    if sources and any(pid not in existing and not _evidence(records[primary], records[pid]) for pid in sources):
        reasons.append('所选项目缺少同一作品的证据')
    token = hashlib.sha256(json.dumps([primary, selected_ids, [rec.meta for rec in selected], groups, reasons],
                                      sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {'primary': _row(records[primary]), 'members': [_row(records[pid]) for pid in existing if pid in records],
            'candidates': candidates, 'conflicts': reasons, 'token': token, 'selected_ids': selected_ids}, groups


def reconcile(root, primary, sources, *, action='preview', token=''):
    if action == 'preview':
        return _plan(root, primary, sources)[0]
    if action == 'unlink':
        from .project import validate_project_id
        validate_project_id(primary, projects_dir=root)
        with _LOCK:
            groups = _read_groups(root)
            if primary in groups:
                save_json(_path(root), {'schema_version': 1, 'groups': {pid: ids for pid, ids in groups.items() if pid != primary}})
        return {'linked': False}
    if action != 'apply' or not sources:
        raise ValueError('请选择需要归并的旧项目')

    # Recheck all ownership while preventing edits to any selected metadata.
    with _LOCK, ExitStack() as stack:
        locked_ids = set(_read_groups(root).get(primary, [primary])) | set(sources)
        for pid in sorted(locked_ids, key=str.casefold):
            stack.enter_context(get_cache_lock(pid))
        with INSTALLATION_OWNERSHIP_LOCK:
            preview, groups = _plan(root, primary, sources)
            if token != preview['token'] or preview['conflicts']:
                reason = '；'.join(preview['conflicts']) or '项目资料已变化，请重新核对'
                raise ProjectConflict(reason, 'work_group_conflict', conflicts=preview['conflicts'])
            previous = groups.get(primary)
            selected = preview['selected_ids']
            # Discard old references whose primary is gone when a member is reused.
            for owner, members in tuple(groups.items()):
                if owner != primary and set(members).intersection(selected):
                    remaining = [pid for pid in members if pid not in selected]
                    if len(remaining) >= 2 and remaining[0] == owner:
                        groups[owner] = remaining
                    else:
                        del groups[owner]
            groups[primary] = selected
            if previous != selected:
                save_json(_path(root), {'schema_version': 1, 'groups': groups})
    return {'linked': True, 'project_ids': preview['selected_ids']}
