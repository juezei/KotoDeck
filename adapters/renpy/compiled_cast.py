"""Resolve compiled Ren'Py declarations and local assignments without running scripts."""
import ast
from collections import Counter, defaultdict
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
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'input'
            and isinstance(node.func.value, ast.Name) and node.func.value.id == 'renpy'):
        return ('input',)
    if isinstance(node, ast.IfExp):
        left = _binding(node.body)
        return left if left == _binding(node.orelse) else None
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in ('Character', 'DynamicCharacter')):
        return _expression(node)
    dynamic = node.func.id == 'DynamicCharacter'
    args = list(node.args[:1])
    nvl, callback = False, ''
    for keyword in node.keywords:
        if keyword.arg is None:
            return None
        if keyword.arg == 'name':
            args.append(keyword.value)
        if keyword.arg == 'kind' and isinstance(keyword.value, ast.Name):
            nvl = keyword.value.id == 'nvl'
        if keyword.arg == 'callback' and isinstance(keyword.value, ast.Name):
            callback = keyword.value.id
        if keyword.arg == 'dynamic':
            if not isinstance(keyword.value, ast.Constant) or not isinstance(keyword.value.value, bool):
                return None
            dynamic = keyword.value.value
    if len(args) != 1:
        return None
    if nvl and isinstance(args[0], ast.Constant) and args[0].value == '':
        return ('nvl_narration',)
    if nvl and callback and isinstance(args[0], ast.Constant) and args[0].value is None:
        return 'unnamed_nvl', callback
    value = _expression(args[0], character_name=True)
    if not value:
        if not dynamic and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
            match = re.fullmatch(r'\[([A-Za-z_]\w*)\]\([^()\[\]{}\r\n\x00]{1,40}\)', args[0].value)
            if match:
                return 'input_variant', match[1], args[0].value, callback if nvl else ''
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
    return 'character', kind, name, old_label, callback if nvl else ''


def _join(paths):
    """After a fork only keep bindings that agree on every path, including fallthrough."""
    result = {}
    for var in set().union(*paths):
        values = {path.get(var) for path in paths}
        result[var] = values.pop() if len(values) == 1 else None
    return result


def _python_assignments(statements):
    for statement in statements:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name):
                yield target.id, _binding(statement.value), statement.lineno
                continue
        if isinstance(statement, ast.If):
            paths = [{key: value for key, value, _ in _python_assignments(block)}
                     for block in (statement.body, statement.orelse)]
            for key, value in _join(paths).items():
                yield key, value, statement.lineno
            continue
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield statement.name, None, statement.lineno
            continue
        for target in ast.walk(statement):
            if isinstance(target, ast.Name) and isinstance(target.ctx, (ast.Store, ast.Del)):
                yield target.id, None, target.lineno


def _declarations(nodes, *, in_init=False):
    for node in nodes:
        tag = _tag(node)
        if tag == 'Init':
            yield from _declarations(getattr(node, 'block', None) or [], in_init=True)
            continue
        if in_init and tag in ('If', 'Menu'):
            paths = [{k: v for k, v, _ in _declarations(block, in_init=True)} for block in _branches(node)]
            for key, value in _join(paths).items():
                yield key, value, getattr(node, 'linenumber', 0)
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
            for key, value, offset in _python_assignments(statements):
                yield key, value, line + offset - 1


def _tag(node):
    tag = getattr(node, '_renpy_type', '').rsplit('.', 1)[-1]
    return 'Say' if tag == 'TranslateSay' and not getattr(node, 'language', None) else tag


def label_name(node):
    return getattr(node, 'name', None) or getattr(node, '_name', '')


def _branches(node):
    if _tag(node) == 'Menu':
        return [item[2] for item in getattr(node, 'items', None) or []
                if isinstance(item, tuple) and len(item) >= 3 and item[2] is not None]
    entries = [item for item in getattr(node, 'entries', None) or [] if isinstance(item, tuple) and len(item) >= 2]
    branches = [item[1] or [] for item in entries]
    if not entries or entries[-1][0] != 'True':
        branches.append([])
    return branches


def _story_assignments(nodes, incoming, *, label=''):
    for node in nodes:
        tag = _tag(node)
        if tag == 'Python':
            for var, value, line in _declarations([node], in_init=True):
                yield node, var, value, line, label
        elif tag in ('Label', 'While', 'Translate'):
            yield from _story_assignments(getattr(node, 'block', []) or [], incoming,
                                          label=label_name(node) if tag == 'Label' else '')
        elif tag in ('Menu', 'If'):
            for block in _branches(node):
                yield from _story_assignments(block, incoming)
        elif tag in ('Jump', 'Call'):
            target = getattr(node, 'target' if tag == 'Jump' else 'label', None)
            if getattr(node, 'expression', False) or not isinstance(target, str):
                incoming[None] += 1
            else:
                incoming[target] += 1
            label = ''
        elif tag in ('Return', 'Say') and label == 'start':
            label = ''


