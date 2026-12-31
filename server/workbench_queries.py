"""工作台词典检索与场景上下文校对按需查询服务（mtime 有界缓存 + SQLite 索引分页，零全表 load_cache）。"""
import os
import threading

from core.common import load_json
from core.library.project_lifecycle import ProjectConflict
from core.library.quality_files import read_qa_report, read_quality_map
from server.workbench_scenes import (
    actor_for as _actor, attributed_entries, describe_scene, matching_scene_entries,
    nonempty_sources, read_scene_entries, resolve_scene_index, scene_matches,
)

_CACHE_LOCK = threading.Lock()
_EXTRACTED_CACHE: dict[str, tuple[tuple[tuple[int, int], tuple[int, int]], list, tuple[str, ...], dict[str, frozenset[str]], tuple[str, ...]]] = {}
_EXTRACTED_CACHE_MAX = 16
_AUX_MAP_CACHE: dict[str, tuple[tuple[int, int], dict]] = {}
_AUX_CACHE_MAX = 48


def _stat_sig(path: str) -> tuple[int, int]:
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def _norm_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _ui_scenes(file, asset, lines):
    page_size = 100
    prefix = f'UI:{file}:{asset or ""}:'
    if lines[0].get('type') == 'wolf_dat':
        # Before database repeats were visible, overrides used the neighbours and
        # 100-row page of the first occurrence. Preserve that projection for hashing.
        original = []
        for row in lines:
            source = row.get('source')
            if isinstance(source, dict) and source.get('duplicate') and 'offset' in source:
                row['context_scene_id'] = f"{prefix}offset:{source['offset']}"
            else:
                original.append(row)
        if len(original) < len(lines):
            for start in range(0, len(original), page_size):
                page = original[start:start + page_size]
                for index, row in enumerate(page):
                    row.update(context_scene_id=f'{prefix}{start}',
                               context_prev_src=page[index - 1]['text'] if index else '',
                               context_next_src=page[index + 1]['text'] if index + 1 < len(page) else '')
    for offset in range(0, len(lines), page_size):
        yield dict(file=file, label=f'{asset or "界面"} · {offset + 1}', scene_id=f'{prefix}{offset}',
                   entries=lines[offset:offset + page_size])


def _load_extracted_bundle(proj) -> tuple[list, tuple[str, ...], dict[str, frozenset[str]], tuple[str, ...]]:
    if hasattr(proj, '_bind_extraction_files'):
        proj._bind_extraction_files(proj.meta)
    ctx_sig = _stat_sig(proj.contexts_path)
    ui_sig = _stat_sig(proj.ui_path)
    sig = (ctx_sig, ui_sig)
    key = _norm_key(proj.contexts_path)
    with _CACHE_LOCK:
        hit = _EXTRACTED_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1], hit[2], hit[3], hit[4]
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    scenes = dc.get("scenes") if isinstance(dc, dict) and isinstance(dc.get("scenes"), list) else []
    sources = {}
    file_sets: dict[str, set[str]] = {}
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        fn = str(sc.get("file") or "").strip()
        bucket = file_sets.setdefault(fn, set()) if fn else None
        for e in sc.get("entries") or []:
            if isinstance(e, dict) and 'text' in e:
                sources.setdefault(e['text'], None)
                if bucket is not None and e['text']:
                    bucket.add(str(e['text']))
    groups = {}
    for it in (ui.get("items") if isinstance(ui, dict) else []) or []:
        if not isinstance(it, dict) or 'text' not in it:
            continue
        sources.setdefault(it['text'], None)
        if not it['text']:
            continue
        fn = str(it.get("file") or "").strip()
        if fn:
            file_sets.setdefault(fn, set()).add(str(it['text']))
        row = it if it.get('kind') else {**it, 'scene_label': it.get('scene_label') or '界面'}
        groups.setdefault((fn or 'UI', row.get('asset')), []).append(row)
    scenes = list(scenes)
    for (file, asset), lines in groups.items():
        scenes.extend(_ui_scenes(file, asset, lines))
    file_index = {k: frozenset(v) for k, v in file_sets.items()}
    files = tuple(sorted(file_index.keys()))
    srcs = tuple(sources)
    with _CACHE_LOCK:
        if key not in _EXTRACTED_CACHE and len(_EXTRACTED_CACHE) >= _EXTRACTED_CACHE_MAX:
            _EXTRACTED_CACHE.pop(next(iter(_EXTRACTED_CACHE)), None)
        _EXTRACTED_CACHE[key] = (sig, scenes, srcs, file_index, files)
    return scenes, srcs, file_index, files


