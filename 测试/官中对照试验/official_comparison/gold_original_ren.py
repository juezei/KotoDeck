"""Independent original positions for the three loose-script Ren'Py editions.

RPC2 carries the modern say/menu tree. Source supplies screen literals and
prompts. Digital 6.10 uses mailbox records and Python UI calls instead of
screens. Only static fields are evidence, never computed text or attachments.
"""
import ast
import re
from pathlib import Path

from gold_renpy import _LITERAL, _logical_lines, _python_literal, _renpy_literal
from gold_scripts import _script

_SCREEN = re.compile(rf'(?:text|textbutton|label)\s+(r?{_LITERAL})')
_CALL = re.compile(rf'(?<![\w.])(_|Character|renpy\.input|titulo_capitulo)\s*\(\s*(r?{_LITERAL})')
_LETTER = re.compile(rf'(?:last_)?message\s+({_LITERAL})')


def _row(file, line, group, text, index=0):
    return {
        'position': f'{file}:{line}:{group}:{index}', 'file': file, 'api_position': line,
        'reference_group': group, 'src': text, 'dst': '',
    }


def _compiled_rows(path):
    file = path.with_suffix('.rpy').name
    for index, (kind, node) in enumerate(_script(path.read_bytes())):
        if kind == 'Menu':
            # Menu.items also holds the prompt, whose branch is None.
            for item, (caption, _, branch) in enumerate(node.items):
                if caption.strip():
                    role = 'narration' if branch is None else 'choice'
                    yield dict(_row(file, node.linenumber, role, caption, f'{index}.{item}'), kind=role)
        elif kind in ('Say', 'TranslateSay', 'Translate'):
            for part, say in enumerate(node.block if kind == 'Translate' else [node]):
                if type(say).__name__ not in ('Say', 'TranslateSay') or not say.what.strip():
                    continue
                speaker = getattr(say, 'who', None)
                role = 'dialogue' if speaker and speaker != 'centered' else 'narration'
                row = _row(file, say.linenumber, role, say.what, f'{index}.{part}')
                if role == 'dialogue':
                    row.update(speaker=speaker, speaker_field='speaker_id')
                yield dict(row, kind=role)


def _modern_fields(source, key):
    screen = None
    for line, indent, statement in _logical_lines(source):
        if screen is not None and indent <= screen:
            screen = None
        if statement.startswith('screen '):
            screen = indent
        if screen is not None and (match := _SCREEN.match(statement)):
            yield line, 'screen', _python_literal(match[1])
        if '(' not in statement:
            continue
        spans = [token.span() for token in re.finditer(_LITERAL, statement)]
        for match in _CALL.finditer(statement):
            if any(a <= match.start() < b for a, b in spans):
                continue
            group = {'_': 'strings', 'Character': 'character', 'renpy.input': 'prompt',
                     'titulo_capitulo': 'chapter'}[match[1]]
            if group == 'chapter' and (key != 'charlie' or not statement.startswith('call ')):
                continue
            yield line, group, _python_literal(match[2])


def _string(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _subject(node):
    # The mailbox renders the part before ^ and strips disambiguating digits.
    value = _string(node)
    if value:
        return value.partition('^')[0].strip('1234567890')
    return None


def _literal_parts(node):
    # Credits interpolate player names via +. Keep the actual fragments, never
    # replace variable expressions with invented Ren'Py placeholders.
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _literal_parts(node.left)
        yield from _literal_parts(node.right)
    elif value := _string(node):
        yield value


def _mail_fields(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign)) and isinstance(node.value, ast.List):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if ast.unparse(target) == 'messages' or ast.unparse(target).endswith('.stored'):
                for entry in node.value.elts:
                    if isinstance(entry, ast.Tuple) and len(entry.elts) >= 2:
                        yield 'subject', _subject(entry.elts[0])
        if not isinstance(node, ast.Call) or not node.args:
            continue
        function = ast.unparse(node.func)
        first = node.args[0]
        if function == 'fake_message' and len(node.args) >= 3:
            yield 'subject', _string(first)
            for part in _literal_parts(node.args[2]):
                yield 'letter', part
        elif function == 'messages.append' and isinstance(first, ast.Tuple) and first.elts:
            yield 'subject', _subject(first.elts[0])
        elif re.fullmatch(r'bbs\[\w+\]\.(store|queue)', function):
            yield 'subject', _subject(first)
        elif function == 'write':
            yield 'credits', _string(first)
        elif function in ('input', 'system_message', 'yesno', 'ui.text', 'ui.textbutton', 'make_window'):
            yield 'interface', _string(first)


