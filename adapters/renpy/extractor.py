"""Ren'Py .rpy 结构化源码提取器（支持立绘属性对话、Character 变体、三引号、局部 label、Python AST 补抓、漏抓自检）。"""
import re
from collections import defaultdict

from adapters.base import is_numeric_choice, is_resource_path

from . import display_text
from .python_text import extract_python_block_strings, phone_signatures, phone_statement

SKIP_DIRS = {"tl", "cache", "saves", "__pycache__"}
UI_ONLY_FILES = {"gui.rpy", "options.rpy", "screens.rpy", "010audio.rpy", "010transforms.rpy"}
RENPY_KEYWORDS = {
    "label", "define", "default", "image", "scene", "show", "hide", "with", "jump", "call", "return",
    "if", "elif", "else", "while", "for", "pass", "menu", "python", "init", "transform", "screen",
    "style", "translate", "play", "stop", "queue", "voice", "sound", "music", "pause", "window",
    "nvl", "camera", "at", "as", "behind", "onlayer", "zorder", "key", "use", "add", "vbox", "hbox",
    "grid", "frame", "fixed", "null", "timer", "action", "sensitive", "hovered", "unhovered", "clicked",
    "drag", "draggroup", "viewport", "bar", "vbar", "hotspot", "hotbar", "imagemap", "modal", "tag",
    "variant", "properties", "text_align", "xpos", "ypos", "xalign", "yalign", "size", "color", "font",
    "outlines", "background", "foreground", "padding", "spacing", "xsize", "ysize", "xysize", "pos",
    "anchor", "align", "offset", "alpha", "zoom", "rotate", "linear", "ease", "easein", "easeout",
    "repeat", "parallel", "block", "choice", "contains", "function", "on", "event",
}

RE_CHAR_DEF = re.compile(
    r'^\s*(?:define\s+)?([A-Za-z_]\w*)\s*=\s*(Dynamic)?Character\s*\(\s*'
    r'(?:(?:_\(\s*)?([\'"])((?:\\.|(?!\3).)*)\3\s*\)?|([A-Za-z_]\w*))'
    r'\s*(?:,.*?)?\)\s*(?:#\s*(.*))?$'
)
RE_NAME_DEFAULT = re.compile(r'^\s*(?:default|define)\s+([A-Za-z_]\w*)\s*=\s*(.*)$')
RE_NAME_INTERPOLATION = re.compile(r'\[([A-Za-z_]\w*)(?:!t)?\]')
RE_ALIAS_DEF = re.compile(r'^\s*define\s+([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\s*(?:#.*)?$')
RE_LABEL = re.compile(r'^\s*label\s+(\.?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*(?:\([^)]*\))?\s*:')
RE_MENU = re.compile(r'^\s*menu(?:\s+(?P<local>\.)?[A-Za-z_]\w*)?\s*(?:(?P<args>\(.*\))\s*)?:')
RE_BRANCH = re.compile(r'^\s*(if|elif|else)\b(.*):')
RE_UI_TEXT = re.compile(r'\b(textbutton|text|tooltip|Notify|renpy\.notify)\s*\(?\s*(?:_\(\s*)?([\'"])((?:\\.|(?!\2).)*)\2')
RE_TRANS_FUNC = re.compile(r'_\(\s*([\'"])((?:\\.|(?!\1).)*)\1\s*\)')
RE_PY_CALL = re.compile(r'\b(?:renpy\.notify|renpy\.input|Notify)\s*\(\s*(?:_\(\s*)?([\'"])((?:\\.|(?!\1).)*)\1(?=\s*[,)])')
RE_QUOTED_ALPHA = re.compile(r'(["\'])(?:\\.|(?!\1).)*[A-Za-z](?:\\.|(?!\1).)*\1')


def unescape_renpy(s):
    return s.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")


def parse_quoted_prefix(s):
    if not s or s[0] not in ('"', "'"):
        return None
    q, i, n = s[0], 1, len(s)
    while i < n:
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == q:
            return unescape_renpy(s[1:i]), s[i + 1:]
        i += 1
    return None


