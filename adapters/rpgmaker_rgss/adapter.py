"""RPG Maker XP / VX / VX Ace（RGSS1/2/3）适配器：支持未加密 Data/* 及 Game.rgss3a/rgss2a/rgssad 只读解包提取。"""
from __future__ import annotations

import os
import re

from core.library.character_cards import merge_cast
from adapters.base import EngineAdapter, is_resource_path
from adapters.rpgmaker_rgss.dialogue import EventCast, choice_labels, discard_mojibake, mark_chinese
from adapters.rpgmaker_rgss.marshal_reader import RubyObject, load_ruby_marshal, to_text
from adapters.rpgmaker_rgss.rgss_archive import find_rgss_archive, read_rgss_data_files
from core.common import iter_source_texts, load_json, save_json, validate

_EXT_PRIORITY = (".rvdata2", ".rvdata", ".rxdata")


def _meaningful(s: str) -> bool:
    if not isinstance(s, str) or is_resource_path(s):
        return False
    t = re.sub(r"\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^]", "", s).strip()
    return bool(t) and not re.fullmatch(r"[\d\s\W_]+", t)


def _detect_rgss_ext(game_dir: str) -> str:
    data_dir = os.path.join(game_dir, "Data")
    if not os.path.isdir(data_dir):
        return ""
    for ext in _EXT_PRIORITY:
        if os.path.isfile(os.path.join(data_dir, f"System{ext}")):
            return ext
    return ""


def _infer_ext_from_names(names) -> str:
    low_set = {n.lower() for n in names}
    for ext in _EXT_PRIORITY:
        if f"system{ext}" in low_set:
            return ext
    for ext in _EXT_PRIORITY:
        if any(n.endswith(ext) for n in low_set):
            return ext
    return ""


def _load_data_file(path: str):
    with open(path, "rb") as f:
        return load_ruby_marshal(f.read())


def _extract_event_list(cmds, scene_id: str, entries: list, *, previous_keys=None):
    legacy_mode = previous_keys is None
    if previous_keys:
        historical = []
        _extract_event_list(cmds, scene_id, historical)
        legacy_mode = any(e.get('dialogue_text') and e['text'] in previous_keys for e in historical)
    speaker = None
    face = {}
    start = 0
    header = None
    buf: list[str] = []

    def flush_buf(idx: int):
        nonlocal header, speaker, face
        if buf:
            literal = "\n".join(buf)
            legacy = "\n".join(line for line in buf if line)
            # Preserve old locks and context keys; fresh projects keep the actual
            # message's blank lines instead of silently discarding source data.
            txt = (literal if previous_keys is not None and
                   (literal in previous_keys or not legacy_mode) else legacy)
            reaction = re.sub(r'\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^{}]', '', txt)
            old_reaction = (re.search(r'[…！？!?♡♥～♪・。]', reaction) and
                            re.fullmatch(r'[「『（(]?[\s\d…！？!?♡♥～♪・。]+[」』）)]?', reaction.strip()))
            literal_reaction = (re.search(r'\.{3}|[…！？!?♡♥～♪・。]', reaction) and
                                re.fullmatch(r'[\s\d.…！？!?♡♥～♪・。"「」『』（）()]+', reaction))
            meaningful = _meaningful(txt)
            if meaningful or literal_reaction:
                entries.append({
                    "id": f"{scene_id}:{idx}",
                    "type": "dialogue" if header == 101 else "narration",
                    "raw_type": str(header or 401),
                    "node": start, "speaker_var": None,
                    "speaker": speaker,
                    "source": face,
                    "text": txt,
                    "dst": "",
                })
                if literal != txt:
                    entries[-1]["dialogue_text"] = literal
                if not meaningful and not old_reaction:
                    entries[-1]['recovered_literal'] = True
            buf.clear()
        header = speaker = None
        face = {}

    for idx, cmd in enumerate(cmds or []):
        if not isinstance(cmd, RubyObject):
            continue
        code = cmd.get("@code")
        params = cmd.get("@parameters") or []
        if code in (101, 105):
            flush_buf(idx)
            header = code
            if code == 101 and len(params) >= 2:
                name = to_text(params[0]).strip()
                if name and isinstance(params[1], int):
                    face = dict(face_name=name, face_index=params[1])
                if len(params) > 4:
                    speaker = to_text(params[4]).strip() or None
            start = idx
            # XP 的 101 第一行就在 params[0]
            if code == 101 and len(params) == 1 and isinstance(params[0], (str, bytes, bytearray)):
                buf.append(to_text(params[0]))
        elif code in (401, 405):
            if header is None:
                start, header = idx, code
            if params and isinstance(params[0], (str, bytes, bytearray)):
                buf.append(to_text(params[0]))
        elif code in (102, 108, 408):
            flush_buf(idx)
            for ci, ch in enumerate(choice_labels(code, params)):
                ct = to_text(ch)
                if _meaningful(ct):
                    entry = {
                        'id': f'{scene_id}:{idx}#c{ci}', 'type': 'choice', 'node': idx, 'branch': ci,
                        'speaker_var': None, 'speaker': None, 'text': ct, 'dst': '',
                    }
                    if code != 102:
                        entry['raw_type'] = str(code)
                    entries.append(entry)
        else:
            flush_buf(idx)
    flush_buf(len(cmds or []))