def _load_cached_json_dict(path: str) -> dict:
    sig = _stat_sig(path)
    if sig == (0, 0):
        return {}
    key = _norm_key(path)
    with _CACHE_LOCK:
        hit = _AUX_MAP_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    data = read_quality_map(path)
    with _CACHE_LOCK:
        if key not in _AUX_MAP_CACHE and len(_AUX_MAP_CACHE) >= _AUX_CACHE_MAX:
            _AUX_MAP_CACHE.pop(next(iter(_AUX_MAP_CACHE)), None)
        _AUX_MAP_CACHE[key] = (sig, data)
    return data


def _load_cached_qa_map(qa_path: str) -> dict[str, str]:
    sig = _stat_sig(qa_path)
    if sig == (0, 0):
        return {}
    key = f"qa::{_norm_key(qa_path)}"
    with _CACHE_LOCK:
        hit = _AUX_MAP_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    issues = read_qa_report(qa_path).get("issues", [])
    qa_map = {
        x["src"]: str(x.get("detail") or "") for x in issues
    }
    with _CACHE_LOCK:
        if key not in _AUX_MAP_CACHE and len(_AUX_MAP_CACHE) >= _AUX_CACHE_MAX:
            _AUX_MAP_CACHE.pop(next(iter(_AUX_MAP_CACHE)), None)
        _AUX_MAP_CACHE[key] = (sig, qa_map)
    return qa_map


def _speaker_options(actors):
    return sorted(actors.values(), key=lambda x: (x['label'].casefold(), x['id']))


def _count_actor(actors, actor_id, label):
    actors.setdefault(actor_id, dict(id=actor_id, label=label, count=0))['count'] += 1


def search_entries(proj, q, flt, page, size, file_filter="", role="", kind="", scene="", speaker_id="",
                   positions=False, update_status=""):
    """分页检索项目词典条目（按需访问 SQLite 索引与当前分页行，不加载整表译文）。"""
    scenes, srcs, file_index, files = _load_extracted_bundle(proj)
    gf = _load_cached_json_dict(proj.google_path)
    fl = _load_cached_json_dict(proj.failed_path)
    qa_map = _load_cached_qa_map(proj.qa_path)
    ql = str(q or "").strip().lower()
    ff = str(file_filter or "").strip()

    if ff:
        fset = file_index.get(ff, frozenset())
        base_srcs = [s for s in srcs if s in fset]
    else:
        base_srcs = srcs

    locations = {}
    matches = []
    roles = set()
    actors = {}
    for scene_index, group in enumerate(scenes):
        if not isinstance(group, dict):
            continue
        for entry_index, row in enumerate(group.get('entries') or []):
            if not isinstance(row, dict):
                continue
            actor_id, actor = _actor(row)
            roles.add(actor)
            _count_actor(actors, actor_id, actor)
            if (speaker_id and actor_id != speaker_id) or (role and actor != role):
                continue
            if kind == 'gap' and not row.get('gap'):
                continue
            if update_status and row.get('update_status') != update_status:
                continue
            row_kind = row.get('kind') or 'unlabeled'
            if kind and kind not in ('gap', row_kind) and not (kind == 'ui' and row_kind == 'unlabeled' and str(row.get('type')).startswith('ui_')):
                continue
            if ff and (row.get('file') or group.get('file')) != ff:
                continue
            label = row.get('scene_label') or group.get('label') or ''
            if scene and scene.casefold() not in label.casefold():
                continue
            if positions and row.get('text'):
                matches.append((scene_index, entry_index, row, label))
            if row.get('text') not in locations:
                locations[row.get('text')] = {**row, 'scene_label': label}
    if role or kind or scene or speaker_id or update_status:
        base_srcs = [s for s in base_srcs if s in locations]
    if flt == "google":
        cands = [s for s in base_srcs if s in gf]
    elif flt == "failed":
        cands = [s for s in base_srcs if s in fl]
    elif flt == "qa":
        cands = [s for s in base_srcs if s in qa_map]
    elif flt == "locked":
        locked_set = proj.get_locked_keys() if hasattr(proj, "get_locked_keys") else set()
        cands = [s for s in base_srcs if s in locked_set]
    elif flt == "translated":
        nonempty = proj.get_nonempty_cached_keys()
        cands = [s for s in base_srcs if s in nonempty]
    elif flt == "untranslated":
        nonempty = proj.get_nonempty_cached_keys()
        cands = [s for s in base_srcs if s not in nonempty]
    else:
        cands = list(base_srcs)

    if ql and cands:
        dst_hits = proj.find_cached_dst_matches(ql)
        cands = [s for s in cands if ql in s.lower() or s in dst_hits]

    total = len(cands)
    start = max(0, (page - 1) * size)
    if positions:
        keys = set(cands)
        matches = [match for match in matches if match[2]['text'] in keys]
        total = len(matches)
        selected = [(row['text'], {**row, 'scene_label': label, 'scene_index': sc, 'entry_index': idx,
                                  'position_id': row.get('position_id') or row.get('id') or f'{sc}:{idx}',
                                  'scene_id': describe_scene(scenes[sc], sc)['id']})
                    for sc, idx, row, label in matches[start:start + size]]
    else:
        selected = [(src, locations.get(src, {})) for src in cands[start:start + size]]
    page_rows = proj.get_cached_entries_page([src for src, _ in selected]) if selected else {}

    items = []
    for s, row in selected:
        d, is_locked = page_rows.get(s, ("", False))
        tag = "failed" if s in fl else ("qa" if s in qa_map else ("google" if s in gf else ("ok" if d else "todo")))
        note = str(fl.get(s) or qa_map.get(s) or "")
        details = {key: row.get(key) for key in ('file', 'kind', 'scene_label', 'speaker_id', 'origin', 'position')}
        details['update_status'] = row.get('update_status', '')
        if row.get('previous_src'):
            details.update(previous_src=row['previous_src'], previous_dst=row.get('previous_dst', ''))
        if positions:
            details.update({key: row[key] for key in ('scene_index', 'entry_index', 'position_id', 'scene_id')})
        if details['position'] is None:
            details['position'] = row.get('line') or row.get('id')
        if row.get('dialogue_text'):
            details['dialogue_text'] = row['dialogue_text']
        if row.get('ocr_region'):
            details['ocr_region'] = row['ocr_region']
        items.append({**details, "speaker": row.get('role') or row.get('speaker'), "src": s, "dst": d, "tag": tag, "note": note, "locked": is_locked})
    return {"total": total, "page": page, "size": size, "items": items, "roles": sorted(roles),
            "speakers": _speaker_options(actors), "files": list(files)}


