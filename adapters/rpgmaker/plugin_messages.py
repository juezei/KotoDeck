"""Literal message constructors in enabled MZ data plugins. Never evaluate JS."""
import json
import os
from pathlib import Path
import re

from .events import _plugin_text, _walk_plugin_args

_CLASS = re.compile(r'(?m)^\s*class\s+(\w+)\s*\{[^{}]{0,512}?\bconstructor\s*\(([^()]{1,2048})\)')
_NEW = re.compile(r'^\s*\w+(?:\[\d+\]\s*=\s*|\.push\(\s*)new\s+(\w+)\s*\((.*)\)\s*;?\s*$')
_ARGUMENT = re.compile(r'''\s*(?:(["'])((?:\\.|(?!\1)[^\\])*)\1|-?\d+(?:\.\d+)?|true|false|null)\s*(,|$)''')
_MESSAGE = re.compile(r's(?:Message\d*|EventMessage|Message[A-Z]\w*|Text\d+)$')
_UI = {'sTitle', 'sHint', 'sDispName'}
_ESCAPES = {'n': '\n', 'r': '\r', 't': '\t'}


def _arguments(source):
    values = []
    pos = 0
    while pos < len(source) and len(values) < 128:
        match = _ARGUMENT.match(source, pos)
        if not match:
            return []
        value = re.sub(r'\\(.)', lambda m: _ESCAPES.get(m[1], m[1]), match[2] or '')
        values.append(value)
        pos = match.end()
    return values if pos == len(source) else []


def _rows(script, file, speakers, ui):
    schemas = {}
    for name, args in _CLASS.findall(script):
        fields = [arg.partition('=')[0].strip() for arg in args.split(',')]
        if any(_MESSAGE.fullmatch(field) or field in _UI for field in fields):
            schemas[name] = fields
    if not schemas:
        return
    for number, line in enumerate(script.splitlines(), 1):
        if len(line) > 16384 or not (match := _NEW.match(line)) or match[1] not in schemas:
            continue
        args = match[2].removesuffix(')') if '.push(' in line[:match.start(1)] else match[2]
        values = dict(zip(schemas[match[1]], _arguments(args)))
        speaker = values.get('sSpeaker')
        if match[1].endswith('_RoadText'):
            speaker = values.pop('sText01', '')
        for field, text in values.items():
            if not text or not _plugin_text(text):
                continue
            address = f'{file}:{number}:{field}'
            if field in _UI:
                ui.append(dict(id=address, file=file, type='plugin_text', line=number, text=text, dst=''))
            elif _MESSAGE.fullmatch(field):
                entry = dict(id=address, line=number, node=[number, field], type='dialogue', text=text, dst='')
                speakers.annotate(entry, speaker, False)
                yield entry


def plugin_scenes(jdir, plugins, speakers, ui):
    for plugin in plugins:
        if not isinstance(plugin, dict) or not plugin.get('status'):
            continue
        name = str(plugin.get('name') or '')
        if not re.fullmatch(r'[\w-]+_data', name, re.I):
            continue
        path = Path(jdir, 'plugins', name + '.js')
        if not path.is_file() or path.stat().st_size > 16 << 20:
            continue
        file = 'js/plugins/' + path.name
        script = path.read_text(encoding='utf-8-sig', errors='replace')
        entries = list(_rows(script, file, speakers, ui))
        if entries:
            yield dict(scene_id=file, file=file, label=name, entries=entries, count=len(entries))


RE_PLUGINS_JS_ARR = re.compile(r"var\s+\$plugins\s*=\s*(\[[\s\S]*\])\s*;?\s*$")


def _decoded(value, expected):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return expected()
    return value if isinstance(value, expected) else expected()


def _visu_labels(params):
    # VisuMZ serializes each struct separately. Only read known display fields,
    # including the quoted note, never JS callbacks, key codes or identifiers.
    gold = _decoded(params.get('Gold:struct'), dict)
    yield gold.get('GoldOverlap:str')
    keyboard = _decoded(params.get('KeyboardInput:struct'), dict)
    if keyboard.get('EnableNameInput:eval') not in ('false', False):
        yield _decoded(keyboard.get('NameInputMessage:eval'), str)
        yield keyboard.get('Keyboard:str')
        yield keyboard.get('Manual:str')
    buttons = _decoded(params.get('ButtonAssist:struct'), dict)
    if buttons.get('Enable:eval') not in ('false', False):
        for action in ('Ok', 'Cancel', 'SwitchActor'):
            yield buttons.get(action + 'Text:str')
    layout = _decoded(params.get('MenuLayout:struct'), dict)
    title = _decoded(layout.get('Title:struct'), dict)
    yield title.get('DocumentTitleFmt:str')
    yield title.get('Subtitle:str')
    for key, value in _decoded(params.get('Param:struct'), dict).items():
        if re.fullmatch(r'[XS]ParamVocab\d:str', key):
            yield value
    for item in _decoded(params.get('CustomParam:arraystruct'), list):
        yield _decoded(item, dict).get('ParamName:str')


def extract_plugins_js(jdir: str, ui_items: list, scenes=None, speakers=None) -> int:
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
    except (ValueError, RecursionError):
        return 0
    if not isinstance(plugins, list):
        return 0
    if scenes is not None:
        scenes.extend(plugin_scenes(jdir, plugins, speakers, ui_items))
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
        if pname == 'VisuMZ_0_CoreEngine':
            p_texts.extend(v for v in _visu_labels(params) if isinstance(v, str) and _plugin_text(v.strip()))
        if pname == 'TinyGetInfoWndMZ':
            # Only the notification templates and currency label are displayed.
            for field, switch in (('textGainItem', None), ('textLoseItem', 'Display Loss'),
                                  ('wordMoney', 'Display Money')):
                if switch and params.get(switch) in ('false', False):
                    continue
                value = params.get(field)
                if isinstance(value, str) and _plugin_text(value.strip()):
                    p_texts.append(value)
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