def _continued_speech(lines, line_no, tail):
    """Read a quoted statement across physical lines without swallowing the next statement."""
    fragments = [tail]
    for end in range(line_no, len(lines)):
        line = lines[end].rstrip('\r\n')
        if re.match(r'''\s*(?:label\s|menu\b|(?:if|elif|else)\b|\$|(?:\w+\s+)*["'])''', line):
            break
        fragments.append(line)
        if tail[0] in line:
            parsed = parse_quoted_prefix('\n'.join(fragments))
            if parsed:
                if not parsed[1].strip() or parsed[1].lstrip().startswith('#'):
                    return parsed, end + 1
                break
    return None, line_no


def consume_triple_quoted(lines, line_no, tail):
    q3 = '"""' if tail.startswith('"""') else "'''"
    rest = tail[3:]
    if q3 in rest:
        return unescape_renpy(rest.split(q3, 1)[0]), line_no
    buf, end_l = [rest], line_no
    for k in range(line_no, len(lines)):
        if q3 in lines[k]:
            buf.append(lines[k].split(q3, 1)[0])
            end_l = k + 1
            break
        buf.append(lines[k])
    return unescape_renpy("\n".join(buf).strip()), end_l


def is_meaningful(text):
    t = text.strip()
    c = re.sub(r"\[[^\]]+\]|\{[^}]+\}", "", t).strip()
    return bool(c) and not is_resource_path(c) and not re.fullmatch(r"[\d\s\W_]+", c)


def spoken_name(text):
    """A speaker can call out a substituted name with no other words."""
    plain = re.sub(r'\{[^}]+\}', '', text)
    return bool(re.search(r'\[\w+(?:![cul])?\]', plain) and re.search(r'[!！?？…~]|\.{2,}', plain))


def collect_characters(sources):
    chars, aliases = {}, {}
    defaults = defaultdict(set)
    for rel, lines in sources.items():
        for ln, line in enumerate(lines, 1):
            if assignment := RE_NAME_DEFAULT.match(line):
                literal = parse_quoted_prefix(assignment[2])
                if literal and (not literal[1].strip() or literal[1].lstrip().startswith('#')):
                    defaults[assignment[1]].add(literal[0])
            m = RE_CHAR_DEF.match(line)
            if m:
                var, dynamic, _, name, reference, note = m.groups()
                if reference == 'None':
                    reference = None
                if name and (interpolation := RE_NAME_INTERPOLATION.fullmatch(name)):
                    reference = interpolation[1]
                elif dynamic and name and name.isidentifier():
                    reference = name
                bare_reference = bool(reference and name is None)
                name = name or reference or ''
                chars[var] = {"var": var, "name": unescape_renpy(name or ""), "aliases": [],
                              "note": (note or "").strip(), "defined_at": f"{rel}:{ln}"}
                if reference:
                    chars[var]['name_reference'] = reference
                    if bare_reference:
                        chars[var]['bare_name_reference'] = True
            elif alias := RE_ALIAS_DEF.match(line):
                aliases[alias.group(1)] = alias.group(2)
    # Link DynamicCharacter("aliceName"), thought variants and chat handles only
    # when a matching primary declaration exists. Preserve the raw variable too.
    by_var = {key.casefold(): key for key in chars}
    v2c = dict(chars)
    for var, entry in chars.items():
        dynamic = re.fullmatch(r'(\w+?)(?:Chat)?Name(\d*)', entry['name'])
        if not dynamic:
            continue
        key = dynamic[1] + ('' if 'ChatName' in entry['name'] else dynamic[2])
        primary = by_var.get(key.casefold())
        if primary and re.fullmatch(re.escape(key.rstrip('0123456789')) + r'Name\d*', chars[primary]['name'], re.I):
            entry['canonical'] = primary
            if primary != var:
                chars[primary]['aliases'].append(var)
    for av, tv in aliases.items():
        cur, vis = tv, set()
        while cur in aliases and cur not in vis:
            vis.add(cur)
            cur = aliases[cur]
        if cur in chars:
            chars[cur]["aliases"].append(av)
            v2c[av] = chars[cur]
    for var, entry in chars.items():
        reference = entry.get('name_reference')
        if not reference:
            continue
        values = defaults[reference] - {''}
        if len(values) == 1:
            entry['name'] = next(iter(values))
        elif var.casefold() == 'mc':
            entry['name'] = '主角'
    return chars, v2c


