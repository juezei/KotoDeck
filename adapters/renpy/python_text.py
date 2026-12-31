"""Static Python literals in Ren'Py scripts, including phone history and inline calls."""
import ast
import re
import textwrap

from adapters.base import is_resource_path

RE_CODE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")
RE_FILE_EXT = re.compile(r"\.(?:png|jpg|jpeg|webp|ogg|mp3|wav|webm|mp4|rpy|rpyc|ttf|otf|json|txt|wav)$", re.I)


def _is_natural_ast_string(s):
    """判断 Python 代码块中的字符串字面量是否为需要翻译的自然语言文案（过滤路径/代码键/颜色码）。"""
    if not isinstance(s, str):
        return False
    t = s.strip()
    if len(t) < 4 or len(t) > 500:
        return False
    if t.startswith(("#", "/", "./", "http://", "https://", "renpy.", "gui.", "config.")):
        return False
    if is_resource_path(t) or RE_FILE_EXT.search(t) or RE_CODE_IDENT.match(t):
        return False
    plain = re.sub(r"\[[^\]]+\]|\{[^}]+\}", "", t).strip()
    if not plain or re.fullmatch(r"[\d\s\W_]+", plain):
        return False
    # 含空格的英文短语/句子，或含日/韩/中文字符
    has_space_words = bool(re.search(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}", plain))
    has_cjk_kana = bool(re.search(r"[\u3040-\u30ff\uac00-\ud7af]", plain))
    return has_space_words or has_cjk_kana


def extract_python_block_strings(py_lines):
    """用 Python AST 提取 init python / python 块中的自然语言文案（如手机短信、任务字典、角色档案）。"""
    if not py_lines:
        return []
    src = textwrap.dedent("".join(py_lines))
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError):
        return []
    found, seen = [], set()
    # 跳过模块/函数/类文档字符串
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                doc_nodes.add(node.body[0].value)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in doc_nodes:
            val = node.value
            if val not in seen and _is_natural_ast_string(val):
                seen.add(val)
                found.append((getattr(node, "lineno", 1), val))
    return found


_PHONE = re.compile(r'\b(?:send_phone_message|receive_phone_message|add_phone_message|send_sms)\s*\(')
_BODY_NAMES = {'message', 'msg', 'body', 'text', 'content', 'message_text'}


def phone_signatures(sources):
    """Prefer the script's own parameter order, including message-first helpers."""
    positions = {}
    for lines in sources:
        for line in lines:
            if not line.lstrip().startswith(('def ', 'label ')) or not _PHONE.search(line):
                continue
            try:
                definition = line.strip().replace('label ', 'def ', 1)
                fn = ast.parse(definition.split('):', 1)[0] + '): pass').body[0]
            except (SyntaxError, ValueError, RecursionError):
                continue
            if not isinstance(fn, ast.FunctionDef):
                continue
            args = [arg.arg for arg in fn.args.args if arg.arg != 'self']
            for i, name in enumerate(args):
                if name in _BODY_NAMES:
                    positions[fn.name] = i
                    break
    return positions


def _literals(expr):
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        yield expr.value
    elif isinstance(expr, ast.IfExp):
        yield from _literals(expr.body)
        yield from _literals(expr.orelse)
    elif isinstance(expr, ast.Call) and len(expr.args) == 1 and isinstance(expr.func, ast.Name):
        if expr.func.id in ('_', '__', '_p'):
            yield from _literals(expr.args[0])


def _body(call, name, signatures):
    for keyword in call.keywords:
        if keyword.arg in _BODY_NAMES:
            return list(_literals(keyword.value))
    if name in signatures:
        index = signatures[name]
        return list(_literals(call.args[index])) if index < len(call.args) else []
    # Common forms are (contact, message) and (thread, sender, message).
    # Ignore trailing flags and attachments, never use the recipient as text.
    if not call.args:
        return []
    for arg in reversed(call.args[1:] if len(call.args) > 1 else call.args):
        if isinstance(arg, ast.Constant) and (not isinstance(arg.value, str) or is_resource_path(arg.value)):
            continue
        return list(_literals(arg))
    return []


def phone_statement(lines, number, signatures):
    """Read a bounded Python statement without evaluating expressions or conditions."""
    statement = lines[number - 1].strip().removeprefix('$').lstrip()
    if not _PHONE.search(statement) or statement.startswith(('def ', '#')):
        return None
    if statement.startswith('call '):
        statement = re.sub(r'\s+from\s+\w+\s*$', '', statement[5:])
    for end in range(number, min(number + 32, len(lines) + 1)):
        if end > number:
            statement += '\n' + lines[end - 1].rstrip('\r\n')
        if len(statement) > 65536:
            break
        try:
            tree = ast.parse(statement)
        except SyntaxError as exc:
            if 'never closed' in exc.msg or 'unexpected EOF' in exc.msg:
                continue
            break
        except (ValueError, RecursionError):
            break
        messages = []
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, 'id', None) or getattr(call.func, 'attr', '')
            if _PHONE.fullmatch(name + '('):
                messages.extend(_body(call, name, signatures))
        if messages:
            return end, messages
        break
    return None


def compiled_phone_call(node):
    """A Ren'Py call statement stores expressions in ArgumentInfo, outside PyCode."""
    label = getattr(node, 'label', None)
    if not isinstance(label, str) or not _PHONE.fullmatch(label + '(') or getattr(node, 'expression', False):
        return ''
    arguments = getattr(node, 'arguments', None)
    pairs = getattr(arguments, 'arguments', arguments)
    if not isinstance(pairs, (tuple, list)):
        return ''
    expressions = []
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2 or not isinstance(pair[1], str):
            return ''
        key, expr = pair
        expressions.append(f'{key}={expr}' if key else expr)
    return label + '(' + ', '.join(expressions) + ')'


def compiled_phone_messages(source):
    if not _PHONE.search(source):
        return
    lines = source.splitlines()
    signatures = phone_signatures([lines])
    end = 0
    for number in range(1, len(lines) + 1):
        if number <= end:
            continue
        if found := phone_statement(lines, number, signatures):
            end, messages = found
            for text in messages:
                yield number - 1, text