def _resolve(var, bindings):
    visited = set()
    while var not in visited and len(visited) < 64:
        visited.add(var)
        value = bindings.get(var)
        if not value or value[0] != 'reference':
            return var, value
        var = value[1]
    return var, None


def _link_variants(stable, bindings, values, labels, conditional):
    """Corroborate a changing display name with a chat declaration or repeated reveals."""
    groups = defaultdict(list)
    fixed_names = {value[2] for value in stable.values() if value and value[:2] == ('character', 'literal')}
    for var, value in stable.items():
        if not value or value[:2] != ('character', 'reference'):
            continue
        match = re.fullmatch(r'(\w+?)(Chat)?Name(\d*)', value[2])
        if match and (match[2] or not match[3]):
            groups[match[1]].append((var, bool(match[2]), value))
    for stem, group in groups.items():
        roots = [var for var, chat, _ in group if not chat and var.casefold() == stem.casefold()]
        if len(roots) != 1:
            continue
        reference = stem + 'Name'
        options = values.get(reference, set())
        if reference in bindings or not options:
            continue
        if any(not v or v[0] != 'literal' for v in options):
            continue
        root = roots[0]
        literals = {value[1] for value in options}
        if fixed_names.intersection(literals - {root}):
            continue
        if any(name != root and stable.get(name) and stable[name][0] == 'character' for name in literals):
            continue
        chat_name = stable.get(stem + 'ChatName')
        chat = any(is_chat for _, is_chat, _ in group) and chat_name and chat_name[0] == 'literal'
        linked = chat and (root in literals or chat_name[1] == root or f'"{chat_name[1]}"' in literals)
        repeated = {name for name in literals if name.split('-', 1)[0] == root
                    and len(labels[reference, name]) > 1}
        # A lone conditional reveal is insufficient. An independently repeated
        # base name may still identify the actor behind temporary nicknames.
        if len(repeated) != 1 and (not linked or reference in conditional):
            continue
        for var, is_chat, value in group:
            if not is_chat or (linked and stable.get(value[2])):
                stable[var] = ('character', 'literal', root, *value[3:])


def _local_speaker(who, local, stable, chars):
    target, binding = _resolve(who, local)
    if not binding and target not in local:
        target, binding = _resolve(target, stable)
    if target in chars and target not in local:
        return target, chars[target]['name']
    if not binding or binding[0] != 'character':
        return '', None
    if binding[1] == 'literal':
        return '', binding[2]
    ref, name = _resolve(binding[2], local)
    if ref not in local:
        _, name = _resolve(ref, stable)
    return '', name[1] if name and name[0] == 'literal' else None


def _walk_positions(nodes, local, writes, stable, bindings, chars, positions, incoming, jumps):
    def walk(block, path):
        return _walk_positions(block, path, writes, stable, bindings, chars, positions, incoming, jumps)

    previous = None
    for node in nodes:
        tag = _tag(node)
        if local is None and tag != 'Label':
            local = {}  # Keep extracting even if this path has no known predecessor.
        if tag != 'Say':
            previous = None
        if tag == 'Python':
            for var, value in writes.get(id(node), ()):
                if value and value[0] == 'reference':
                    target, bound = _resolve(value[1], local)
                    value = bound if target in local else ('reference', target)
                local[var] = value
        elif tag == 'Say':
            who = getattr(node, 'who', None)
            if not isinstance(who, str) or not who.strip().isidentifier():
                previous = None
                continue
            who = who.strip()
            target, value = _resolve(who, stable)
            # Only an explicitly named Same continuation in the same NVL callback
            # can reuse a turn. Check the AST before filtering punctuation-only text.
            if value == ('nvl_narration',) and who.casefold().endswith('narrator'):
                previous = None
                positions[id(node)] = None
                continue
            if (value and value[0] == 'unnamed_nvl' and who.casefold().endswith('same')
                    and previous and previous[0] == value[1]):
                actor = previous[1]
                positions[id(node)] = actor, chars[actor]['name'], '未知人物'
                continue
            previous = None
            if target in chars and who not in local:
                if value[4]:
                    previous = value[4], target
                continue
            if who not in local and (not value or value[0] != 'character'):
                continue
            actor, name = _local_speaker(who, local, stable, chars)
            positions[id(node)] = actor, name, _old_context(who, bindings)
        elif tag in ('Menu', 'If'):
            paths = [walk(block, local.copy()) for block in _branches(node)]
            reachable = [path for path in paths if path is not None]
            local = _join(reachable) if reachable else None
        elif tag in ('Label', 'While', 'Translate'):
            # A label may be entered by a jump, and a loop may run zero times.
            block = getattr(node, 'block', None) or []
            initial = {}
            if tag == 'Label':
                label = label_name(node)
                if label == 'start':
                    initial = {k: v for k, v in bindings.items() if v and stable.get(k) is None}
                # Only forward jumps within this script, with every incoming path
                # accounted for. A call, back edge or indirect jump blocks inference.
                elif (isinstance(label, str) and not incoming[None] and label in jumps
                      and len(jumps[label]) == incoming[label]):
                    paths = jumps.pop(label)
                    if local is not None:
                        paths.append(local)
                    initial = _join(paths)
            local = walk(block, initial)
            if tag != 'Label':
                local = {}
        elif tag in ('Jump', 'Return'):
            target = getattr(node, 'target', None)
            if tag == 'Jump' and isinstance(target, str) and not incoming[None]:
                jumps[target].append(local)
            local = None
        elif tag == 'Call':
            local = {}
    return local


