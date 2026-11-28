"""RPG Maker MV / MZ 引擎适配器：结构化提取地图/公共事件/数据库 + 非侵入式 JS 插件挂载/卸载。"""
import json
import os
import re
import shutil

from adapters.base import EngineAdapter
from core.common import load_json, save_json, unique_source_texts, validate

PLUGIN_NAME = "NextTransLoader"
PLUGIN_FILE = PLUGIN_NAME + ".js"
DICT_FILE = "nexttrans_dict.json"


def resolve_rm_dirs(game_dir):
    """兼容 MV（含 www/）与 MZ（根目录下直接有 data/ 与 js/）。"""
    p = os.path.abspath(game_dir)
    for base in (os.path.join(p, "www"), p):
        ddir, jdir = os.path.join(base, "data"), os.path.join(base, "js")
        if os.path.isdir(ddir) and os.path.exists(os.path.join(ddir, "System.json")):
            return base, ddir, jdir
    return p, os.path.join(p, "data"), os.path.join(p, "js")


def _meaningful(s):
    if not isinstance(s, str):
        return False
    t = re.sub(r"\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^]", "", s).strip()
    return bool(t) and not re.fullmatch(r"[\d\s\W_]+", t)


def _extract_event_list(cmds, scene_id, entries):
    speaker = None
    buf = []

    def flush_buf(idx):
        nonlocal buf
        if buf:
            txt = "\n".join(buf)
            if _meaningful(txt):
                entries.append({"id": f"{scene_id}:{idx}", "type": "dialogue" if speaker else "narration",
                                "speaker_var": speaker, "speaker": speaker, "text": txt, "dst": ""})
            buf = []

    for idx, cmd in enumerate(cmds or []):
        code, params = cmd.get("code"), cmd.get("parameters") or []
        if code == 101:
            flush_buf(idx)
            # MZ params[4] is speaker name; MV falls back to faceName
            spk = (params[4] if len(params) > 4 and isinstance(params[4], str) and params[4].strip()
                   else (params[0] if params and isinstance(params[0], str) else ""))
            speaker = spk.strip() or None
        elif code in (401, 405):
            if params and isinstance(params[0], str):
                buf.append(params[0])
        elif code == 102:
            flush_buf(idx)
            for ci, ch in enumerate(params[0] if params and isinstance(params[0], list) else []):
                if _meaningful(ch):
                    entries.append({"id": f"{scene_id}:{idx}#c{ci}", "type": "choice",
                                    "speaker_var": None, "speaker": None, "text": ch, "dst": ""})
        else:
            flush_buf(idx)
    flush_buf(len(cmds or []))


