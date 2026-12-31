"""Bounded scene reading on the active extraction snapshot and existing cache keys."""
import re
from itertools import chain, groupby
from pathlib import PurePosixPath
from typing import NamedTuple

from core.cache_store import compute_context_hash
from core.library.project_lifecycle import ProjectConflict

_MAP_FILE = re.compile(r'Map(\d+)\.json$', re.IGNORECASE)
_MAP_PAGE = re.compile(r'ev(\d+)_p(\d+)(?::\d+)?$')
_CHOICE_ID = re.compile(r':(\d+)#c(\d+)$')
_DIRECTORY_ENGINES = {'rpgmaker', 'renpy', 'tyrano', 'kirikiri'}


def _directory_label(scene, file, engine, index):
    label = str(scene.get('label') or '').strip()
    if not label or scene.get('label_explicit') is False:
        return None
    if scene.get('label_explicit') is True:
        return label
    # Legacy snapshots did not distinguish a parser fallback from a source label.
    if label == f'scene_{index}' or (engine == 'renpy' and label == 'pre_label'):
        return None
    if engine == 'renpy' and file.lower().endswith('.rpyc') and label == PurePosixPath(file).stem:
        return None
    if engine == 'kirikiri' and (scene.get('line') == 0 or label == f"line-{scene.get('line')}"):
        return None
    if label == 'start' and (engine == 'tyrano' or (engine == 'kirikiri' and scene.get('line') is None)):
        return None
    return label


def describe_scene(scene, index, engine=''):
    sid = str(scene.get('scene_id') or scene.get('id') or scene.get('label') or f'scene_{index}')
    file = str(scene.get('file') or '').replace(chr(92), '/')
    label = str(scene.get('label') or scene.get('name') or sid)
    summary = dict(index=index, id=sid, file=file, label=label, chapter=scene.get('chapter'))
    if engine in _DIRECTORY_ENGINES and not sid.startswith('UI:'):
        summary['directory_label'] = _directory_label(scene, file, engine, index)
    if engine == 'wolf' and scene.get('event_id') is not None:
        summary.update(event_id=scene['event_id'], event_name=scene.get('event_name'), page=scene.get('page'))
    elif map_file := _MAP_FILE.fullmatch(file.rsplit('/', 1)[-1]):
        page_match = (_MAP_PAGE.fullmatch(sid.rsplit('::', 1)[-1])
                      or _MAP_PAGE.fullmatch(str(scene.get('id') or '').rsplit('::', 1)[-1])
                      or _MAP_PAGE.fullmatch(label))
        if page_match:
            event_id, page = map(int, page_match.groups())
            summary.update(map_id=int(map_file[1]), event_id=event_id, page=page,
                           event_name=scene.get('event_name'))
    return summary


def actor_for(entry):
    label = entry.get('role') or entry.get('speaker') or '未标注'
    return entry.get('speaker_id') or '@role:' + label, label


def kind_for(entry):
    raw = entry.get('type', '')
    if raw == 'centered':
        return 'system'
    kind = entry.get('kind')
    if kind:
        return kind
    return {'menu_choice': 'choice', 'message': 'system', 'extend': 'narration'}.get(
        raw, raw if raw in ('dialogue', 'narration', 'choice', 'system') else
        'ui' if raw.startswith('ui_') else 'unlabeled')


def origin_for(entry):
    return entry.get('origin') or {'runtime': 'runtime', 'unity_txt': 'runtime', 'mtool': 'imported',
                                   'unity_mtool': 'imported'}.get(entry.get('type'), 'static')