def _old_context(who, bindings):
    _, old = _resolve(who, bindings)
    if not old or old[0] != 'character':
        return '未知人物'
    if old[1] == 'reference':
        _, default = _resolve(old[2], bindings)
        if not default or default[0] != 'literal':
            return '未知人物'
    return old[3]


def compiled_cast(parsed_files, positions=None, candidates=None):
    bindings, locations = {}, {}
    for file, nodes in parsed_files:
        for var, value, line in _declarations(nodes):
            if bindings.setdefault(var, value) != value:
                bindings[var] = None
            locations.setdefault(var, f'{file}:{line}')

    writes = defaultdict(list)
    values = defaultdict(set)
    labels = defaultdict(set)
    startup = set()
    conditional = set()
    incoming = Counter()
    for file, nodes in parsed_files:
        for node, var, value, line, label in _story_assignments(nodes, incoming):
            writes[id(node)].append((var, value))
            values[var].add(value)
            if label == 'start':
                startup.add(var)
                locations.setdefault(var, f'{file}:{line}')
            if not label:
                conditional.add(var)
            if isinstance(label, str) and label and value and value[0] == 'literal':
                labels[var, value[1]].add(label)

    # A branch-local value cannot become a declaration in unrelated labels.
    stable = bindings.copy()
    for var, options in values.items():
        if var in bindings:
            options.add(bindings[var])
        if len(options) == 1 and (var in bindings or var in startup):
            stable[var] = next(iter(options))
        else:
            stable[var] = None

    _link_variants(stable, bindings, values, labels, conditional)

    # A player-entered name is not constant, but the declaring Character still has a stable ID.
    # Preserve the interpolation and keep distinct variants (e.g. voice effects) separate.
    inputs = {key for key, options in values.items() if ('input',) in options}
    for var, binding in stable.items():
        if not binding:
            continue
        if binding[0] == 'input_variant' and binding[1] in inputs:
            stable[var] = ('character', 'literal', binding[2], binding[2], binding[3])
        elif (binding[:2] == ('character', 'reference') and binding[2] in inputs
              and RE_NAME_INTERPOLATION.fullmatch(binding[3])):
            stable[var] = ('character', 'literal', binding[3], *binding[3:])

    chars, aliases = {}, {}
    for var, value in stable.items():
        if not value or value[0] != 'character':
            continue
        kind, name = value[1:3]
        if kind == 'reference':
            _, default = _resolve(name, stable)
            if not default or default[0] != 'literal':
                if candidates is not None and name in values:
                    candidates[var] = sorted({v[1] for v in values[name] if v and v[0] == 'literal'})
                continue
            name = default[1]
        chars[var] = dict(var=var, name=name, aliases=[], note='', defined_at=locations[var])
        context = _old_context(var, bindings)
        if context != name:
            chars[var]['context_speaker'] = context
    for var, value in stable.items():
        if value and value[0] == 'reference':
            target, binding = _resolve(var, stable)
            if binding and target in chars:
                chars[target]['aliases'].append(var)
                aliases[var] = target
    if positions is not None:
        for _, nodes in parsed_files:
            _walk_positions(nodes, {}, writes, stable, bindings, chars, positions, incoming, defaultdict(list))
    return chars, aliases