class RPGMakerAdapter(EngineAdapter):
    name = "rpgmaker"
    display_name = "RPG Maker MV/MZ"

    def detect(self, game_dir: str) -> bool:
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        return os.path.exists(os.path.join(ddir, "System.json")) and os.path.isdir(jdir)

    def extract(self, proj, game_dir: str) -> dict:
        _, ddir, _ = resolve_rm_dirs(game_dir)
        scenes, ui_items = [], []
        old_g = {g.get("var"): g for g in load_json(proj.glossary_path, [])}
        glossary = []

        # 1. 地图事件与公共事件（保留剧情顺序与说话人上下文）
        for fn in sorted(os.listdir(ddir)):
            if re.fullmatch(r"Map\d+\.json", fn):
                mp = load_json(os.path.join(ddir, fn), {})
                for ev in mp.get("events") or []:
                    if not isinstance(ev, dict):
                        continue
                    for pi, pg in enumerate(ev.get("pages") or []):
                        ents = []
                        sid = f"{fn}::ev{ev.get('id')}_p{pi}"
                        _extract_event_list(pg.get("list"), sid, ents)
                        if ents:
                            scenes.append({"scene_id": sid, "file": fn, "label": f"ev{ev.get('id')}_p{pi}", "count": len(ents), "entries": ents})

        ce_path = os.path.join(ddir, "CommonEvents.json")
        if os.path.exists(ce_path):
            for ev in load_json(ce_path, []) or []:
                if not isinstance(ev, dict):
                    continue
                ents = []
                sid = f"CommonEvents.json::ce{ev.get('id')}"
                _extract_event_list(ev.get("list"), sid, ents)
                if ents:
                    scenes.append({"scene_id": sid, "file": "CommonEvents.json", "label": ev.get("name") or sid, "count": len(ents), "entries": ents})

        # 2. 数据库与系统词条
        db_files = ("Actors.json", "Classes.json", "Skills.json", "Items.json", "Weapons.json", "Armors.json", "Enemies.json", "States.json")
        fields = ("name", "nickname", "profile", "description", "message1", "message2", "message3", "message4")
        for fn in db_files:
            fp = os.path.join(ddir, fn)
            if not os.path.exists(fp):
                continue
            for it in load_json(fp, []) or []:
                if not isinstance(it, dict):
                    continue
                iid = it.get("id", 0)
                if fn == "Actors.json" and _meaningful(it.get("name", "")):
                    var = f"actor_{iid}"
                    old = old_g.get(var, {})
                    glossary.append({
                        "var": var, "name": it["name"], "zh": old.get("zh", ""),
                        "style": old.get("style", ""), "relations": old.get("relations", ""),
                        "aliases": [], "note": it.get("profile", "")[:80], "defined_at": f"Actors.json:{iid}",
                    })
                for fld in fields:
                    val = it.get(fld)
                    if _meaningful(val):
                        ui_items.append({"id": f"{fn}:{iid}:{fld}", "file": fn, "type": f"db_{fld}", "text": val, "dst": ""})

        sys_data = load_json(os.path.join(ddir, "System.json"), {})
        if _meaningful(sys_data.get("gameTitle", "")):
            ui_items.append({"id": "System.json:gameTitle", "file": "System.json", "type": "ui_title", "text": sys_data["gameTitle"], "dst": ""})
        terms = sys_data.get("terms") or {}
        for sec in ("basic", "commands", "params"):
            for i, val in enumerate(terms.get(sec) or []):
                if _meaningful(val):
                    ui_items.append({"id": f"System.json:{sec}:{i}", "file": "System.json", "type": f"ui_{sec}", "text": val, "dst": ""})
        for k, val in (terms.get("messages") or {}).items():
            if _meaningful(val):
                ui_items.append({"id": f"System.json:msg:{k}", "file": "System.json", "type": "ui_msg", "text": val, "dst": ""})

        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {"engine": "RPG Maker MV/MZ", "total_scenes": len(scenes), "stats": {"scenes": len(scenes), "ui_text": len(ui_items)}, "scenes": scenes})
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": 0, "samples": []})
        return {"characters": len(glossary), "scenes": len(scenes), "ui_items": len(ui_items)}

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        cache = proj.load_cache()
        merged = {s: d for s, d in cache.items() if not validate(s, d)}
        dict_path = os.path.join(ddir, DICT_FILE)
        save_json(dict_path, merged, indent=2)

        pdir = os.path.join(jdir, "plugins")
        os.makedirs(pdir, exist_ok=True)
        tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader_template.js")
        plugin_path = os.path.join(pdir, PLUGIN_FILE)
        shutil.copy2(tpl, plugin_path)

        pjs = os.path.join(jdir, "plugins.js")
        bak = pjs + ".ntbak"
        if os.path.exists(pjs):
            if not os.path.exists(bak):
                shutil.copy2(pjs, bak)
            raw = open(pjs, "r", encoding="utf-8-sig").read()
            if f'"{PLUGIN_NAME}"' not in raw:
                entry = '{"name":"NextTransLoader","status":true,"description":"NextTrans","parameters":{}}'
                idx = raw.rfind("]")
                if idx != -1:
                    prefix = raw[:idx].rstrip()
                    sep = "," if not prefix.endswith("[") else ""
                    new_raw = prefix + sep + "\n" + entry + "\n" + raw[idx:]
                    with open(pjs, "w", encoding="utf-8") as f:
                        f.write(new_raw)

        proj.save_meta(hook_installed=True)
        return {"plugin": plugin_path, "dict": dict_path, "entries": len(merged)}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        removed = []
        for p in (os.path.join(jdir, "plugins", PLUGIN_FILE), os.path.join(ddir, DICT_FILE)):
            if os.path.exists(p):
                os.remove(p)
                removed.append(os.path.basename(p))
        pjs = os.path.join(jdir, "plugins.js")
        bak = pjs + ".ntbak"
        if os.path.exists(bak):
            shutil.move(bak, pjs)
            removed.append("restored plugins.js")
        proj.save_meta(hook_installed=False)
        return {"removed": removed}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        out_path = out_path or proj.mtool_path
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        cache = proj.load_cache()
        mtool, translated, missing = {}, 0, 0
        for src in unique_source_texts(dc, ui):
            dst = cache.get(src)
            if dst is None or validate(src, dst):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