def extract_renpy_game(game_dir, old_glossary=None, *, sources=None, compiled=()):
    translations = None
    if sources is None:
        from .script_index import TranslationTable, script_index
        sources, blobs, _ = script_index(game_dir)
        translations = TranslationTable(game_dir)
        translations.add_sources(sources)
        if translations.needs_identifiers:
            from .rpyc_reader import _unpickle_rpyc_stmts
            for rel, raw in blobs.items():
                if rel[:-1] in sources:
                    translations.index_originals(rel, _unpickle_rpyc_stmts(raw), raw)
    chars, v2c = collect_characters(sources)
    source_vars = set(chars)
    for char in compiled:
        chars.setdefault(char['var'], char)
    for var, char in chars.items():
        v2c.setdefault(var, char)
        for alias in char['aliases']:
            v2c[alias] = char
    for old in old_glossary or ():
        if old.get('var') in chars:
            char = chars[old['var']]
            # Rebuild compiled aliases from current declarations. Manual aliases
            # are applied separately in normalize_cast, including edited cards.
            if old['var'] not in source_vars:
                continue
            for alias in old.get('aliases') or ():
                if alias not in char['aliases']:
                    char['aliases'].append(alias)
                v2c[alias] = char
    from .cast import source_chat_callbacks
    callbacks, continuations = source_chat_callbacks(sources)
    functions = display_text.display_functions(sources)
    commands = functions & {'message', 'last_message'}
    mailbox = display_text.mailbox_layout(sources, commands)
    titles = display_text.title_labels(sources)
    signatures = phone_signatures(sources.values())
    contexts, ui_items, audit_missed = [], [], []
    stats, ui_cnt = defaultdict(int), defaultdict(int)

    def add_ui(rel, ln, kind, txt, suf=""):
        key = f"{rel}:{ln}{suf}"
        n = ui_cnt[key]
        ui_cnt[key] += 1
        ui_items.append({"id": key if n == 0 else f"{key}#{n}", "file": rel, "line": ln, "type": kind, "text": txt, "dst": ""})
        stats["ui_text"] += 1
    def _extract_file(lines, rel):
        cur_lbl = parent_lbl = None
        label_explicit = False
        cur_ents, literals, bstack, skip_until = [], [], [], -1
        py_buf, py_start_ln = [], 0
        mail_positions = set()
        in_translation = False

        def flush_py():
            nonlocal py_buf, py_start_ln
            if py_buf:
                for rel_ln, txt in extract_python_block_strings(py_buf):
                    number = py_start_ln + rel_ln - 1
                    if (number, txt) not in mail_positions:
                        add_ui(rel, number, "python_ast", txt)
                py_buf, py_start_ln = [], 0

        def flush():
            nonlocal cur_ents, literals
            if cur_lbl and (cur_ents or literals):
                # Preserve position IDs and context keys when adding captions or continued speech.
                old_entries = []
                inserted = 0
                for ordinal, entry in enumerate(cur_ents, 1):
                    if entry.pop('inserted_position', False):
                        inserted += 1
                        continue
                    if inserted:
                        entry['position_ordinal'] = ordinal - inserted
                    if not entry.pop('new_dynamic_position', False):
                        old_entries.append(entry)
                if len(old_entries) != len(cur_ents):
                    for i, entry in enumerate(old_entries):
                        entry.update(context_prev_src=old_entries[i - 1]['text'] if i else '',
                                     context_next_src=old_entries[i + 1]['text'] if i + 1 < len(old_entries) else '')
                contexts.append({"scene_id": f"{rel}::{cur_lbl}", "file": rel, "label": cur_lbl,
                                 "label_explicit": label_explicit, "count": len(cur_ents), "entries": cur_ents,
                                 "literal_choices": literals})
            cur_ents, literals = [], []

        def branch_path():
            return " | ".join(d[0] if k == 'menu_arm' else d for _, k, d in bstack if k in ('branch', 'menu_arm'))

        def add_ent(ln, kind, txt, spk_var=None, spk=None):
            nonlocal cur_ents
            br = branch_path()
            e = {"id": f"{rel}:{ln}", "line": ln, "type": kind, "speaker_var": spk_var, "speaker": spk, "text": txt, "dst": ""}
            if br:
                e["branch"] = br
            arm = next((value[1] for _, kind, value in reversed(bstack) if kind == 'menu_arm'), None)
            if arm is not None:
                e['branch_position'] = arm
            cur_ents.append(e)
            stats[kind] += 1

        turn = None
        for ln, raw in enumerate(lines, 1):
            if ln <= skip_until:
                continue
            st = raw.strip()
            if not st or st.startswith("#"):
                if mailbox and py_start_ln:
                    py_buf.append("\n")
                continue
            previous, turn = turn, None
            ind = len(raw) - len(raw.lstrip(" \t"))
            if not ind:
                in_translation = st.startswith('translate ')
            if in_translation:
                continue
            while bstack and ind <= bstack[-1][0]:
                bstack.pop()
            in_py = any(k == "python" for _, k, _ in bstack)
            if not in_py and py_buf:
                flush_py()
            menu = next((value for _, kind, value in reversed(bstack) if kind == "menu"), None)
            in_scr = any(k == "screen" for _, k, _ in bstack)

            if not in_scr and not in_py:
                ml = RE_LABEL.match(raw)
                if ml:
                    flush()
                    lbl = ml.group(1)
                    cur_lbl = f"{parent_lbl}{lbl}" if (lbl.startswith(".") and parent_lbl) else lbl
                    label_explicit = True
                    if not lbl.startswith("."):
                        parent_lbl = lbl
                    if ind == 0:
                        bstack.clear()
                    continue
            if re.match(r"^\s*screen\s+\w+", raw):
                bstack.append((ind, "screen", st)); continue
            if re.match(r"^\s*(init\s+(?:-?\d+\s+)?)?python\b.*:", raw):
                flush_py()
                bstack.append((ind, "python", st))
                py_start_ln = ln + 1
                continue
            if match := RE_MENU.match(raw):
                if not cur_lbl and not ind:
                    cur_lbl = "pre_label"
                # An enclosing plain menu already exposed nested captions to the old parser.
                new_choices = bool(match['args'] or match['local']) and (menu is None or menu[1])
                bstack.append((ind, "menu", (ln, new_choices)))
                continue
            if RE_BRANCH.match(raw) and not in_py and not in_scr:
                bstack.append((ind, "branch", st.rstrip(":"))); continue
            if phone := phone_statement(lines, ln, signatures):
                skip_until, messages = phone
                if in_py:
                    # Keep the enclosing if/else suite and physical line offsets intact.
                    py_buf.append(raw[:ind] + 'pass\n' + '\n' * (skip_until - ln))
                for text in messages:
                    if is_meaningful(text):
                        add_ui(rel, ln, 'message', text)
                continue
            if mailbox and (in_py or st.startswith('$')):
                for field, text in display_text.mailbox_fields(st, functions, mailbox):
                    if text and is_meaningful(text):
                        add_ui(rel, ln, field, text)
                        mail_positions.add((ln, text))
            if st.startswith("$"):
                seen = set()
                for rx, kind in ((RE_PY_CALL, "python_call"), (RE_TRANS_FUNC, "python_i18n")):
                    for m in rx.finditer(st):
                        t = unescape_renpy(m.group(2))
                        if t not in seen and is_meaningful(t):
                            seen.add(t); add_ui(rel, ln, kind, t)
                continue
            if '_p("""' in st or "_p('''" in st:
                q3 = '"""' if '_p("""' in st else "'''"
                t, end_l = consume_triple_quoted(lines, ln, raw[raw.find(q3):])
                skip_until = end_l
                if is_meaningful(t):
                    add_ui(rel, ln, "ui_multiline", t, suf=f"-{end_l}")
                continue
            if rel in UI_ONLY_FILES or in_scr or in_py:
                if in_py:
                    py_buf.append(raw)
                found = False
                if in_scr and st.startswith('label '):
                    caption = parse_quoted_prefix(st[6:].lstrip())
                    if caption and re.match(r'^(?:$|[:#]|[a-zA-Z_])', caption[1].lstrip()) and is_meaningful(caption[0]):
                        add_ui(rel, ln, 'ui_label', caption[0])
                        found = True
                for m in RE_UI_TEXT.finditer(st):
                    t = unescape_renpy(m.group(3))
                    if is_meaningful(t):
                        add_ui(rel, ln, f"ui_{m.group(1).lower()}", t)
                        if mailbox and in_py:
                            mail_positions.add((ln, t))
                        found = True
                if not found:
                    for m in RE_TRANS_FUNC.finditer(st):
                        t = unescape_renpy(m.group(2))
                        if is_meaningful(t):
                            add_ui(rel, ln, "ui_i18n", t)
                continue
            if not cur_lbl:
                if ind or not (st.startswith(('"', "'")) or st.split()[0] in v2c):
                    continue
                cur_lbl = 'pre_label'
            command = st.split(None, 1)
            if titles and command[0] == 'call':
                heading = display_text.title_argument(st, titles)
                if heading and is_meaningful(heading):
                    add_ent(ln, 'narration', heading)
                    cur_ents[-1]['inserted_position'] = True
                    continue
            if command[0] in commands and len(command) == 2:
                literal = parse_quoted_prefix(command[1])
                if literal and not literal[1].strip() and is_meaningful(literal[0]):
                    add_ent(ln, 'message', literal[0])
                    cur_ents[-1]['command'] = command[0]
                else:
                    stats['audit_missed'] += 1
                    audit_missed.append(f'{rel}:{ln}: 动态消息，需复核')
                continue
            if menu and st[0] in ('"', "'"):
                menu_line, new_choices = menu
                p = parse_quoted_prefix(st)
                if p and (p[1].strip().startswith("if ") or p[1].strip().startswith(":")):
                    if is_meaningful(p[0]):
                        add_ent(ln, "choice", p[0])
                        cur_ents[-1].update(choice_group=menu_line, inserted_position=new_choices)
                    elif is_numeric_choice(p[0]):
                        literals.append(dict(id=f'{rel}:{ln}', text=p[0], node=menu_line, position=ln,
                                             before=len(cur_ents), branch=branch_path() or None))
                    bstack.append((ind, 'menu_arm', (st.rsplit(':', 1)[0], ln)))
                    continue
            ms = re.match(r"^([A-Za-z_]\w*)(?:\s+[A-Za-z_@-][\w-]*)*\s*(['\"].*)$", st)
            if ms and ms.group(1) not in RENPY_KEYWORDS and ms.group(1) in v2c:
                sv, tail = ms.groups()
                if tail.startswith(('"""', "'''")):
                    t, skip_until = consume_triple_quoted(lines, ln, tail)
                    p = (t, "")
                else:
                    p = parse_quoted_prefix(tail)
                    if not p:
                        p, skip_until = _continued_speech(lines, ln, tail)
                # Even a filtered emoticon starts a new turn. Only adjacent NVL lines may inherit it.
                if p and sv in callbacks:
                    turn = callbacks[sv], ind, sv
                elif p and previous and previous[:2] == (continuations.get(sv), ind):
                    turn = previous
                natural = p and is_meaningful(p[0])
                if p and (natural or spoken_name(p[0])):
                    char = v2c[sv]
                    actor = char.get('canonical')
                    add_ent(ln, "dialogue", p[0], actor or char['var'], actor or char['name'])
                    cur_ents[-1]['speaker_raw'] = sv
                    if turn and turn[2] != sv:
                        cur_ents[-1]['_cast_target'] = turn[2]
                    if not natural:
                        cur_ents[-1]['inserted_position'] = True
                    if skip_until > ln:
                        cur_ents[-1].update(end_line=skip_until, inserted_position=not tail.startswith(('"""', "'''")))
                    if char.get('bare_name_reference'):
                        cur_ents[-1]['context_speaker'] = '未知人物'
                        if p[1].strip() or tail.startswith(('"""', "'''")):
                            cur_ents[-1]['new_dynamic_position'] = True
                continue
            msp = re.match(r"^(centered|extend)\s+(['\"].*)$", st)
            if msp:
                p = parse_quoted_prefix(msp.group(2))
                if p and is_meaningful(p[0]):
                    add_ent(ln, msp.group(1), p[0])
                continue
            if st.startswith(('"""', "'''")):
                t, skip_until = consume_triple_quoted(lines, ln, st)
                if is_meaningful(t):
                    add_ent(ln, "narration", t)
                continue
            if st[0] in ('"', "'"):
                p = parse_quoted_prefix(st)
                if not p:
                    p, skip_until = _continued_speech(lines, ln, st)
                if p:
                    rs = p[1].strip()
                    if rs and rs[0] in ('"', "'"):
                        p2 = parse_quoted_prefix(rs)
                        if p2 and is_meaningful(p2[0]):
                            add_ent(ln, "dialogue", p2[0], None, p[0])
                        continue
                    if not rs.endswith(":") and is_meaningful(p[0]):
                        add_ent(ln, "narration", p[0])
                        if skip_until > ln:
                            cur_ents[-1].update(end_line=skip_until, inserted_position=True)
                    continue
            if ms and ms[1] not in RENPY_KEYWORDS and ms[1] not in ('message', 'last_message'):
                literal = parse_quoted_prefix(ms[2])
                if (literal and re.fullmatch(r'(?:id\s+[\w.]+)?', literal[1].strip()) and is_meaningful(literal[0])
                        and not re.fullmatch(r'#[a-fA-F0-9]{3,8}', literal[0]) and not ms[1].startswith(('hover_', 'idle_', 'selected_'))):
                    add_ent(ln, 'dialogue', literal[0], ms[1])
                    cur_ents[-1].update(speaker_raw=ms[1], speaker_known=False)
                    if literal[1].strip():
                        cur_ents[-1]['inserted_position'] = True
                        continue
            if st.split(None, 1)[0].rstrip(":") not in RENPY_KEYWORDS and RE_QUOTED_ALPHA.search(st):
                stats["audit_missed"] += 1
                if len(audit_missed) < 100:
                    audit_missed.append(f"{rel}:{ln}: {st[:120]}")
        flush_py()
        flush()

    for rel, lines in sorted(sources.items()):
        _extract_file(lines, rel)
        for ln, name in display_text.character_names(lines):
            if is_meaningful(name) and not any(e['file'] == rel and e['line'] == ln and e['text'] == name for e in ui_items):
                add_ui(rel, ln, 'character_name', name)
    old_g = {g.get("var"): g for g in (old_glossary or [])}
    glossary = [{
        "var": c["var"], "name": c["name"],
        "zh": old_g.get(c["var"], {}).get("zh", ""),
        "style": old_g.get(c["var"], {}).get("style", ""),
        "relations": old_g.get(c["var"], {}).get("relations", ""),
        "aliases": c["aliases"], "note": old_g.get(c["var"], {}).get("note") or c["note"], "defined_at": c["defined_at"],
    } for c in chars.values()]
    result = {
        "glossary": glossary,
        "contexts": {"engine": "Ren'Py", "total_scenes": len(contexts), "stats": dict(stats), "scenes": contexts},
        "ui": {"count": len(ui_items), "items": ui_items},
        "audit": {"missed_count": stats.get("audit_missed", 0), "samples": audit_missed},
    }
    if translations:
        result['audit']['tl_imported'] = translations.apply(sources, result)
    return result
