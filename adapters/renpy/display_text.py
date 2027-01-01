"""Recognize display helpers in source scripts without executing Python or Ren'Py."""
import ast
import re
import textwrap

_TITLE_LABEL = re.compile(r'label\s+(\w+)\s*\(\s*(\w+)\s*\)\s*:\s*(?:#.*)?$')
_CENTERED = re.compile(r'''centered\s+(["'])(?:\{[^{}]*\})*\[(\w+)(?:!t)?\](?:\{[^{}]*\})*\1\s*(?:#.*)?$''')
_TITLE_CALL = re.compile(r'call\s+(\w+)\s*(\(.*\))\s*(?:from\s+\w+)?\s*(?:#.*)?$')


def character_names(lines):
    """Static display names only; dynamic references remain in the cast table."""
    for number, line in enumerate(lines, 1):
        code = re.sub(r'^(?:define|default)\s+', '', line.strip())
        if not re.match(r'\w+\s*=\s*Character\s*\(', code):
            continue
        for end in range(number, min(number + 32, len(lines) + 1)):
            if end > number:
                code += '\n' + lines[end - 1].strip()
            try:
                tree = ast.parse(code)
            except SyntaxError as exc:
                if 'never closed' in exc.msg or 'unexpected EOF' in exc.msg:
                    continue
                break
            except (ValueError, RecursionError):
                break
            if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
                break
            call = tree.body[0].value
            if not isinstance(call, ast.Call) or any(k.arg is None or k.arg == 'dynamic'
                    and not (isinstance(k.value, ast.Constant) and k.value.value is False) for k in call.keywords):
                break
            name = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == 'name'), None)
            if (isinstance(name, ast.Call) and isinstance(name.func, ast.Name)
                    and name.func.id == '_' and len(name.args) == 1 and not name.keywords):
                name = name.args[0]
            if value := _string(name):
                yield number, value
            break


def title_labels(sources):
    """Only a one-argument label visibly forwarding its parameter to centered."""
    labels = {}
    for lines in sources.values():
        for index, line in enumerate(lines):
            if not (header := _TITLE_LABEL.fullmatch(line.rstrip())):
                continue
            name, parameter = header.groups()
            for body in lines[index + 1:index + 33]:
                statement = body.strip()
                if not statement or statement.startswith('#'):
                    continue
                if not body[0].isspace():
                    break
                if statement.startswith(('scene ', 'with ', 'pause ')):
                    continue
                if (center := _CENTERED.fullmatch(statement)) and center[2] == parameter:
                    labels[name] = parameter
                break
    return labels


def title_argument(statement, labels):
    match = _TITLE_CALL.fullmatch(statement)
    if not match or match[1] not in labels:
        return None
    try:
        call = ast.parse(match[1] + match[2], mode='eval').body
    except (SyntaxError, ValueError, RecursionError):
        return None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != match[1]:
        return None
    if len(call.args) == 1 and not call.keywords:
        value = call.args[0]
    elif not call.args and len(call.keywords) == 1 and call.keywords[0].arg == labels[match[1]]:
        value = call.keywords[0].value
    else:
        return None
    return _string(value)


def display_functions(sources):
    # Parse only the definition, never import the script or evaluate its expressions.
    found = set()
    for lines in sources.values():
        for i, line in enumerate(lines):
            if not re.match(r'^\s*def (last_message|message|write|make_window|fake_message)\s*\(', line):
                continue
            indent = len(line) - len(line.lstrip())
            end = i + 1
            while end < len(lines) and end <= i + 200:
                raw = lines[end]
                if raw.strip() and len(raw) - len(raw.lstrip()) <= indent:
                    break
                end += 1
            try:
                fn = ast.parse(textwrap.dedent(''.join(lines[i:end]))).body[0]
            except (SyntaxError, ValueError, RecursionError):
                continue
            if not isinstance(fn, ast.FunctionDef) or not fn.args.args:
                continue
            index = 2 if fn.name == 'fake_message' else 0
            if len(fn.args.args) <= index:
                continue
            param = fn.args.args[index].arg
            for statement in fn.body:
                if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
                    continue
                call = statement.value
                if (isinstance(call.func, ast.Attribute) and call.func.attr == 'text'
                        and isinstance(call.func.value, ast.Name) and call.func.value.id == 'ui'
                        and call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == param):
                    found.add(fn.name)
    return found


# Older BBS scripts store routing suffixes inside the subject itself. Infer
# the presentation rule only from the actual display expression in the script.
_MAIL_TITLE = re.compile(
    r'''\s*ui\.text\(\s*\w+\[0\]\.split\(["']\^["']\)\[0\]\.strip\(["']1234567890["']\)\s*[,)]'''
)
_MAIL_STATEMENT = re.compile(
    r'(?:bbs\[\w+\]\.(?:queue|store|stored)\b|messages\b|BBS_NAMES\b|SONGS\b|notepad\b|'
    r'(?:fake_message|system_message|make_window|write|ui\.text(?:button)?)\s*\()'
)


def has_mailbox(sources, functions):
    return 'message' in functions and any(_MAIL_TITLE.match(line) for lines in sources.values() for line in lines)