class RPGMakerRGSSAdapter(EngineAdapter):
    name = "rpgmaker_rgss"
    display_name = "RPG Maker XP/VX/VX Ace"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        p = os.path.abspath(game_dir)
        if not os.path.isdir(p):
            return False
        if _detect_rgss_ext(p):
            return True
        return bool(find_rgss_archive(p))

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        progress_cb({"message": "正在定位 RGSS 游戏数据"})
        root = os.path.abspath(game_dir)
        data_dir = os.path.join(root, "Data")
        ext = _detect_rgss_ext(root)
        archive_files: dict[str, bytes] = {}
        archive_name = ""
        scenes: list[dict] = []
        ui_items: list[dict] = []
        glossary: list[dict] = []
        cast = EventCast()
        failed: list[dict] = []

        if not ext:
            arch_path = find_rgss_archive(root)
            if arch_path:
                archive_name = os.path.basename(arch_path)
                try:
                    archive_files = read_rgss_data_files(arch_path)
                    ext = _infer_ext_from_names(archive_files.keys())
                except Exception as exc:
                    failed.append({"file": archive_name, "reason": f"encrypted_rgss_archive: {exc}"})
                if not ext and not failed:
                    failed.append({"file": archive_name, "reason": "encrypted_rgss_archive: no_data_entries"})

        if stop_event and stop_event.is_set():
            return {}
        if not ext:
            has_arch = bool(archive_name)
            save_json(proj.glossary_path, load_json(proj.glossary_path, []))
            save_json(proj.contexts_path, {"engine": "RPG Maker RGSS", "total_scenes": 0, "stats": {"scenes": 0, "ui_text": 0}, "scenes": []})
            save_json(proj.ui_path, {"count": 0, "items": []})
            save_json(proj.audit_path, {"missed_count": None, "failed_files": failed, "samples": failed,
                                        "audit_note": "无可读 RGSS 数据，无法核定漏句数"})
            reason = (
                f"无法解析加密归档 {archive_name}（{failed[0]['reason'][:100]}）"
                if failed
                else "未找到未加密的 .rvdata2/.rvdata/.rxdata 或有效 .rgss* 归档数据"
            )
            return {
                "characters": 0,
                "scenes": 0,
                "ui_items": 0,
                "encrypted_only": has_arch,
                "failed_count": len(failed),
                "reason": reason,
            }

        arch_lower = {k.lower(): k for k in archive_files}

        def _has_file(fn: str) -> bool:
            if archive_files:
                return fn.lower() in arch_lower
            return os.path.isfile(os.path.join(data_dir, fn))

        def _load_data(fn: str):
            if archive_files:
                real = arch_lower[fn.lower()]
                return load_ruby_marshal(archive_files[real])
            return _load_data_file(os.path.join(data_dir, fn))

        def _list_data_files() -> list[str]:
            if archive_files:
                return sorted(archive_files.keys())
            return sorted(os.listdir(data_dir))

        saved = load_json(proj.glossary_path, [])
        previous_keys = None
        # Original message-window whitespace is independently verified for VX.
        # Keep XP/VX Ace's established keys until their snapshots are migrated.
        if ext == '.rvdata' and hasattr(proj, 'extracted_sources'):
            previous_keys = set(proj.extracted_sources()) | set(proj.load_cache())

        # 1. 地图事件
        maps = [fn for fn in _list_data_files() if re.fullmatch(rf"Map\d+{re.escape(ext)}", fn, re.I)]
        total = len(maps) + 4
        for idx, fn in enumerate(maps):
            if stop_event and stop_event.is_set():
                return {}
            progress_cb({"message": f"正在提取地图 {idx + 1}/{len(maps)}", "done": idx, "total": total})
            try:
                mp = _load_data(fn)
            except Exception as exc:
                failed.append({"file": fn, "reason": str(exc)[:160]})
                continue
            if not isinstance(mp, RubyObject):
                continue
            dname = to_text(mp.get("@display_name"))
            if _meaningful(dname):
                ui_items.append({"id": f"{fn}:display_name", "file": fn, "type": "map_name", "text": dname, "dst": ""})
            events = mp.get("@events")
            if isinstance(events, dict):
                for ev_id in sorted(events.keys()):
                    ev = events[ev_id]
                    if not isinstance(ev, RubyObject):
                        continue
                    for pi, pg in enumerate(ev.get("@pages") or []):
                        if not isinstance(pg, RubyObject):
                            continue
                        ents: list[dict] = []
                        sid = f"{fn}::ev{ev_id}_p{pi}"
                        _extract_event_list(pg.get("@list"), sid, ents, previous_keys=previous_keys)
                        if ents:
                            scenes.append({"scene_id": sid, "file": fn, "label": f"ev{ev_id}_p{pi}", "count": len(ents), "entries": ents})

        # 2. 公共事件与战斗事件
        progress_cb({"message": "正在提取公共事件与战斗事件", "done": len(maps), "total": total})
        for fn, prefix in ((f"CommonEvents{ext}", "ce"), (f"Troops{ext}", "tr")):
            if not _has_file(fn):
                continue
            try:
                arr = _load_data(fn)
            except Exception as exc:
                failed.append({"file": fn, "reason": str(exc)[:160]})
                continue
            for it in arr if isinstance(arr, list) else []:
                if not isinstance(it, RubyObject):
                    continue
                iid = it.get("@id", 0)
                if prefix == "ce":
                    ents = []
                    sid = f"{fn}::ce{iid}"
                    _extract_event_list(it.get("@list"), sid, ents, previous_keys=previous_keys)
                    if ents:
                        scenes.append({"scene_id": sid, "file": fn, "label": to_text(it.get("@name")) or sid, "count": len(ents), "entries": ents})
                else:
                    for pi, pg in enumerate(it.get("@pages") or []):
                        if not isinstance(pg, RubyObject):
                            continue
                        ents = []
                        sid = f"{fn}::tr{iid}_p{pi}"
                        _extract_event_list(pg.get("@list"), sid, ents, previous_keys=previous_keys)
                        if ents:
                            scenes.append({"scene_id": sid, "file": fn, "label": to_text(it.get("@name")) or sid, "count": len(ents), "entries": ents})

        # 3. 数据库
        progress_cb({"message": "正在提取角色、物品与技能", "done": len(maps) + 1, "total": total})
        db_names = ("Actors", "Classes", "Skills", "Items", "Weapons", "Armors", "Enemies", "States")
        db_fields = ("@name", "@nickname", "@profile", "@description", "@message1", "@message2", "@message3", "@message4")
        for base in db_names:
            fn = f"{base}{ext}"
            if not _has_file(fn):
                continue
            try:
                arr = _load_data(fn)
            except Exception as exc:
                failed.append({"file": fn, "reason": str(exc)[:160]})
                continue
            for it in arr if isinstance(arr, list) else []:
                if not isinstance(it, RubyObject):
                    continue
                iid = it.get("@id", 0)
                nm = to_text(it.get("@name"))
                if base == "Actors" and _meaningful(nm):
                    var = f"actor_{iid}"
                    face = to_text(it.get("@face_name")).strip()
                    cast.add_actor(var, nm, face, it.get("@face_index", 0))
                    glossary.append({
                        "var": var, "speaker_id": var, "name": nm,
                        "aliases": [],
                        "note": to_text(it.get("@description"))[:80],
                        "defined_at": f"{fn}:{iid}",
                    })
                for fld in db_fields:
                    val = to_text(it.get(fld))
                    if _meaningful(val):
                        ui_items.append({"id": f"{fn}:{iid}:{fld[1:]}", "file": fn, "type": f"db_{fld[1:]}", "text": val, "dst": ""})

        # 4. System 词条
        progress_cb({"message": "正在提取系统词条", "done": len(maps) + 2, "total": total})
        sys_fn = f"System{ext}"
        if _has_file(sys_fn):
            try:
                sys_obj = _load_data(sys_fn)
                if isinstance(sys_obj, RubyObject):
                    title = to_text(sys_obj.get("@game_title"))
                    if _meaningful(title):
                        ui_items.append({"id": f"{sys_fn}:game_title", "file": sys_fn, "type": "ui_title", "text": title, "dst": ""})
                    currency = to_text(sys_obj.get('@currency_unit'))
                    if _meaningful(currency):
                        ui_items.append(dict(id=f'{sys_fn}:currency_unit', file=sys_fn, type='ui_term', text=currency, dst=''))
                    for sec in ("@elements", "@skill_types", "@weapon_types", "@armor_types", "@equip_types"):
                        for i, v in enumerate(sys_obj.get(sec) or []):
                            vt = to_text(v)
                            if _meaningful(vt):
                                ui_items.append({"id": f"{sys_fn}:{sec[1:]}:{i}", "file": sys_fn, "type": f"ui_{sec[1:]}", "text": vt, "dst": ""})
                    terms = sys_obj.get("@terms")
                    if isinstance(terms, RubyObject):
                        for k, v in terms.ivars.items():
                            if isinstance(v, list):
                                for i, item in enumerate(v):
                                    vt = to_text(item)
                                    if _meaningful(vt):
                                        ui_items.append({"id": f"{sys_fn}:terms:{k[1:]}:{i}", "file": sys_fn, "type": "ui_term", "text": vt, "dst": ""})
                            else:
                                vt = to_text(v)
                                if _meaningful(vt):
                                    ui_items.append({"id": f"{sys_fn}:terms:{k[1:]}", "file": sys_fn, "type": "ui_term", "text": vt, "dst": ""})
            except Exception as exc:
                failed.append({"file": sys_fn, "reason": str(exc)[:160]})

        if stop_event and stop_event.is_set():
            return {}
        progress_cb({"message": "正在保存提取结果", "done": len(maps) + 3, "total": total})
        ignored = discard_mojibake(scenes, ui_items)
        mark_chinese(scenes, ui_items, cast)
        glossary.extend(cast.discovered.values())
        glossary = merge_cast(glossary, saved)
        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {
            "engine": "RPG Maker RGSS",
            "total_scenes": len(scenes),
            "stats": {"scenes": len(scenes), "ui_text": len(ui_items)},
            "scenes": scenes,
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": None, "failed_files": failed, "samples": failed[:50],
                                    "ignored_mojibake": ignored,
                                    "audit_note": "已统计读取失败，尚无独立漏句审计"})
        ret = {
            "characters": len(glossary),
            "scenes": len(scenes),
            "ui_items": len(ui_items),
            "failed_count": len(failed),
            "from_archive": bool(archive_files),
        }
        if archive_name and archive_files:
            ret["archive_file"] = archive_name
        if not scenes and not ui_items:
            if failed:
                ret["reason"] = f"共 {len(failed)} 个数据文件读取失败（示例：{failed[0].get('reason', '未知错误')}）"
            else:
                ret["reason"] = "未在数据文件中发现可提取的对白或词条"
        return ret

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "RPG Maker XP/VX/VX Ace 适配器当前专注离线提取"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        contexts, ui = load_json(proj.contexts_path, {}), load_json(proj.ui_path, {})
        sources = {}
        for src, item in iter_source_texts(contexts, ui):
            if src not in sources or not sources[src]:
                sources[src] = item.get('dst', '')
        if not sources:
            return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
        out_path = out_path or proj.mtool_path
        cache = proj.load_cache()
        output = {}
        translated = 0
        for src, builtin in sources.items():
            dst = cache.get(src, builtin)
            if dst and not validate(src, dst, engine='rpgmaker'):
                output[src] = dst
                translated += 1
            elif include_empty:
                output[src] = src
        if output:
            save_json(out_path, output, indent=4)
        return {"out": out_path, "total": len(output), "translated": translated, "missing": len(sources) - translated}
