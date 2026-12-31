"""MV/MZ event commands and plugin text shared by original and localized data."""
import json
import re

from adapters.base import is_resource_path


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
_WINDOW = re.compile(r"""\bTalkWinCng\s*\(\s*['"]([男女ナ])['"]\s*\)""")
_BUBBLE = re.compile(r'<ActiveMessage\s*[:：]\s*([^<>]+)>', re.I)
_CONDITIONS = re.compile(r'^(?:(?:if|en)\((?:[^()]|\([^()]*\))*\)\s*|<<[^<>]+>>\s*)+', re.I)
_REACTION = re.compile(r'[…！？!?♡♥♪]|[.．･・]{2,}|[~～]{2,}')
_BUBBLE_LABEL = re.compile(r'\\pop\[[\d, -]+\].*?【\d+】', re.I)


def visible_message(text):
    if not isinstance(text, str):
        return False
    if _meaningful(text):
        return True
    # A reaction or a room number can be the whole message. Ignore wait-only events.
    plain = re.sub(r'\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^{}]', '', text)
    return bool(_REACTION.search(plain) or _BUBBLE_LABEL.search(text))


def command_shape(commands):
    """Translation can change strings, but must preserve branch and choice positions."""
    for cmd in commands:
        code = cmd.get('code')
        params = cmd.get('parameters') or []
        width = len(params[0]) if code == 102 and params and isinstance(params[0], list) else None
        yield code, cmd.get('indent', 0), width


def _plugin_text(value):
    return (_meaningful(value) and not is_resource_path(value)
            and not re.fullmatch(r'[a-zA-Z0-9]+(?:_\w+)+|auto|true|false', value, re.ASCII | re.I))


def _walk_plugin_args(obj, out):
    """递归扫描 MZ code 357 插件指令参数，按白名单键名提取自然语言文本。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k or "").strip().lower()
            if isinstance(v, str):
                vs = v.strip()
                if vs.startswith(("{", "[")) and vs.endswith(("}", "]")):
                    try:
                        nested = json.loads(vs)
                    except (ValueError, RecursionError):
                        nested = None
                    if isinstance(nested, (dict, list)):
                        _walk_plugin_args(nested, out)
                        continue
                if kl in PLUGIN_TEXT_KEYS and _plugin_text(vs):
                    out.append(vs)
            elif isinstance(v, (dict, list)):
                _walk_plugin_args(v, out)
    elif isinstance(obj, list):
        for it in obj:
            _walk_plugin_args(it, out)


def _extract_event_list(cmds, scene_id, entries, faces=None, gaps=None, speakers=None, *, tables=None, event_name=None):
    literals = []
    start = 0
    speaker = None
    face = None
    scroll = False
    window = pending_window = None
    buf = []

    def flush_buf(idx):
        nonlocal buf
        if buf:
            txt = "\n".join(buf)
            if visible_message(txt):
                entry = {"id": f"{scene_id}:{idx}", "node": start,
                         "type": "dialogue" if speaker or (face and face[0]) else "narration",
                         "speaker_var": speaker, "speaker": speaker, "text": txt, "dst": ""}
                if scroll:
                    entry['raw_type'] = '405'
                if face and face[0]:
                    entry['face'] = list(face)
                if speakers:
                    speakers.annotate(entry, speaker, scroll, window=window, event_name=event_name,
                                      face_name=(faces or {}).get(face))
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
            speaker = spk or ((faces or {}).get(face) if not speakers else None)
            window, pending_window = pending_window, None
            start = idx
        elif code == 105:
            flush_buf(idx)
            speaker = None
            face = None
            window = pending_window = None
            scroll = True
            start = idx
        elif code in (401, 405):
            if params and isinstance(params[0], str):
                scroll = code == 405
                buf.append(params[0])
        elif code == 102:
            flush_buf(idx)
            for ci, raw in enumerate(params[0] if params and isinstance(params[0], list) else []):
                if not isinstance(raw, str):
                    continue
                ch = _CONDITIONS.sub('', raw)
                if visible_message(ch):
                    entries.append({"id": f"{scene_id}:{idx}#c{ci}", "type": "choice", "node": idx,
                                    "speaker_var": None, "speaker": None, "text": ch, "dst": ""})
                    if ch != raw:
                        entries[-1]['raw_text'] = raw
                elif ch.strip().isdecimal():
                    literals.append(dict(id=f'{scene_id}:{idx}#c{ci}', text=ch, node=idx, before=len(entries)))
        elif code in (320, 324, 325):
            flush_buf(idx)
            if len(params) > 1 and isinstance(params[1], str) and _meaningful(params[1]):
                entries.append({"id": f"{scene_id}:{idx}#cmd{code}", "type": "ui_rename",
                                "speaker_var": None, "speaker": None, "text": params[1], "dst": ""})
        elif code in (108, 408):
            flush_buf(idx)
            if params and isinstance(params[0], str):
                for number, match in enumerate(_BUBBLE.finditer(params[0])):
                    text = match[1].strip()
                    if _meaningful(text):
                        entries.append(dict(id=f'{scene_id}:{idx}#bubble{number}', node=idx, type='message',
                                            raw_type='ActiveMessage', text=text, dst=''))
        elif code == 356:
            flush_buf(idx)
            before = len(entries)
            # MV 插件指令：params = ["CommandName arg1 ..."]，提取带引号的文本或 D_TEXT 类显示文本
            if params and isinstance(params[0], str):
                raw_cmd = params[0].strip()
                parts = raw_cmd.split(None, 1)
                if len(parts) == 2:
                    cname, arg_str = parts[0].lower(), parts[1].strip()
                    if cname == 'addcommoneventmenu' and tables and arg_str.isdecimal():
                        tables.menu_ids.add(int(arg_str))
                        continue
                    if cname in ("d_text", "show_text", "message", "msg", "addtext", "notify", "ticker", "popup", "実績"):
                        if _plugin_text(arg_str):
                            entries.append({"id": f"{scene_id}:{idx}#p356_0", "type": "plugin_text",
                                            "speaker_var": None, "speaker": None, "text": arg_str, "dst": ""})
                    else:
                        for mi, qm in enumerate(re.finditer(r'(["\'])((?:\\.|(?!\1).){2,})\1', arg_str)):
                            val = qm.group(2).strip()
                            if _plugin_text(val):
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
                if match := _WINDOW.search(params[0]):
                    pending_window = match[1]
                if tables:
                    tables.resolve(params[0], scene_id, idx, entries, speakers)
                for mi, m in enumerate(RE_SCRIPT_MSG.finditer(params[0])):
                    val = m.group(2).replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
                    if _meaningful(val):
                        entries.append({"id": f"{scene_id}:{idx}#scr_{mi}", "type": "script_msg",
                                        "speaker_var": None, "speaker": None, "text": val, "dst": ""})
        else:
            flush_buf(idx)
    flush_buf(len(cmds or []))
    return literals
