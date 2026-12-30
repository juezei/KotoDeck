"""Resolve only statically declared names in compiled Ren'Py scripts."""
import ast
import re
from textwrap import dedent

from .extractor import RE_NAME_INTERPOLATION


def _expression(node, *, character_name=False):
    if isinstance(node, ast.Name):
        return 'reference', node.id
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == '_'
            and len(node.args) == 1 and not node.keywords):
        node = node.args[0]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        name = node.value.strip()
        if character_name and (match := RE_NAME_INTERPOLATION.fullmatch(name)):
            return 'reference', match[1]
        if name and not re.search(r'[\[\]{}\r\n\x00\ud800-\udfff]', name):
            return 'literal', name
    return None


def _binding(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in ('Character', 'DynamicCharacter')):
        return _expression(node)
    dynamic = node.func.id == 'DynamicCharacter'
    args = list(node.args[:1])
    for keyword in node.keywords:
        if keyword.arg is None:
            return None
        if keyword.arg == 'name':
            args.append(keyword.value)
        if keyword.arg == 'dynamic':
            if not isinstance(keyword.value, ast.Constant) or not isinstance(keyword.value.value, bool):
                return None
            dynamic = keyword.value.value
    value = _expression(args[0], character_name=True) if len(args) == 1 else None
    if not value:
        return None
    kind, name = value
    if dynamic:
        if kind != 'literal' or not name.isidentifier():
            return None
        kind = 'reference'
    # Context translations keyed by the older reader used the literal label
    # (or the unknown role for a bare variable) before name resolution.
    argument = args[0]
    if isinstance(argument, ast.Call):
        argument = argument.args[0]
    old_label = argument.value if isinstance(argument, ast.Constant) else '未知人物'
    return 'character', kind, name, old_label


def _declarations(nodes, *, in_init=False):
    for node in nodes:
        tag = getattr(node, '_renpy_type', '').rsplit('.', 1)[-1]
        if tag == 'Init':
            yield from _declarations(getattr(node, 'block', None) or [], in_init=True)
            continue
        if getattr(node, 'store', None) not in (None, '', 'store'):
            continue
        line = getattr(node, 'linenumber', 0) or 0
        code = getattr(node, 'code', None)
        source = code if isinstance(code, str) else getattr(code, 'source', '')
        if not isinstance(source, str) or len(source) > 65536:
            source = ''
        if tag in ('Define', 'Default'):
            var = getattr(node, 'varname', '')
            if not isinstance(var, str) or not var.isidentifier():
                continue
            value = None
            try:
                if getattr(node, 'index', None) is None and getattr(node, 'operator', None) in (None, '='):
                    value = _binding(ast.parse(source.strip(), mode='eval').body)
            except (SyntaxError, ValueError, RecursionError):
                value = None  # A second, unreadable definition invalidates the earlier one.
            yield var, value, line
        elif tag == 'Python' and in_init and not getattr(node, 'hide', False):
            try:
                statements = ast.parse(dedent(source)).body
            except (SyntaxError, ValueError, RecursionError):
                continue
            for statement in statements:
                if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                    target = statement.targets[0]
                    if isinstance(target, ast.Name):
                        yield target.id, _binding(statement.value), line + statement.lineno - 1
                        continue
                # A conditional assignment or mutation is not a reliable declaration.
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    yield statement.name, None, line
                    continue
                for target in ast.walk(statement):
                    if isinstance(target, ast.Name) and isinstance(target.ctx, (ast.Store, ast.Del)):
                        yield target.id, None, line + target.lineno - 1


def compiled_cast(parsed_files):
    bindings, locations = {}, {}
    for file, nodes in parsed_files:
        for var, value, line in _declarations(nodes):
            if bindings.setdefault(var, value) != value:
                bindings[var] = None
            locations.setdefault(var, f'{file}:{line}')

    def resolve(var):
        visited = set()
        while var not in visited and len(visited) < 64:
            visited.add(var)
            value = bindings.get(var)
            if not value or value[0] != 'reference':
                return var, value
            var = value[1]
        return var, None

    chars, aliases = {}, {}
    for var, value in bindings.items():
        if not value or value[0] != 'character':
            continue
        _, kind, name, old_label = value
        if kind == 'reference':
            _, default = resolve(name)
            if not default or default[0] != 'literal':
                continue
            name = default[1]
        chars[var] = dict(var=var, name=name, aliases=[], note='', defined_at=locations[var])
        if old_label != name:
            chars[var]['context_speaker'] = old_label
    for var, value in bindings.items():
        if value and value[0] == 'reference':
            target, binding = resolve(var)
            if binding and target in chars:
                chars[target]['aliases'].append(var)
                aliases[var] = target
    return chars, aliases