def scene_snapshot(proj, installation):
    with proj.write_scope():
        meta = proj.meta
        if installation and installation != proj.active_installation_id(meta):
            raise ProjectConflict('当前安装版本已切换，请刷新场景', 'installation_changed')
        return _load_extracted_bundle(proj)[0]


def list_project_scenes(proj, q='', page=1, size=100, role='', speaker_id='', *,
                        kind='', origin='', locate_scene='', locate_index=None, locate_position='', snapshot=None) -> dict:
    """汇总项目剧情场景目录（仅查询非空主键集合，无需加载全部译文字符串）。"""
    scenes = snapshot if snapshot is not None else _load_extracted_bundle(proj)[0]
    qa_map = _load_cached_qa_map(proj.qa_path)
    ql = str(q or "").strip().lower()
    engine = proj.meta.get('engine') or ''

    roles = {}
    actors = {}
    matched_scenes = []
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        raw_entries = sc.get('entries') or []
        entries = [entry for entry in raw_entries if isinstance(entry, dict)]
        attributed = (row for _, _, _, row in attributed_entries(raw_entries, engine)) if engine == 'renpy' else entries
        for entry in attributed:
            actor_id, actor = _actor(entry)
            roles[actor] = roles.get(actor, 0) + 1
            _count_actor(actors, actor_id, actor)
        summary = describe_scene(sc, idx, engine)
        if not scene_matches(summary, ql):
            continue
        literals = sc.get('literal_choices') or []
        if role or speaker_id or kind not in ('', 'choice') or origin not in ('', 'static'):
            literals = []
        if role or speaker_id or kind or origin:
            entries = [entry for _, entry, _ in matching_scene_entries(
                raw_entries, engine, role=role, speaker_id=speaker_id, kind=kind, origin=origin,
            )]
            if not entries and not literals:
                continue
        summary['total'] = len(entries) + len(literals)
        matched_scenes.append((summary, entries))
    located = resolve_scene_index(scenes, locate_index, locate_scene, locate_position)
    if located is not None:
        for i, (summary, _) in enumerate(matched_scenes):
            if summary['index'] == located:
                page = i // size + 1
                break
    start = max(0, (page - 1) * size)
    visible = matched_scenes[start:start + size]
    needed_srcs = [e['text'] for _, entries in visible for e in entries if e.get('text')]
    nonempty = nonempty_sources(proj, needed_srcs)
    items = [dict(summary, translated=sum(e.get('text') in nonempty for e in entries),
                  qa_count=sum(e.get('text') in qa_map for e in entries)) for summary, entries in visible]
    return {"total": len(matched_scenes), "page": page, "size": size, "roles": roles,
            "speakers": _speaker_options(actors), "scenes": items, "located_index": located}


def get_scene_entries(proj, scene_index, q='', only_issues=False, *, snapshot=None, **options):
    scenes = snapshot if snapshot is not None else _load_extracted_bundle(proj)[0]
    return read_scene_entries(proj, scenes, _load_cached_qa_map(proj.qa_path), scene_index,
                              q=q, only_issues=only_issues, **options)
