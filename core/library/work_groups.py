"""Reconcile duplicate library cards without moving their installation data."""
from contextlib import ExitStack
import hashlib
import json
import logging
from pathlib import Path
import os
import threading

from core.common import save_json
from .project_cache import get_cache_lock
from .project_lifecycle import INSTALLATION_OWNERSHIP_LOCK, ProjectConflict, iter_project_records, read_project_record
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


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('作品归并记录存在重复字段')
    return result


def _registry(root):
    from .project import PROJECT_ID_RE

    try:
        with _path(root).open(encoding='utf-8-sig') as stream:
            data = json.load(stream, object_pairs_hook=_unique_keys)
    except FileNotFoundError:
        return {'schema_version': 1, 'groups': {}}
    if not isinstance(data, dict):
        raise ValueError('作品归并记录损坏')
    check_json_schema_version(data, '_work_groups.json', 1)
    version = data.get('schema_version', data.get('format_version', 0))
    if type(version) not in (int, str) or str(version) not in ('0', '1'):
        raise ValueError('作品归并记录版本无效')
    groups = data.get('groups')
    if not isinstance(groups, dict) or any(
        not isinstance(ids, list) or len(ids) < 2 or ids[0] != primary
        or any(not isinstance(pid, str) or not PROJECT_ID_RE.fullmatch(pid) for pid in ids)
        for primary, ids in groups.items()
    ):
        raise ValueError('作品归并记录损坏')
    members = [os.path.normcase(pid) for ids in groups.values() for pid in ids]
    if len(members) != len(set(members)):
        raise ValueError('作品归并记录存在重复归属')
    return data


def work_groups(root):
    return _registry(root)['groups']


def _read_registry(root):
    try:
        return _registry(root)
    except (OSError, ValueError, HigherVersionDataError, OverflowError, RecursionError) as exc:
        raise ProjectConflict(f'无法读取作品归并记录，请检查项目备份：{exc}', 'work_group_unreadable') from exc


def plan_group_removal(root, project_id, *, check_path):
    """Caller holds INSTALLATION_OWNERSHIP_LOCK through the checked replacement."""
    path = check_path(Path(root, '_work_groups.json'))
    try:
        original = path.lstat()
    except FileNotFoundError:
        return None
    data = _read_registry(root)
    groups = data['groups']
    target = os.path.normcase(project_id)
    for primary, members in groups.items():
        remaining = [pid for pid in members if os.path.normcase(pid) != target]
        if len(remaining) == len(members):
            continue
        # A new primary requires a user's choice. Keep the order of other members.
        if len(remaining) < 2 or remaining[0] != primary:
            del groups[primary]
        else:
            groups[primary] = remaining
        return path, data, original
    return None


def annotate_grouped_projects(items, root, records):
    active = {record.id: record for record in records}
    by_id = {row['id']: row for row in items}
    for row in items:
        row['work_group_id'] = ''
        row.pop('work_group_warning', None)
        row.pop('work_group_owner_id', None)
    try:
        groups = _read_registry(root)['groups']
    except ProjectConflict as exc:
        _LOG.warning('%s', exc)
        for row in items:
            row['work_group_warning'] = str(exc)
        return items
    for primary, group in groups.items():
        if not by_id.keys() & set(group):
            continue
        reasons = _group_conflicts(root, group, active)
        for pid in group:
            if pid not in by_id:
                continue
            if reasons:
                by_id[pid]['work_group_warning'] = '；'.join(reasons)
                by_id[pid]['work_group_owner_id'] = primary
            elif primary in active:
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
        if not rec.paths:
            reasons.append(f'项目 {rec.id} 缺少安装路径')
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


def _group_conflicts(root, group, records):
    """Recheck persisted links without editing the registry or opening project caches."""
    try:
        for pid in group:
            if pid not in records:
                record = read_project_record(pid, root)
                if not record or not record.meta.get('trashed_at'):
                    return [f'组内项目 {pid} 缺失或无法核对']
        if group[0] not in records:
            return []  # A trashed primary temporarily releases the visible cards.
        selected = [records[pid] for pid in group if pid in records]
        reasons = _conflicts(selected, records)
        if any(not _evidence(selected[0], rec) for rec in selected[1:]):
            reasons.append('组内项目缺少同一作品的证据')
        return reasons
    except (OSError, ValueError, TypeError, AttributeError, HigherVersionDataError) as exc:
        _LOG.warning('无法核对归并项目 %s：%s', group[0], exc)
        return ['组内项目资料无法核对，请检查项目备份']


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
    registry = _read_registry(root)
    groups = registry['groups']
    if primary not in records:
        raise ProjectConflict('主卡已移除，请刷新后重试', 'project_missing')
    existing = [pid for pid in groups.get(primary, [primary]) if pid in records]
    used = {pid: owner for owner, members in groups.items() if owner in records for pid in members}
    selected_ids = list(dict.fromkeys([*existing, *sources]))
    if any(pid not in records for pid in sources):
        raise ProjectConflict('组内项目已移除，请先取消归并或恢复项目', 'project_missing')
    selected = [records[pid] for pid in selected_ids if pid in records]
    proposed = list(dict.fromkeys([*groups.get(primary, [primary]), *sources]))
    reasons = _group_conflicts(root, proposed, records) if len(proposed) > 1 else []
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
    token = hashlib.sha256(json.dumps([primary, selected_ids, [rec.meta for rec in selected], groups, reasons],
                                      sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {'primary': _row(records[primary]), 'members': [_row(records[pid]) for pid in existing],
            'candidates': candidates, 'conflicts': reasons, 'token': token, 'selected_ids': selected_ids}, registry


def reconcile(root, primary, sources, *, action='preview', token=''):
    if action == 'preview':
        return _plan(root, primary, sources)[0]
    if action == 'unlink':
        from .project import validate_project_id
        validate_project_id(primary, projects_dir=root)
        with INSTALLATION_OWNERSHIP_LOCK:
            registry = _read_registry(root)
            if registry['groups'].pop(primary, None) is not None:
                save_json(_path(root), registry)
        return {'linked': False}
    if action != 'apply' or not sources:
        raise ValueError('请选择需要归并的旧项目')

    # Recheck all ownership while preventing edits to any selected metadata.
    with _LOCK, ExitStack() as stack:
        locked_ids = set(_read_registry(root)['groups'].get(primary, [primary])) | set(sources)
        for pid in sorted(locked_ids, key=str.casefold):
            stack.enter_context(get_cache_lock(pid))
        with INSTALLATION_OWNERSHIP_LOCK:
            preview, registry = _plan(root, primary, sources)
            groups = registry['groups']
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
            # A temporary move to trash must survive adding another installation.
            groups[primary] = list(dict.fromkeys([*(previous or []), *selected]))
            if previous != groups[primary]:
                save_json(_path(root), registry)
    return {'linked': True, 'project_ids': preview['selected_ids']}
