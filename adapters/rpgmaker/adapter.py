"""RPG Maker MV / MZ 引擎适配器：结构化提取地图/公共事件/数据库 + 非侵入式 JS 插件挂载/卸载。"""
import json
import os
import re
import shutil

from adapters.base import EngineAdapter
from .speakers import EventSpeakers
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.installations import _make_install_id

PLUGIN_NAME = "NextTransLoader"
PLUGIN_FILE = PLUGIN_NAME + ".js"
DICT_FILE = "nexttrans_dict.json"
RM_CORE_JS_FILES = ("rmmz_core.js", "rpg_core.js", "rmmz_managers.js", "rpg_managers.js")


def _has_rm_core_js(jdir: str) -> bool:
    return os.path.isdir(jdir) and any(os.path.isfile(os.path.join(jdir, fn)) for fn in RM_CORE_JS_FILES)


def resolve_rm_dirs(game_dir):
    """兼容 MV（www/）、MZ（根目录）、game/ 子目录、Electron 封装及 EVB 封包布局。"""
    p = os.path.abspath(game_dir)
    bases = (
        os.path.join(p, "www"),
        p,
        os.path.join(p, "game"),
        os.path.join(p, "resources", "app", "www"),
        os.path.join(p, "resources", "app", "src"),
        os.path.join(p, "resources", "app"),
    )
    for base in bases:
        ddir, jdir = os.path.join(base, "data"), os.path.join(base, "js")
        if os.path.isdir(ddir) and os.path.isfile(os.path.join(ddir, "System.json")):
            return base, ddir, jdir
    for base in bases:
        ddir, jdir = os.path.join(base, "data"), os.path.join(base, "js")
        if _has_rm_core_js(jdir):
            return base, ddir, jdir
    return p, os.path.join(p, "data"), os.path.join(p, "js")


def _meaningful(s):
    if not isinstance(s, str):
        return False
    t = re.sub(r"\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^]", "", s).strip()
    return bool(t) and not re.fullmatch(r"[\d\s\W_]+", t)


PLUGIN_TEXT_KEYS = {
    "text", "message", "msg", "title", "description", "desc",
    "name", "label", "choice", "help", "content", "subtitle", "header",
}
RE_SCRIPT_MSG = re.compile(r'\$gameMessage\.add\s*\(\s*([\'"])((?:\\.|(?!\1).)+)\1\s*\)')
RE_NOTE_TAG = re.compile(r"<(?:desc|help|name|title|subtitle)\s*:\s*([^<>\r\n]+)>", re.I)
RE_PLUGINS_JS_ARR = re.compile(r"var\s+\$plugins\s*=\s*(\[[\s\S]*\])\s*;?\s*$")


def _extract_plugins_js(jdir: str, ui_items: list) -> int:
    """解析 js/plugins.js 中已启用插件的 parameters，按白名单键提取可翻译界面文本。"""
    p = os.path.join(jdir, "plugins.js")
    if not os.path.isfile(p):
        return 0
    try:
        with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
            raw = f.read()
    except OSError:
        return 0
    m = RE_PLUGINS_JS_ARR.search(raw)
    if not m:
        return 0
    try:
        plugins = json.loads(m.group(1))
    except Exception:
        return 0
    if not isinstance(plugins, list):
        return 0
    added = 0
    for pl in plugins:
        if not isinstance(pl, dict) or not pl.get("status"):
            continue
        pname = str(pl.get("name") or "plugin").strip()
        params = pl.get("parameters")
        if not isinstance(params, dict):
            continue
        p_texts = []
        _walk_plugin_args(params, p_texts)
        for pi, pt in enumerate(p_texts):
            ui_items.append({
                "id": f"plugins.js:{pname}:{pi}",
                "file": "plugins.js",
                "type": "plugin_param",
                "text": pt,
                "dst": "",
            })
            added += 1
    return added