def mailbox_layout(sources, functions):
    if not has_mailbox(sources, functions):
        return {}
    source = ''.join(line for lines in sources.values() for line in lines if not line.lstrip().startswith('#'))
    return dict(subject=True, sender=bool(re.search(r'ui\.text\(\s*\w+\[1\]\s*[,)]', source)),
                attachment=bool(re.search(r'ui\.text\([^\n]*current_label\[2\]\[1\]', source)),
                boards='BBS_NAMES[open_bbs]' in source, songs='ui.text(SONGS[current_song]' in source,
                notepad='for i in notepad[notepad_screen]:' in source)


def _string(expr):
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    return None


def _subject(expr):
    if value := _string(expr):
        return value.split('^', 1)[0].strip('1234567890')
    return None


def _record_subject(record):
    if isinstance(record, ast.Tuple) and 2 <= len(record.elts) <= 3:
        return _subject(record.elts[0])
    return None


def _fragments(expr):
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        yield from _fragments(expr.left)
        yield from _fragments(expr.right)
    elif value := _string(expr):
        yield value


def _board(expr):
    return isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Name) and expr.value.id == 'bbs'


def mailbox_fields(statement, functions, layout=None):
    """Read static fields with display evidence; never read credentials or payloads."""
    layout = layout or {}
    code = statement.removeprefix('$').strip()
    if not _MAIL_STATEMENT.match(code):
        return
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return
    if len(tree.body) != 1:
        return
    node = tree.body[0]

    def record_fields(record):
        yield 'mail_subject', _record_subject(record)
        if isinstance(record, ast.Tuple) and len(record.elts) >= 2:
            if layout.get('sender'):
                yield 'mail_sender', _string(record.elts[1])
            if layout.get('attachment') and len(record.elts) == 3:
                attachment = record.elts[2]
                if isinstance(attachment, ast.Tuple) and len(attachment.elts) == 2:
                    yield 'mail_attachment_label', _string(attachment.elts[1])

    if isinstance(node, ast.AugAssign) and not isinstance(node.op, ast.Add):
        return
    if isinstance(node, (ast.Assign, ast.AugAssign)):
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Dict):
            if target.id == 'BBS_NAMES' and layout.get('boards'):
                for value in node.value.values:
                    yield 'mail_board', _string(value)
            elif target.id == 'SONGS' and layout.get('songs'):
                for value in node.value.values:
                    if isinstance(value, ast.Tuple) and len(value.elts) == 2:
                        for part in value.elts:
                            yield 'ui_song', _string(part)
            elif target.id == 'notepad' and layout.get('notepad'):
                for key in node.value.keys:
                    yield 'ui_notepad_tab', _string(key)
        if (layout.get('notepad') and isinstance(target, ast.Subscript)
                and isinstance(target.value, ast.Name) and target.value.id == 'notepad'
                and _string(target.slice) == 'Phone #s' and isinstance(node.value, ast.List)):
            for value in node.value.elts:
                yield 'ui_notepad', _string(value)
    if isinstance(node, (ast.Assign, ast.AugAssign)) and isinstance(node.value, ast.List):
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        inbox = isinstance(target, ast.Name) and target.id == 'messages'
        stored = isinstance(target, ast.Attribute) and target.attr == 'stored' and _board(target.value)
        if inbox or stored:
            for record in node.value.elts:
                yield from record_fields(record)
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call) or not node.value.args:
        return
    call = node.value
    fn = call.func
    if isinstance(fn, ast.Attribute):
        if isinstance(fn.value, ast.Name) and fn.value.id == 'ui' and fn.attr in ('text', 'textbutton'):
            if isinstance(call.args[0], ast.BinOp):
                parts = list(_fragments(call.args[0]))
                # The existing UI scanner already emits the leading literal.
                if re.match(r'''ui\.text(?:button)?\(\s*["']''', code):
                    parts = parts[1:]
                for part in parts:
                    yield 'ui_python_fragment', part
        elif fn.attr in ('store', 'queue') and _board(fn.value) and len(call.args) >= 2:
            yield from record_fields(ast.Tuple(elts=call.args[:3]))
        elif fn.attr == 'append' and isinstance(fn.value, ast.Name) and fn.value.id == 'messages':
            yield from record_fields(call.args[0])
        elif (layout.get('notepad') and fn.attr == 'append' and isinstance(fn.value, ast.Subscript)
                and isinstance(fn.value.value, ast.Name) and fn.value.value.id == 'notepad'
                and _string(fn.value.slice) == 'Phone #s'):
            yield 'ui_notepad', _string(call.args[0])
    elif isinstance(fn, ast.Name):
        if fn.id != 'system_message' and fn.id not in functions:
            return
        if fn.id == 'fake_message' and len(call.args) >= 3:
            yield 'mail_subject', _string(call.args[0])
            if layout.get('sender'):
                yield 'mail_sender', _string(call.args[1])
            for value in _fragments(call.args[2]):
                yield 'mail_body', value
        elif fn.id in ('system_message', 'make_window', 'write'):
            for value in _fragments(call.args[0]):
                yield 'ui_python', value