def _digital_fields(source):
    for line, _, statement in _logical_lines(source):
        if match := _LETTER.fullmatch(statement):
            yield line, 'letter', _renpy_literal(match[1])
            continue
        if '"' not in statement and "'" not in statement:
            continue
        code = statement.removeprefix('$').strip()
        if code.startswith(('if ', 'elif ')) and code.endswith(':'):
            code = code.split(' ', 1)[1][:-1]
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue  # Ren'Py declarations outside Python blocks.
        for group, value in _mail_fields(tree):
            yield line, group, value


def read(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    key = case['id']
    if key not in ('scarlet-041', 'charlie', 'digital'):
        raise ValueError(f'unknown RenPy original case: {key}')
    game = root / 'game'
    sources = sorted(game.glob('*.rpy'))
    if game / 'script.rpy' not in sources:
        raise ValueError(f'{key}: missing source script')
    rows = []
    paths = sources.copy()
    for path in sources:
        source = path.read_text(encoding='utf-8-sig')
        if key == 'digital':
            fields = _digital_fields(source)
        else:
            compiled = path.with_suffix('.rpyc')
            paths.append(compiled)
            rows.extend(_compiled_rows(compiled))
            fields = _modern_fields(source, key)
        for index, (line, group, text) in enumerate(fields):
            if text and any(c.isalpha() for c in re.sub(r'\{[^}]*\}|\[[^\]]*\]', '', text)):
                rows.append(_row(path.name, line, group, text, index))
    return rows, paths


def read_visible_constants(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    """Append-only audit beyond the frozen denominator; leave old counts intact.

    Digital's UI renders sender/attachment labels, board and song names and
    notepad tabs from data. These positions were absent from the first pass.
    Payloads, passwords and generated strings are never inferred.
    """
    baseline, paths = read(case, root)
    if case['id'] != 'digital':
        return [], paths
    known = {(r['file'], r['api_position'], r['src']) for r in baseline}
    rows = []

    def record(entry):
        if not isinstance(entry, ast.Tuple) or len(entry.elts) < 2:
            return
        yield 'sender', _string(entry.elts[1])
        if len(entry.elts) == 3 and isinstance(entry.elts[2], ast.Tuple) and len(entry.elts[2].elts) == 2:
            yield 'attachment', _string(entry.elts[2].elts[1])

    def fields(tree):
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                name = ast.unparse(target)
                if isinstance(node.value, ast.Dict):
                    if name == 'BBS_NAMES':
                        for value in node.value.values:
                            yield 'board', _string(value)
                    elif name == 'SONGS':
                        for value in node.value.values:
                            if isinstance(value, ast.Tuple):
                                for part in value.elts:
                                    yield 'song', _string(part)
                    elif name == 'notepad':
                        for key in node.value.keys:
                            yield 'notepad', _string(key)
                if isinstance(node.value, ast.List):
                    if name == 'messages' or re.fullmatch(r'bbs\[\w+\]\.stored', name):
                        for entry in node.value.elts:
                            yield from record(entry)
                    elif name == "notepad['Phone #s']":
                        for value in node.value.elts:
                            yield 'notepad', _string(value)
            if not isinstance(node, ast.Call) or not node.args:
                continue
            function = ast.unparse(node.func)
            if re.fullmatch(r'bbs\[\w+\]\.(store|queue)', function):
                yield from record(ast.Tuple(elts=node.args[:3]))
            elif function == 'messages.append':
                yield from record(node.args[0])
            elif function == 'fake_message' and len(node.args) >= 3:
                yield 'sender', _string(node.args[1])
            elif function == "notepad['Phone #s'].append":
                yield 'notepad', _string(node.args[0])
            if function in ('ui.text', 'ui.textbutton', 'make_window', 'system_message'):
                for part in _literal_parts(node.args[0]):
                    yield 'interface_fragment', part

    for path in sorted((root / 'game').glob('*.rpy')):
        for line, _, statement in _logical_lines(path.read_text(encoding='utf-8-sig')):
            try:
                tree = ast.parse(statement.removeprefix('$').strip())
            except (SyntaxError, ValueError, RecursionError):
                continue
            for index, (group, value) in enumerate(fields(tree)):
                if (value and any(c.isalpha() for c in re.sub(r'\{[^}]*\}|\[[^\]]*\]', '', value))
                        and (path.name, line, value) not in known):
                    rows.append(_row(path.name, line, group, value, index))
    return rows, paths


def read_complete(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    """New references include the additive audit; historical read() stays reproducible."""
    rows, paths = read(case, root)
    additions, evidence = read_visible_constants(case, root)
    return rows + additions, sorted(set(paths + evidence))
