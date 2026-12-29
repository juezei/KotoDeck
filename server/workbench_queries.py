"""工作台词典检索与场景上下文校对按需查询服务（mtime 有界缓存 + SQLite 索引分页，零全表 load_cache）。"""
import os
import threading

from core.cache_store import compute_context_hash
from core.common import load_json, unique_source_texts
from core.library.quality_files import read_qa_report, read_quality_map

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
    srcs = tuple(unique_source_texts(dc, ui))
    file_sets: dict[str, set[str]] = {}
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        fn = str(sc.get("file") or "").strip()
        if not fn:
            continue
        bucket = file_sets.setdefault(fn, set())
        for e in sc.get("entries") or []:
            if isinstance(e, dict) and e.get("text"):
                bucket.add(str(e["text"]))
    groups = {}
    for it in (ui.get("items") if isinstance(ui, dict) else []) or []:
        if isinstance(it, dict) and it.get("text"):
            fn = str(it.get("file") or "").strip()
            if fn:
                file_sets.setdefault(fn, set()).add(str(it["text"]))
            row = it if it.get('kind') else {**it, 'scene_label': it.get('scene_label') or '界面'}
            groups.setdefault((fn or 'UI', row.get('asset')), []).append(row)
    scenes = list(scenes)
    for (file, asset), lines in groups.items():
        for offset in range(0, len(lines), 100):
            scenes.append(dict(file=file, label=f'{asset or "界面"} · {offset + 1}', scene_id=f'UI:{file}:{asset or ""}:{offset}',
                               entries=lines[offset:offset + 100]))
    file_index = {k: frozenset(v) for k, v in file_sets.items()}
    files = tuple(sorted(file_index.keys()))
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


def _actor(row):
    label = row.get('role') or row.get('speaker') or '未标注'
    return row.get('speaker_id') or '@role:' + label, label


def _speaker_options(actors):
    return sorted(actors.values(), key=lambda x: (x['label'].casefold(), x['id']))


def _count_actor(actors, actor_id, label):
    actors.setdefault(actor_id, dict(id=actor_id, label=label, count=0))['count'] += 1


def search_entries(proj, q, flt, page, size, file_filter="", role="", kind="", scene="", speaker_id="", positions=False):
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
        for entry_index, row in enumerate(group.get('entries', [])):
            actor_id, actor = _actor(row)
            roles.add(actor)
            _count_actor(actors, actor_id, actor)
            if (speaker_id and actor_id != speaker_id) or (role and actor != role):
                continue
            if kind == 'gap' and not row.get('gap'):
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
    if role or kind or scene or speaker_id:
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
                                  'position_id': row.get('position_id') or f'{sc}:{idx}'})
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
        if positions:
            details.update({key: row[key] for key in ('scene_index', 'entry_index', 'position_id')})
        details['position'] = details['position'] or row.get('line') or row.get('id')
        if row.get('dialogue_text'):
            details['dialogue_text'] = row['dialogue_text']
        items.append({**details, "speaker": row.get('role') or row.get('speaker'), "src": s, "dst": d, "tag": tag, "note": note, "locked": is_locked})
    return {"total": total, "page": page, "size": size, "items": items, "roles": sorted(roles),
            "speakers": _speaker_options(actors), "files": list(files)}


def list_project_scenes(proj, q: str = "", page: int = 1, size: int = 100, role: str = "", speaker_id: str = "") -> dict:
    """汇总项目剧情场景目录（仅查询非空主键集合，无需加载全部译文字符串）。"""
    scenes, _, _, _ = _load_extracted_bundle(proj)
    qa_map = _load_cached_qa_map(proj.qa_path)
    ql = str(q or "").strip().lower()

    roles = {}
    actors = {}
    matched_scenes: list[tuple[int, str, str, str, list]] = []
    needed_srcs: list[str] = []
    for idx, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        entries = sc.get("entries") or []
        for entry in entries:
            actor_id, actor = _actor(entry)
            roles[actor] = roles.get(actor, 0) + 1
            _count_actor(actors, actor_id, actor)
        if role or speaker_id:
            entries = [e for e in entries if (not role or _actor(e)[1] == role) and (not speaker_id or _actor(e)[0] == speaker_id)]
            if not entries:
                continue
        sid = str(sc.get("scene_id") or sc.get("id") or sc.get("label") or f"scene_{idx}")
        fname = str(sc.get("file") or "")
        label = str(sc.get("label") or sc.get("name") or sid)
        if ql and ql not in sid.lower() and ql not in fname.lower() and ql not in label.lower():
            continue
        matched_scenes.append((idx, sid, fname, label, entries))
    start = max(0, (page - 1) * size)
    for _, _, _, _, entries in matched_scenes[start:start + size]:
        needed_srcs.extend(e['text'] for e in entries if e.get('text'))

    nonempty = proj.get_nonempty_cached_keys(needed_srcs) if needed_srcs else set()
    items = []
    for idx, sid, fname, label, entries in matched_scenes[start:start + size]:
        translated = 0
        qa_cnt = 0
        for e in entries:
            txt = e.get("text", "") if isinstance(e, dict) else ""
            if txt in nonempty:
                translated += 1
            if txt in qa_map:
                qa_cnt += 1
        items.append({
            "index": idx,
            "id": sid,
            "file": fname,
            "label": label,
            "chapter": scenes[idx].get('chapter'),
            "total": len(entries),
            "translated": translated,
            "qa_count": qa_cnt,
        })
    return {"total": len(matched_scenes), "page": page, "size": size, "roles": roles,
            "speakers": _speaker_options(actors), "scenes": items}