def _walk_plugin_args(obj, out):
    """递归扫描 MZ code 357 插件指令参数，按白名单键名提取自然语言文本。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k or "").strip().lower()
            if isinstance(v, str):
                vs = v.strip()
                if vs.startswith(("{", "[")) and vs.endswith(("}", "]")):
                    try:
                        _walk_plugin_args(json.loads(vs), out)
                        continue
                    except Exception:
                        pass
                if kl in PLUGIN_TEXT_KEYS and _meaningful(vs):
                    out.append(vs)
            elif isinstance(v, (dict, list)):
                _walk_plugin_args(v, out)
    elif isinstance(obj, list):
        for it in obj:
            _walk_plugin_args(it, out)


def _extract_event_list(cmds, scene_id, entries, faces=None, gaps=None, speakers=None):
    literals = []
    start = 0
    speaker = None
    face = None
    scroll = False
    buf = []

    def flush_buf(idx):
        nonlocal buf
        if buf:
            txt = "\n".join(buf)
            if _meaningful(txt):
                entry = {"id": f"{scene_id}:{idx}", "node": start,
                         "type": "dialogue" if speaker or (face and face[0]) else "narration",
                         "speaker_var": speaker, "speaker": speaker, "text": txt, "dst": ""}
                if scroll:
                    entry['raw_type'] = '405'
                if face and face[0]:
                    entry['face'] = list(face)
                if speakers:
                    speakers.annotate(entry, speaker, scroll)
                entries.append(entry)
            buf = []

    for idx, cmd in enumerate(cmds or []):
        code, params = cmd.get("code"), cmd.get("parameters") or []
        if code == 101:
            flush_buf(idx)
            scroll = False
            # MZ params[4] is speaker name; MV params[0] is face image filename (not a speaker name)
            spk = params[4].strip() if len(params) > 4 and isinstance(params[4], str) and params[4].strip() else ""
            face = tuple(params[:2]) if len(params) >= 2 and isinstance(params[0], str) and isinstance(params[1], int) else None
            speaker = spk or (faces or {}).get(face)
            start = idx
        elif code == 105:
            flush_buf(idx)
            speaker = None
            face = None
            scroll = True
            start = idx
        elif code in (401, 405):
            if params and isinstance(params[0], str):
                scroll = code == 405
                buf.append(params[0])
        elif code == 102:
            flush_buf(idx)
            for ci, ch in enumerate(params[0] if params and isinstance(params[0], list) else []):
                if _meaningful(ch):
                    entries.append({"id": f"{scene_id}:{idx}#c{ci}", "type": "choice", "node": idx,
                                    "speaker_var": None, "speaker": None, "text": ch, "dst": ""})
                elif isinstance(ch, str) and ch.strip().isdecimal():
                    literals.append(dict(id=f'{scene_id}:{idx}#c{ci}', text=ch, node=idx, before=len(entries)))
        elif code in (320, 324, 325):
            flush_buf(idx)
            if len(params) > 1 and isinstance(params[1], str) and _meaningful(params[1]):
                entries.append({"id": f"{scene_id}:{idx}#cmd{code}", "type": "ui_rename",
                                "speaker_var": None, "speaker": None, "text": params[1], "dst": ""})
        elif code == 356:
            flush_buf(idx)
            before = len(entries)
            # MV 插件指令：params = ["CommandName arg1 ..."]，提取带引号的文本或 D_TEXT 类显示文本
            if params and isinstance(params[0], str):
                raw_cmd = params[0].strip()
                parts = raw_cmd.split(None, 1)
                if len(parts) == 2:
                    cname, arg_str = parts[0].lower(), parts[1].strip()
                    if cname in ("d_text", "show_text", "message", "msg", "addtext", "notify", "ticker", "popup"):
                        if _meaningful(arg_str):
                            entries.append({"id": f"{scene_id}:{idx}#p356_0", "type": "plugin_text",
                                            "speaker_var": None, "speaker": None, "text": arg_str, "dst": ""})
                    else:
                        for mi, qm in enumerate(re.finditer(r'(["\'])((?:\\.|(?!\1).){2,})\1', arg_str)):
                            val = qm.group(2).strip()
                            if _meaningful(val):
                                entries.append({"id": f"{scene_id}:{idx}#p356_{mi}", "type": "plugin_text",
                                                "speaker_var": None, "speaker": None, "text": val, "dst": ""})
            if gaps is not None and len(entries) == before:
                gaps.append((scene_id, idx))
        elif code == 357:
            flush_buf(idx)
            before = len(entries)
            # MZ 插件指令：params = [pluginName, commandName, commandText, argsDict]
            if len(params) >= 4 and isinstance(params[3], dict):
                p_texts = []
                _walk_plugin_args(params[3], p_texts)
                for pi, pt in enumerate(p_texts):
                    entries.append({"id": f"{scene_id}:{idx}#p357_{pi}", "type": "plugin_text",
                                    "speaker_var": None, "speaker": None, "text": pt, "dst": ""})
            if gaps is not None and len(entries) == before:
                gaps.append((scene_id, idx))
        elif code in (355, 655):
            flush_buf(idx)
            if params and isinstance(params[0], str):
                for mi, m in enumerate(RE_SCRIPT_MSG.finditer(params[0])):
                    val = m.group(2).replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
                    if _meaningful(val):
                        entries.append({"id": f"{scene_id}:{idx}#scr_{mi}", "type": "script_msg",
                                        "speaker_var": None, "speaker": None, "text": val, "dst": ""})
        else:
            flush_buf(idx)
    flush_buf(len(cmds or []))
    return literals


class RPGMakerAdapter(EngineAdapter):
    name = "rpgmaker"
    display_name = "RPG Maker MV/MZ"
    capabilities = {
        "runtime_translate": True,
        "live_override": True,
        "saves_backup": True,
        "standalone_patch": True,
        "font_config": True,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        if os.path.isfile(os.path.join(ddir, "System.json")):
            if os.path.isdir(jdir):
                return True
            return any(
                os.path.isfile(os.path.join(ddir, fn))
                for fn in ("MapInfos.json", "Actors.json", "CommonEvents.json")
            )
        return _has_rm_core_js(jdir)

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        if not os.path.isdir(ddir) or not os.path.isfile(os.path.join(ddir, "System.json")):
            if _has_rm_core_js(jdir):
                ui_items = []
                plugin_param_count = _extract_plugins_js(jdir, ui_items)
                save_json(proj.glossary_path, [])
                save_json(proj.contexts_path, {"engine": "RPG Maker MV/MZ", "total_scenes": 0, "stats": {"scenes": 0, "ui_text": len(ui_items), "plugin_params": plugin_param_count}, "scenes": []})
                save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
                failures = [dict(file='data/System.json', reason='数据文件缺失，主数据可能已封包')]
                save_json(proj.audit_path, {"missed_count": None, "failed_files": failures, "samples": failures})
                return {
                    "characters": 0,
                    "scenes": 0,
                    "ui_items": len(ui_items),
                    "plugin_params": plugin_param_count,
                    "reason": "已识别为 RPG Maker MV/MZ，但 data/System.json 缺失（主数据可能已被 Enigma Virtual Box 等工具封包进 Game.exe）；可导入现成词典挂载或使用局内 OCR",
                }
            return {
                "characters": 0,
                "scenes": 0,
                "ui_items": 0,
                "reason": "未在游戏目录找到 RPG Maker MV/MZ 的 data/System.json，请确认引擎选择是否正确或点击「重新识别」",
            }
        scenes, ui_items = [], []
        failures, gaps = [], []

        def read_data(fn, fallback):
            try:
                data = load_json(os.path.join(ddir, fn), fallback)
                if not isinstance(data, type(fallback)):
                    raise ValueError('数据根节点类型错误')
                return data
            except (OSError, ValueError) as exc:
                failures.append(dict(file=fn, reason=str(exc)))
                return fallback

        old_g = {g.get("var"): g for g in load_json(proj.glossary_path, [])}
        glossary = []

        faces = {}
        actors_data = read_data('Actors.json', [])
        speakers = EventSpeakers(actors_data)
        def add_event(commands, file, sid, label, **metadata):
            entries = []
            literals = _extract_event_list(commands, sid, entries, faces, gaps, speakers)
            if entries or literals:
                scenes.append(dict(scene_id=sid, file=file, label=label or sid, entries=entries,
                                   count=len(entries), literal_choices=literals, **metadata))

        for actor in actors_data:
            if isinstance(actor, dict) and actor.get('faceName') and actor.get('name'):
                face = (actor['faceName'], actor.get('faceIndex', 0))
                faces[face] = actor['name'] if face not in faces else None
        # 1. 地图事件、地图显示名、公共事件与战斗事件（保留剧情顺序与说话人上下文）
        for fn in sorted(os.listdir(ddir)):
            if re.fullmatch(r"Map\d+\.json", fn):
                mp = read_data(fn, {})
                if _meaningful(mp.get("displayName", "")):
                    ui_items.append({"id": f"{fn}:displayName", "file": fn, "type": "map_name", "text": mp["displayName"], "dst": ""})
                for ev in mp.get("events") or []:
                    if not isinstance(ev, dict):
                        continue
                    for pi, pg in enumerate(ev.get("pages") or []):
                        label = f"ev{ev.get('id')}_p{pi}"
                        add_event(pg.get('list'), fn, f'{fn}::{label}', label, event_name=ev.get('name'))

        mi_path = os.path.join(ddir, "MapInfos.json")
        if os.path.exists(mi_path):
            for it in read_data('MapInfos.json', []):
                if isinstance(it, dict) and _meaningful(it.get("name", "")):
                    ui_items.append({"id": f"MapInfos.json:{it.get('id', 0)}", "file": "MapInfos.json", "type": "map_info", "text": it["name"], "dst": ""})

        ce_path = os.path.join(ddir, "CommonEvents.json")
        if os.path.exists(ce_path):
            for ev in read_data('CommonEvents.json', []):
                if not isinstance(ev, dict):
                    continue
                sid = f"CommonEvents.json::ce{ev.get('id')}"
                add_event(ev.get('list'), 'CommonEvents.json', sid, ev.get('name'))

        tr_path = os.path.join(ddir, "Troops.json")
        if os.path.exists(tr_path):
            for tr in read_data('Troops.json', []):
                if not isinstance(tr, dict):
                    continue
                for pi, pg in enumerate(tr.get("pages") or []):
                    sid = f"Troops.json::tr{tr.get('id')}_p{pi}"
                    add_event(pg.get('list'), 'Troops.json', sid, tr.get('name'))

        # 2. 数据库与系统词条
        db_files = ("Actors.json", "Classes.json", "Skills.json", "Items.json", "Weapons.json", "Armors.json", "Enemies.json", "States.json")
        fields = ("name", "nickname", "profile", "description", "message1", "message2", "message3", "message4")
        for fn in db_files:
            fp = os.path.join(ddir, fn)
            if not os.path.exists(fp):
                continue
            for it in (actors_data if fn == 'Actors.json' else read_data(fn, [])):
                if not isinstance(it, dict):
                    continue
                iid = it.get("id", 0)
                if fn == "Actors.json" and _meaningful(it.get("name", "")):
                    var = f"actor_{iid}"
                    old = old_g.get(var, {})
                    glossary.append({
                        "var": var, "speaker_id": var, "name": it["name"], "zh": old.get("zh", ""),
                        "style": old.get("style", ""), "relations": old.get("relations", ""),
                        "aliases": [], "note": it.get("profile", "")[:80], "defined_at": f"Actors.json:{iid}",
                    })
                for fld in fields:
                    val = it.get(fld)
                    if _meaningful(val):
                        ui_items.append({"id": f"{fn}:{iid}:{fld}", "file": fn, "type": f"db_{fld}", "text": val, "dst": ""})
                note_val = it.get("note")
                if isinstance(note_val, str) and "<" in note_val:
                    for ni, nm in enumerate(RE_NOTE_TAG.finditer(note_val)):
                        nt = nm.group(1).strip()
                        if _meaningful(nt):
                            ui_items.append({"id": f"{fn}:{iid}:note_{ni}", "file": fn, "type": "db_note_tag", "text": nt, "dst": ""})

        sys_data = read_data('System.json', {})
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
        if _meaningful(sys_data.get("currencyUnit", "")):
            ui_items.append({"id": "System.json:currencyUnit", "file": "System.json", "type": "ui_currency", "text": sys_data["currencyUnit"], "dst": ""})
        for sec in ("elements", "skillTypes", "weaponTypes", "armorTypes", "equipTypes"):
            for i, val in enumerate(sys_data.get(sec) or []):
                if _meaningful(val):
                    ui_items.append({"id": f"System.json:{sec}:{i}", "file": "System.json", "type": f"ui_{sec}", "text": val, "dst": ""})

        plugin_param_count = _extract_plugins_js(jdir, ui_items)

        glossary.extend(speakers.extra_cards(old_g))
        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {"engine": "RPG Maker MV/MZ", "total_scenes": len(scenes), "stats": {"scenes": len(scenes), "ui_text": len(ui_items), "plugin_params": plugin_param_count}, "scenes": scenes})
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": None, "failed_files": failures, "samples": failures[:50],
                                   "unparsed_plugins": len(gaps), "plugin_samples": gaps[:50]})
        return {"characters": len(glossary), "scenes": len(scenes), "ui_items": len(ui_items),
                "plugin_params": plugin_param_count, "failed_count": len(failures)}

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        _, ddir, jdir = resolve_rm_dirs(game_dir)
        cache = proj.load_cache(exclude_sources=("ocr",))
        merged = {}
        for s, d in cache.items():
            if not validate(s, d, engine="rpgmaker"):
                merged[s] = d
                if "\n" in s:
                    slines, dlines = s.split("\n"), d.split("\n")
                    if len(slines) == len(dlines) and len(slines) <= 8:
                        for sl, dl in zip(slines, dlines):
                            if sl and dl and _meaningful(sl) and sl not in merged:
                                merged[sl] = dl
        dict_path = os.path.join(ddir, DICT_FILE)
        save_json(dict_path, merged, indent=2)
        pdir = os.path.join(jdir, "plugins")
        os.makedirs(pdir, exist_ok=True)
        tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader_template.js")
        live_url = os.environ.get("NEXTTRANS_SERVER_URL", "http://127.0.0.1:8765")
        with open(tpl, "r", encoding="utf-8") as tf:
            tpl_code = tf.read()
        rt_token = proj.ensure_runtime_token()
        code = (tpl_code
                .replace("__LIVE_URL__", live_url)
                .replace("__PROJECT_ID__", proj.id)
                .replace("__INSTALLATION__", _make_install_id(game_dir))
                .replace("__CAPTURE_MISSED__", "true" if capture_missed else "false")
                .replace("__RUNTIME_TOKEN__", rt_token))
        plugin_path = os.path.join(pdir, PLUGIN_FILE)
        with open(plugin_path, "w", encoding="utf-8") as f:
            f.write(code)

        pjs = os.path.join(jdir, "plugins.js")
        bak = pjs + ".ntbak"
        if os.path.exists(pjs):
            if not os.path.exists(bak):
                shutil.copy2(pjs, bak)
            with open(pjs, "r", encoding="utf-8", newline="") as f:
                raw = f.read()
            if f'"{PLUGIN_NAME}"' not in raw:
                entry = '{"name":"NextTransLoader","status":true,"description":"NextTrans","parameters":{}}'
                idx = raw.rfind("]")
                if idx != -1:
                    prefix = raw[:idx]
                    sep = "" if prefix.rstrip().endswith(("[", ",")) else ","
                    trailing = "," if prefix.endswith(",") else ""
                    new_raw = prefix + sep + "\n" + entry + trailing + "\n" + raw[idx:]
                    with open(pjs, "w", encoding="utf-8", newline="") as f:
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
        if os.path.isfile(pjs):
            with open(pjs, "r", encoding="utf-8", newline="") as f:
                raw = f.read()
            if f'"{PLUGIN_NAME}"' in raw:
                # Undo only the inserted entry, including its nested parameters object.
                # If another plugin was appended, keep the separator between neighbours.
                new_raw = re.sub(
                    r'(?P<left>,)?(?:\r?\n)?[ \t]*\{\s*"name"\s*:\s*"NextTransLoader"'
                    r'(?:[^{}]|\{[^{}]*\})*\}(?P<right>[ \t]*,)?(?:\r?\n)?',
                    lambda m: "," if m['left'] and m['right'] else "",
                    raw,
                )
                with open(pjs, "w", encoding="utf-8", newline="") as f:
                    f.write(new_raw)
                removed.append("removed NextTransLoader from plugins.js")
        if os.path.exists(bak):
            os.remove(bak)
        proj.save_meta(hook_installed=False)
        return {"removed": removed}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        out_path = out_path or proj.mtool_path
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        cache = proj.load_cache()
        mtool, translated, missing = {}, 0, 0
        for src in unique_source_texts(dc, ui):
            dst = cache.get(src)
            if dst is None or validate(src, dst, engine="rpgmaker"):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