def _reading_groups(entries, engine):
    group = None
    for i, entry in enumerate(entries):
        raw = entry.get('type') if isinstance(entry, dict) else None
        if raw in ('choice', 'menu_choice') and entry.get('choice_group') is not None:
            group = f"choice:{entry['choice_group']}"
        elif engine in ('rpgmaker', 'wolf') and raw == 'choice':
            choice = _CHOICE_ID.search(str(entry.get('id') or ''))
            command = entry.get('node')
            if command is None and choice:
                command = int(choice[1])
            group = f'choice:{command}' if command is not None else None
        elif engine == 'renpy' and raw == 'extend' and i:
            previous = entries[i - 1]
            if (isinstance(previous, dict) and (entry.get('branch') or '') == (previous.get('branch') or '')
                    and previous.get('branch_position') == entry.get('branch_position')
                    and origin_for(previous) == origin_for(entry)
                    and isinstance(previous.get('line'), int) and previous['line'] > 0
                    and previous['line'] + 1 == entry.get('line')
                    and previous.get('type') in ('dialogue', 'narration', 'extend')):
                group = group or f'continuation:{i - 1}'
            else:
                group = None
        else:
            group = None
        yield group


def _group_ids(entries, engine):
    groups = list(_reading_groups(entries, engine))
    for i in range(1, len(groups)):
        if groups[i] and groups[i].startswith('continuation:') and not groups[i - 1]:
            groups[i - 1] = groups[i]
    return groups


def attributed_entries(entries, engine):
    groups = _group_ids(entries, engine)
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        group = groups[index]
        attribution = entry
        if entry.get('type') == 'extend' and group and group.startswith('continuation:'):
            head = entries[int(group.split(':', 1)[1])]
            if head.get('type') == 'dialogue' and head.get('text'):
                attribution = head
        yield index, entry, group, attribution


def matching_scene_entries(entries, engine, *, role='', speaker_id='', kind='', origin=''):
    """Use the head's actor for a continuation, keeping the original context key."""
    for index, entry, group, attribution in attributed_entries(entries, engine):
        if role or speaker_id:
            actor_id, actor = actor_for(attribution)
            if (role and actor != role) or (speaker_id and actor_id != speaker_id):
                continue
        kind_entry = attribution if role or speaker_id else entry
        if (not kind or kind_for(kind_entry) == kind) and (not origin or origin_for(entry) == origin):
            yield index, entry, group


class Position(NamedTuple):
    index: int
    id: str
    group: str | None
    scene_index: int


def scene_matches(summary, q):
    return not q or any(q in str(summary.get(key) or '').lower() for key in ('id', 'file', 'label', 'event_name'))


def _adjacent_text(entries, index):
    if 0 <= index < len(entries) and isinstance(entries[index], dict):
        return str(entries[index].get('text') or '')
    return ''


def _prepare(summary, scene, positions, qa_map, engine):
    entries = scene.get('entries') or []
    prepared = []
    for index, pid, group, _ in positions:
        if index < 0:
            literal = scene['literal_choices'][-index - 1]
            prepared.append(dict(index=index, id=pid, display_group=group, speaker='', type='choice',
                                 kind='choice', origin='static', file=summary['file'],
                                 position=literal.get('position', literal.get('line', literal['node'])),
                                 src=literal['text'], dst='', prev_src='', next_src='', literal=True))
            continue
        entry = entries[index]
        src = entry['text']
        speaker = entry.get('role') or entry.get('speaker') or ''
        prev = _adjacent_text(entries, index - 1)
        following = _adjacent_text(entries, index + 1)
        context_hash = entry.get('legacy_context_hash') or compute_context_hash(
            src, speaker=entry.get('context_speaker', speaker),
            scene_id=entry.get('context_scene_id') or scene.get('context_scene_id', summary['id']),
            prev_src=entry.get('context_prev_src', prev), next_src=entry.get('context_next_src', following), engine=engine,
        )
        location = entry.get('position')
        if location is None:
            location = entry.get('node', entry.get('line') or entry.get('id'))
        prepared.append(dict(index=index, id=pid, display_group=group, speaker=speaker,
                             speaker_id=entry.get('speaker_id'), actor_filter=actor_for(entry)[0],
                             type=entry.get('type') or 'dialogue', kind=kind_for(entry), origin=origin_for(entry),
                             file=entry.get('file') or summary['file'], position=location,
                             sequence=entry.get('sequence', index + 1), branch=entry.get('branch', ''),
                             speaker_raw=entry.get('speaker_raw', ''), dialogue_text=entry.get('dialogue_text'),
                             src=src, prev_src=prev, next_src=following, context_hash=context_hash,
                             qa_detail=qa_map.get(src, '')))
        if entry.get('ocr_region'):
            prepared[-1]['ocr_region'] = entry['ocr_region']
    return prepared


