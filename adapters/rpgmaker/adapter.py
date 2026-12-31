"""RPG Maker MV / MZ 引擎适配器：结构化提取地图/公共事件/数据库 + 非侵入式 JS 插件挂载/卸载。"""
import json
import os
import re
import shutil

from adapters.base import EngineAdapter
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.character_cards import merge_cast
from core.library.installations import _make_install_id
from .events import _extract_event_list, _meaningful, _walk_plugin_args, command_shape
from .localization import LanguageData, apply_translations, pair_standard
from .speakers import EventSpeakers
from .tables import TextTables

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


RE_NOTE_TAG = re.compile(r"<(?:desc|help|name|title|subtitle|SG説明|br)\s*[:：]([^<>]+)>", re.I)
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
                save_json(proj.glossary_path, load_json(proj.glossary_path, []))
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
        failures, gaps = [], []
        saved = load_json(proj.glossary_path, [])
        data = LanguageData(game_dir, ddir, failures)
        tables = TextTables(data)
        scenes, ui_items, glossary, speakers, locale = self._standard_data(
            ddir, failures, gaps, tables, bool(data.parallel))
        if data.parallel:
            targets, labels, *_ = self._standard_data(data.parallel, failures, None, None, True)
            pair_standard(scenes, ui_items, targets, labels, data.parallel, speakers)
        tables.finish(scenes, ui_items, speakers)
        plugin_param_count = _extract_plugins_js(jdir, ui_items)

        apply_translations(scenes, ui_items, data, locale, tables.terms)
        glossary.extend(speakers.extra_cards({}))
        glossary = merge_cast(glossary, saved)
        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {"engine": "RPG Maker MV/MZ", "total_scenes": len(scenes), "stats": {"scenes": len(scenes), "ui_text": len(ui_items), "plugin_params": plugin_param_count}, "scenes": scenes})
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": None, "failed_files": failures, "samples": failures[:50],
                                   "unparsed_plugins": len(gaps), "plugin_samples": gaps[:50]})
        return {"characters": len(glossary), "scenes": len(scenes), "ui_items": len(ui_items),
                "plugin_params": plugin_param_count, "failed_count": len(failures)}

    @staticmethod
    def _standard_data(ddir, failures, gaps, tables, paired):
        scenes, ui_items = [], []

        def read_data(fn, fallback):
            try:
                data = load_json(os.path.join(ddir, fn), fallback)
                if not isinstance(data, type(fallback)):
                    raise ValueError('数据根节点类型错误')
                return data
            except (OSError, ValueError, RecursionError) as exc:
                file = fn if tables else os.path.join(os.path.basename(ddir), fn)
                failures.append(dict(file=file, reason=str(exc)))
                return fallback

        glossary = []
        faces = {}
        actors_data = read_data('Actors.json', [])
        speakers = EventSpeakers(actors_data, tables.characters if tables else {})

        def add_event(commands, file, sid, label, **metadata):
            if not commands:
                return
            if not isinstance(commands, list) or any(
                    not isinstance(cmd, dict) or not isinstance(cmd.get('parameters') or [], list) for cmd in commands):
                failures.append(dict(file=file, reason=f'{sid} 指令列表格式错误'))
                return
            entries = []
            literals = _extract_event_list(commands, sid, entries, faces, gaps, speakers,
                                           tables=tables, event_name=metadata.get('event_name'))
            if entries or literals:
                scenes.append(dict(scene_id=sid, file=file, label=label or sid, entries=entries,
                                   count=len(entries), literal_choices=literals, **metadata))
                if paired:
                    scenes[-1]['_shape'] = tuple(command_shape(commands))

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
                        if not isinstance(pg, dict):
                            continue
                        label = f"ev{ev.get('id')}_p{pi}"
                        add_event(pg.get('list'), fn, f'{fn}::{label}', label, event_name=ev.get('name'))

        for it in read_data('MapInfos.json', []):
            # The editor map tree is not the in-game displayName. Keep plain legacy label lists.
            if not isinstance(it, dict) or {'parentId', 'scrollX', 'scrollY', 'expanded'} & it.keys():
                continue
            if (_meaningful(it.get('name'))
                    and not re.search(r'MAP(?:[0-9]+|START)|(?:演出|测试|回忆)专用|イベントテスト', it['name'], re.I)):
                ui_items.append(dict(id=f"MapInfos.json:{it.get('id', 0)}", file='MapInfos.json',
                                     type='map_info', editor_only=True, text=it['name'], dst=''))

        common_events = read_data('CommonEvents.json', [])
        for ev in common_events:
            if isinstance(ev, dict):
                sid = f"CommonEvents.json::ce{ev.get('id')}"
                add_event(ev.get('list'), 'CommonEvents.json', sid, ev.get('name'))

        for tr in read_data('Troops.json', []):
            if not isinstance(tr, dict):
                continue
            for pi, pg in enumerate(tr.get("pages") or []):
                if not isinstance(pg, dict):
                    continue
                sid = f"Troops.json::tr{tr.get('id')}_p{pi}"
                add_event(pg.get('list'), 'Troops.json', sid, tr.get('name'))

        if tables and tables.menu_ids:
            for ev in common_events:
                if isinstance(ev, dict) and ev.get('id') in tables.menu_ids and _meaningful(ev.get('name')):
                    ui_items.append(dict(id=f"CommonEvents.json:{ev['id']}:name", file='CommonEvents.json',
                                         type='ui_common_menu', text=ev['name'], dst=''))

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
                    glossary.append({
                        "var": var, "speaker_id": var, "name": it["name"],
                        "aliases": [], "note": str(it.get("profile") or "")[:80], "defined_at": f"Actors.json:{iid}",
                    })
                for fld in fields:
                    val = it.get(fld)
                    if _meaningful(val) and not (fld == 'name' and re.fullmatch(r'[-=─]{2,}.*[-=─]{2,}', val)):
                        ui_items.append({"id": f"{fn}:{iid}:{fld}", "file": fn, "type": f"db_{fld}", "text": val, "dst": ""})
                note_val = it.get("note")
                if isinstance(note_val, str) and "<" in note_val:
                    for ni, nm in enumerate(RE_NOTE_TAG.finditer(note_val)):
                        nt = nm.group(1) if nm[0].lower().startswith(("<sg説明", "<br:")) else nm[1].strip()
                        if _meaningful(nt):
                            ui_items.append({"id": f"{fn}:{iid}:note_{ni}", "file": fn, "type": "db_note_tag", "text": nt, "dst": ""})

        sys_data = read_data('System.json', {})
        if _meaningful(sys_data.get("gameTitle", "")):
            ui_items.append({"id": "System.json:gameTitle", "file": "System.json", "type": "ui_title", "text": sys_data["gameTitle"], "dst": ""})
        terms = sys_data.get('terms') or {}
        if not isinstance(terms, dict) or not isinstance(terms.get('messages') or {}, dict):
            failures.append(dict(file='System.json', reason='系统词条格式错误'))
            terms = {}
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

        return scenes, ui_items, glossary, speakers, sys_data.get('locale', '')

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
