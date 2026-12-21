"""RPG Maker XP / VX / VX Ace（RGSS1/2/3）适配器：离线提取未加密 Data/*.rxdata|rvdata|rvdata2。"""
from __future__ import annotations

import os
import re

from adapters.base import EngineAdapter
from adapters.rpgmaker_rgss.marshal_reader import RubyObject, load_ruby_marshal, to_text
from core.common import load_json, save_json

_RGSS_ARCHIVES = ("Game.rgss3a", "Game.rgss2a", "Game.rgssad")
_EXT_PRIORITY = (".rvdata2", ".rvdata", ".rxdata")


def _meaningful(s: str) -> bool:
    if not isinstance(s, str):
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


def _load_data_file(path: str):
    with open(path, "rb") as f:
        return load_ruby_marshal(f.read())


def _extract_event_list(cmds, scene_id: str, entries: list):
    buf: list[str] = []

    def flush_buf(idx: int):
        if buf:
            txt = "\n".join(buf)
            if _meaningful(txt):
                entries.append({
                    "id": f"{scene_id}:{idx}",
                    "type": "narration",
                    "speaker_var": None,
                    "speaker": None,
                    "text": txt,
                    "dst": "",
                })
            buf.clear()

    for idx, cmd in enumerate(cmds or []):
        if not isinstance(cmd, RubyObject):
            continue
        code = cmd.get("@code")
        params = cmd.get("@parameters") or []
        if code == 101:
            flush_buf(idx)
            # XP 的 101 第一行就在 params[0]
            if len(params) == 1:
                t0 = to_text(params[0])
                if t0:
                    buf.append(t0)
        elif code in (401, 405):
            if params:
                t0 = to_text(params[0])
                if t0:
                    buf.append(t0)
        elif code == 102:
            flush_buf(idx)
            if params and isinstance(params[0], list):
                for ci, ch in enumerate(params[0]):
                    ct = to_text(ch)
                    if _meaningful(ct):
                        entries.append({
                            "id": f"{scene_id}:{idx}#c{ci}",
                            "type": "choice",
                            "speaker_var": None,
                            "speaker": None,
                            "text": ct,
                            "dst": "",
                        })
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
        return any(os.path.isfile(os.path.join(p, fn)) for fn in _RGSS_ARCHIVES)

    def extract(self, proj, game_dir: str) -> dict:
        root = os.path.abspath(game_dir)
        data_dir = os.path.join(root, "Data")
        ext = _detect_rgss_ext(root)
        scenes: list[dict] = []
        ui_items: list[dict] = []
        glossary: list[dict] = []
        failed: list[dict] = []

        if not ext:
            has_arch = any(os.path.isfile(os.path.join(root, fn)) for fn in _RGSS_ARCHIVES)
            if has_arch:
                failed.append({"file": "Game.rgss*", "reason": "encrypted_rgss_archive"})
            save_json(proj.glossary_path, load_json(proj.glossary_path, []))
            save_json(proj.contexts_path, {"engine": "RPG Maker RGSS", "total_scenes": 0, "stats": {"scenes": 0, "ui_text": 0}, "scenes": []})
            save_json(proj.ui_path, {"count": 0, "items": []})
            save_json(proj.audit_path, {"missed_count": len(failed), "samples": failed})
            return {"characters": 0, "scenes": 0, "ui_items": 0, "encrypted_only": has_arch, "failed_count": len(failed)}

        old_g = {g.get("var"): g for g in load_json(proj.glossary_path, []) if isinstance(g, dict)}

        # 1. 地图事件
        for fn in sorted(os.listdir(data_dir)):
            if not re.fullmatch(rf"Map\d+{re.escape(ext)}", fn, re.I):
                continue
            try:
                mp = _load_data_file(os.path.join(data_dir, fn))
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
                        _extract_event_list(pg.get("@list"), sid, ents)
                        if ents:
                            scenes.append({"scene_id": sid, "file": fn, "label": f"ev{ev_id}_p{pi}", "count": len(ents), "entries": ents})

        # 2. 公共事件与战斗事件
        for fn, prefix in ((f"CommonEvents{ext}", "ce"), (f"Troops{ext}", "tr")):
            fp = os.path.join(data_dir, fn)
            if not os.path.isfile(fp):
                continue
            try:
                arr = _load_data_file(fp)
            except Exception as exc:
                failed.append({"file": fn, "reason": str(exc)[:160]})
                continue
            for it in arr if isinstance(arr, list) else []:
                if not isinstance(it, RubyObject):
                    continue
                iid = it.get("@id", 0)
                if prefix == "ce":
                    ents: list[dict] = []
                    sid = f"{fn}::ce{iid}"
                    _extract_event_list(it.get("@list"), sid, ents)
                    if ents:
                        scenes.append({"scene_id": sid, "file": fn, "label": to_text(it.get("@name")) or sid, "count": len(ents), "entries": ents})
                else:
                    for pi, pg in enumerate(it.get("@pages") or []):
                        if not isinstance(pg, RubyObject):
                            continue
                        ents = []
                        sid = f"{fn}::tr{iid}_p{pi}"
                        _extract_event_list(pg.get("@list"), sid, ents)
                        if ents:
                            scenes.append({"scene_id": sid, "file": fn, "label": to_text(it.get("@name")) or sid, "count": len(ents), "entries": ents})

        # 3. 数据库
        db_names = ("Actors", "Classes", "Skills", "Items", "Weapons", "Armors", "Enemies", "States")
        db_fields = ("@name", "@nickname", "@profile", "@description", "@message1", "@message2", "@message3", "@message4")
        for base in db_names:
            fn = f"{base}{ext}"
            fp = os.path.join(data_dir, fn)
            if not os.path.isfile(fp):
                continue
            try:
                arr = _load_data_file(fp)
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
                    old = old_g.get(var, {})
                    glossary.append({
                        "var": var,
                        "name": nm,
                        "zh": old.get("zh", ""),
                        "style": old.get("style", ""),
                        "relations": old.get("relations", ""),
                        "aliases": [],
                        "note": to_text(it.get("@description"))[:80],
                        "defined_at": f"{fn}:{iid}",
                    })
                for fld in db_fields:
                    val = to_text(it.get(fld))
                    if _meaningful(val):
                        ui_items.append({"id": f"{fn}:{iid}:{fld[1:]}", "file": fn, "type": f"db_{fld[1:]}", "text": val, "dst": ""})

        # 4. System 词条
        sys_fn = f"System{ext}"
        try:
            sys_obj = _load_data_file(os.path.join(data_dir, sys_fn))
            if isinstance(sys_obj, RubyObject):
                title = to_text(sys_obj.get("@game_title"))
                if _meaningful(title):
                    ui_items.append({"id": f"{sys_fn}:game_title", "file": sys_fn, "type": "ui_title", "text": title, "dst": ""})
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

        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {
            "engine": "RPG Maker RGSS",
            "total_scenes": len(scenes),
            "stats": {"scenes": len(scenes), "ui_text": len(ui_items)},
            "scenes": scenes,
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": len(failed), "samples": failed[:50]})
        return {"characters": len(glossary), "scenes": len(scenes), "ui_items": len(ui_items), "failed_count": len(failed)}

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "RPG Maker XP/VX/VX Ace 适配器当前专注离线提取"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