def _hydrate(proj, prepared):
    translatable = [row for row in prepared if not row.get('literal')]
    if not translatable:
        return prepared
    globals_by_src = proj.get_cached_entries_page([row['src'] for row in translatable])
    overrides_by_hash = proj.get_context_entries_by_hashes([row['context_hash'] for row in translatable])
    for row in translatable:
        global_dst, global_locked = globals_by_src.get(row['src'], ('', False))
        override = overrides_by_hash.get(row['context_hash'])
        context_dst = override['dst'] if override else ''
        locked = bool(global_locked or (override and (override.get('status') == 'locked' or override.get('source') == 'manual')))
        row.update(dst=context_dst or global_dst, global_dst=global_dst, context_dst=context_dst,
                   locked=locked, has_context_override=bool(override))
    return prepared


def _context(proj, scenes, positions, qa_map, engine, *, include_scene=False):
    rows = []
    for index, group in groupby(positions, key=lambda pos: pos.scene_index):
        scene = scenes[index]
        summary = describe_scene(scene, index, engine)
        batch = _prepare(summary, scene, group, qa_map, engine)
        if include_scene:
            for row in batch:
                row['scene'] = summary
        rows.extend(batch)
    return _hydrate(proj, rows)


def _status_matches(row, status):
    if status == 'translated':
        return bool(row['dst'])
    if status == 'untranslated':
        return not row['dst']
    if status == 'locked':
        return row['locked']
    return True


def _windows(rows, size):
    """Keep small adjacent display groups together within the position budget."""
    if not size or not rows:
        return [rows]
    windows = []
    start = 0
    while start < len(rows):
        end = min(start + size, len(rows))
        if end < len(rows) and (group := rows[end].group):
            boundary = end
            while (boundary > start and rows[boundary - 1].group == group
                   and rows[boundary - 1].scene_index == rows[end].scene_index):
                boundary -= 1
            if boundary > start:
                end = boundary
        windows.append(rows[start:end])
        start = end
    return windows


def _positions(entries, engine, qa_map, scene_index, speaker_id, kind, origin, only_issues):
    for index, entry, group in matching_scene_entries(entries, engine, speaker_id=speaker_id, kind=kind, origin=origin):
        text = entry.get('text')
        if not text or (only_issues and not qa_map.get(text)):
            continue
        pid = str(entry.get('position_id') or entry.get('id') or f'{scene_index}:{index}')
        yield Position(index, pid, group, scene_index)


def _matches_query(row, q, status):
    return _status_matches(row, status) and (not q or any(q in row[key].lower() for key in ('src', 'dst', 'speaker')))


def _with_literal_choices(positions, literals, scene_index):
    # Negative indices identify display-only choices without renumbering historical positions.
    numeric = iter(enumerate(literals, 1))
    current = next(numeric, None)
    for position in chain(positions, [None]):
        while current and (position is None or current[1]['before'] <= position.index):
            number, item = current
            yield Position(-number, item['id'], f"choice:{item['node']}", scene_index)
            current = next(numeric, None)
        if position is not None:
            yield position


def nonempty_sources(proj, sources):
    keys = list(dict.fromkeys(sources))
    result = set()
    for start in range(0, len(keys), 1600):
        result.update(proj.get_nonempty_cached_keys(keys[start:start + 1600]))
    return result