def get_scene_entries(proj, scene_index: int, q: str = "", only_issues: bool = False) -> dict:
    """按剧情顺序返回单场景上下文校对行（仅按需查询本场景原文与上下文哈希，无 5000 条截断）。"""
    scenes, _, _, _ = _load_extracted_bundle(proj)
    if not isinstance(scenes, list) or scene_index < 0 or scene_index >= len(scenes):
        raise ValueError(f"场景索引越界：{scene_index}")

    sc = scenes[scene_index]
    entries = sc.get("entries") or []
    sid = str(sc.get("scene_id") or sc.get("id") or sc.get("label") or f"scene_{scene_index}")
    fname = str(sc.get("file") or "")
    label = str(sc.get("label") or sc.get("name") or sid)
    engine = str(proj.meta.get("engine") or "")
    qa_map = _load_cached_qa_map(proj.qa_path)
    ql = str(q or "").strip().lower()

    prepared = []
    scene_srcs: list[str] = []
    scene_hashes: list[str] = []
    n = len(entries)
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            continue
        src = str(e.get("text") or "")
        if not src:
            continue
        qa_detail = qa_map.get(src, "")
        if only_issues and not qa_detail:
            continue
        speaker = str(e.get("role") or e.get("speaker") or "")
        etype = str(e.get("type") or "dialogue")
        prev_src = str(entries[i - 1].get("text") or "") if i > 0 and isinstance(entries[i - 1], dict) else ""
        next_src = str(entries[i + 1].get("text") or "") if i + 1 < n and isinstance(entries[i + 1], dict) else ""
        chash = compute_context_hash(
            src,
            speaker=e.get('context_speaker', speaker),
            scene_id=sc.get('context_scene_id', sid),
            prev_src=e.get('context_prev_src', prev_src),
            next_src=e.get('context_next_src', next_src),
            engine=engine,
        )
        prepared.append((i, e, src, speaker, etype, prev_src, next_src, chash, qa_detail))
        scene_srcs.append(src)
        scene_hashes.append(chash)

    global_rows = proj.get_cached_entries_page(scene_srcs) if scene_srcs else {}
    ctx_by_hash = proj.get_context_entries_by_hashes(scene_hashes) if scene_hashes else {}

    rows = []
    for i, e, src, speaker, etype, prev_src, next_src, chash, qa_detail in prepared:
        global_dst, glb_locked = global_rows.get(src, ("", False))
        ctx_row = ctx_by_hash.get(chash)
        context_dst = ctx_row["dst"] if ctx_row else ""
        effective_dst = context_dst or global_dst
        if ql and ql not in src.lower() and ql not in effective_dst.lower() and ql not in speaker.lower():
            continue
        is_locked = bool(
            (ctx_row and (ctx_row.get("status") == "locked" or ctx_row.get("source") == "manual"))
            or glb_locked
        )
        rows.append({
            "index": i,
            "id": str(e.get("position_id") or e.get("id") or f"{scene_index}:{i}"),
            "speaker": speaker,
            "speaker_id": e.get('speaker_id'), "actor_filter": _actor(e)[0],
            "type": etype, "kind": e.get("kind", "unlabeled"), "origin": e.get('origin'),
            "file": e.get('file') or fname,
            "position": e.get('position') or e.get('line') or e.get('id'),
            "sequence": e.get('sequence', i + 1),
            "branch": e.get('branch', ''),
            "speaker_raw": e.get('speaker_raw', ''),
            "dialogue_text": e.get('dialogue_text'),
            "src": src,
            "prev_src": prev_src,
            "next_src": next_src,
            "dst": effective_dst,
            "global_dst": global_dst,
            "context_dst": context_dst,
            "context_hash": chash,
            "has_context_override": bool(ctx_row),
            "locked": is_locked,
            "qa_detail": qa_detail,
        })

    return {
        "scene": {
            "index": scene_index,
            "id": sid,
            "file": fname,
            "label": label,
            "total": len(entries),
        },
        "items": rows,
    }