def _matching_positions(proj, scenes, positions, qa_map, engine, q, status):
    # Global-only status filters need no dialogue, context hashes or translated strings.
    if not q and status in ('translated', 'untranslated', 'locked') and not proj.cache_store.context_count():
        def source(pos):
            return scenes[pos.scene_index]['entries'][pos.index]['text']

        keys = proj.get_locked_keys() if status == 'locked' else nonempty_sources(proj, map(source, positions))
        for pos in positions:
            if (source(pos) in keys) == (status != 'untranslated'):
                yield pos
        return
    for offset in range(0, len(positions), 800):
        batch = positions[offset:offset + 800]
        rows = _context(proj, scenes, batch, qa_map, engine)
        for position, row in zip(batch, rows):
            if _matches_query(row, q, status):
                yield position


def resolve_scene_index(scenes, index, scene_id, position_id=''):
    if not scene_id:
        return index
    if (index is not None and 0 <= index < len(scenes) and isinstance(scenes[index], dict)
            and describe_scene(scenes[index], index)['id'] == scene_id):
        return index
    matches = [i for i, scene in enumerate(scenes) if isinstance(scene, dict)
               and describe_scene(scene, i)['id'] == scene_id]
    if len(matches) > 1 and position_id:
        matches = [i for i in matches if any(
            isinstance(row, dict) and str(row.get('position_id') or row.get('id') or '') == position_id
            for row in scenes[i].get('entries') or []
        )]
    if len(matches) > 1:
        raise ProjectConflict('场景编号重复，请重新选择场景', 'ambiguous_scene')
    return matches[0] if matches else -1


def read_scene_entries(proj, scenes, qa_map, scene_index, *, q='', only_issues=False, speaker_id='', kind='',
                       origin='', status='', scene_id='', size=None, page=1, position_id='', entry_index=None,
                       actor_scenes=False, scene_search='', reading=False):
    engine = proj.meta.get('engine') or ''
    across_scenes = bool(actor_scenes and speaker_id)
    if across_scenes:
        size = size or 50
        search = scene_search.strip().lower()
        indexes = (i for i, scene in enumerate(scenes) if isinstance(scene, dict)
                   and (not search or scene_matches(describe_scene(scene, i, engine), search)))
        summary = None
    else:
        scene_index = resolve_scene_index(scenes, scene_index, scene_id, position_id)
        if not 0 <= scene_index < len(scenes) or not isinstance(scenes[scene_index], dict):
            raise ValueError('场景已变更，请重新选择')
        scene = scenes[scene_index]
        summary = describe_scene(scene, scene_index, engine)
        summary['total'] = sum(isinstance(entry, dict) for entry in scene.get('entries') or [])
        indexes = [scene_index]
    positions = []
    for index in indexes:
        entries = scenes[index].get('entries') or []
        rows = _positions(entries, engine, qa_map, index, speaker_id, kind, origin, only_issues)
        literals = scenes[index].get('literal_choices')
        if (reading and literals and not (speaker_id or status or only_issues)
                and kind in ('', 'choice') and origin in ('', 'static')):
            rows = _with_literal_choices(rows, literals, index)
        positions.extend(rows)
    q = q.strip().lower()
    if q or status:
        positions = list(_matching_positions(proj, scenes, positions, qa_map, engine, q, status))
    windows = _windows(positions, size)
    located = None
    if position_id or entry_index is not None:
        for number, window in enumerate(windows, 1):
            located = next((p for p in window if p.id == position_id or (not position_id and p.index == entry_index)), None)
            if located:
                page = number
                break
    page = min(max(1, page), len(windows))
    items = _context(proj, scenes, windows[page - 1], qa_map, engine, include_scene=across_scenes)
    return dict(scene=summary, items=items, total=len(positions), page=page, pages=len(windows),
                located_index=located.index if located else None)
