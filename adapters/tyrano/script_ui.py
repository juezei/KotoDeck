"""Static Tyrano UI with explicit markup, display commands or literal JS sinks."""
import ast
from html.parser import HTMLParser
from pathlib import Path
import re

from adapters.base import is_resource_path

_LOAD = re.compile(r'^(?:\[|@)loadjs\s+[^\]]*?\bstorage\s*=\s*["\']?([\w./-]+\.js)(?=[\]"\'\s]|$)', re.I)
_TOKEN = re.compile(r'''//[^\n]*|/\*[\s\S]*?\*/|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\w+|[^\s]''')
_MAX_SCRIPT = 2 << 20
_STRING = r'''(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')'''
_MAP_LABEL = re.compile(
    r'''\bsetAttribute\s*\(\s*["']aria-label["']\s*,\s*\(\s*\{([^{}]+)\}\s*\)'''
    r'''\s*\[\s*[A-Za-z_$]\w*\s*\]\s*\+\s*(''' + _STRING + r''')\s*\)''')


def loaded_scripts(lines):
    for line in lines:
        match = _LOAD.match(line.strip())
        if match:
            yield match[1]


class _Markup(HTMLParser):
    def __init__(self, body_only=False):
        super().__init__()
        self.texts = []
        self.excluded = []
        self.in_body = not body_only

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.in_body = True
        if tag in ('script', 'style', 'svg'):
            self.excluded.append(tag)
        if self.in_body and not self.excluded:
            self.texts.extend(v for k, v in attrs if v and k in ('aria-label', 'title', 'alt', 'placeholder'))

    def handle_endtag(self, tag):
        if self.excluded and self.excluded[-1] == tag:
            self.excluded.pop()
        if tag == 'body':
            self.in_body = False

    def handle_data(self, data):
        if self.in_body and not self.excluded and data.strip():
            self.texts.append(data.strip())


def _string(token):
    return ast.literal_eval(token)


def _mapped_labels(source):
    # A literal finite table used directly by an accessibility display sink.
    pair = r'''[A-Za-z_$]\w*\s*:\s*(''' + _STRING + ')'
    for token in _TOKEN.finditer(source):
        if token[0] != 'setAttribute':
            continue
        match = _MAP_LABEL.match(source, token.start())
        if not match:
            continue
        if re.fullmatch(r'\s*' + pair + r'(?:\s*,\s*' + pair + r')*\s*,?\s*', match[1]):
            suffix = _string(match[2])
            for value in re.findall(pair, match[1]):
                yield _string(value) + suffix


def add_ptext(entries, attrs, rel, line, offset, meaningful):
    label = attrs.get('text', '')
    if meaningful(label) and not label.startswith(('&', '%')):
        entries.append(dict(id=f'{rel}:{line}#ptext{offset}', line=line, type='ui', kind='ui',
                            speaker_var=None, speaker=None, text=label, dst=''))


def _embedded(lines):
    source, shown = [], set()
    in_script = False
    for raw in lines:
        line = raw.strip()
        if line.startswith(';'):
            continue
        if re.match(r'^(?:\[|@)iscript\b', line, re.I):
            in_script = True
        elif re.match(r'^(?:\[|@)endscript\b', line, re.I):
            in_script = False
        elif in_script:
            source.append(raw)
        else:
            shown.update(re.findall(r'''(?:\[|^@)emb\s+exp=["'](tf\.\w+)["']\s*\]?''', line))
    tokens = [m[0] for m in _TOKEN.finditer('\n'.join(source)) if not m[0].startswith(('//', '/*'))]
    assigned = {}
    for i in range(len(tokens) - 3):
        if tokens[i] != 'tf' or tokens[i + 1] != '.' or not re.fullmatch(r'\w+', tokens[i + 2]):
            continue
        name = 'tf.' + tokens[i + 2]
        op = tokens[i + 3]
        if op not in ('=', '+', '-', '*', '/'):
            continue
        value = None
        if op == '=' and i + 5 < len(tokens) and tokens[i + 5] == ';' and tokens[i + 4].startswith(('"', "'")):
            value = _string(tokens[i + 4])
        assigned.setdefault(name, []).append(value)
    for name in sorted(shown):
        values = assigned.get(name, [])
        if values and values[0] and all(v == values[0] for v in values):
            yield name, values[0]


def _literals(source):
    # Limit parsing to specific display contexts. Never execute the referenced code.
    yield from _mapped_labels(source)
    previous = []
    depth = 0
    credits = None
    lines = None
    markup = False
    for match in _TOKEN.finditer(source):
        token = match[0]
        if token.startswith(('//', '/*')):
            continue
        if token == '[':
            depth += 1
            if previous[-2:] in (['endingCredits', ':'], ['credits', ':']):
                credits = depth
            elif credits and previous[-2:] == ['lines', ':']:
                lines = depth
        elif token == ']':
            if lines == depth:
                lines = None
            if credits == depth:
                credits = None
            depth = max(0, depth - 1)
        elif token == '=' and previous[-2:] == ['.', 'innerHTML']:
            markup = True
        elif token == ';':
            markup = False
        elif token.startswith(('"', "'")):
            text = token[1:-1].replace(r'\"', '"').replace(r"\'", "'").replace(r'\n', '\n')
            if markup and '<' in text:
                parser = _Markup()
                parser.feed(text)
                yield from parser.texts
            elif (len(previous) >= 4 and previous[-4:-2] == ['setAttribute', '(']
                  and previous[-2].strip('"\'') == 'aria-label' and previous[-1] == ','
                  and source[match.end():match.end() + 40].lstrip().startswith(')')):
                yield text
            elif lines or (credits and previous[-2:] == ['heading', ':']):
                yield text
        previous = [*previous[-3:], token]


def script_items(root, references, failures):
    base = (Path(root) / 'data/others').resolve()
    budget = 16 << 20
    for storage in sorted(references):
        rel = 'data/others/' + storage
        try:
            path = (base / storage).resolve()
            if not path.is_relative_to(base) or not base.is_relative_to(Path(root).resolve()):
                raise ValueError('script outside data/others')
            if path.stat().st_size > min(budget, _MAX_SCRIPT):
                raise ValueError('script size limit')
            content = path.read_bytes()
            budget -= len(content)
            for i, value in enumerate(_literals(content.decode('utf-8-sig')), 1):
                if any(c.isalpha() for c in value) and not is_resource_path(value):
                    yield dict(file=rel, id=f'{rel}:{i}', type='tyrano_script_ui', kind='ui', text=value, dst='')
        except (OSError, UnicodeError, ValueError) as exc:
            failures.append(dict(file=rel, stage='loadjs', reason=str(exc)))


class ScriptUI:
    def __init__(self, root, items, failures):
        self.root, self.items, self.failures = Path(root), items, failures
        self.references = set()

    def scenario(self, lines, rel):
        self.references.update(loaded_scripts(lines))
        for name, value in _embedded(lines):
            if any(c.isalpha() for c in value) and not is_resource_path(value):
                self.items.append(dict(file=rel, id=f'{rel}:emb:{name}', type='tyrano_emb_ui',
                                       kind='ui', text=value, dst=''))

    def finish(self):
        self.items.extend(script_items(self.root, self.references, self.failures))
        path = self.root / 'index.html'
        if not path.is_file():
            return
        try:
            if path.stat().st_size > _MAX_SCRIPT:
                raise ValueError('markup size limit')
            parser = _Markup(body_only=True)
            parser.feed(path.read_text(encoding='utf-8-sig'))
            parser.close()
            for i, value in enumerate(parser.texts, 1):
                if any(c.isalpha() for c in value) and not is_resource_path(value):
                    self.items.append(dict(file='index.html', id=f'index.html:{i}', type='tyrano_html_ui',
                                           kind='ui', text=value, dst=''))
        except (OSError, UnicodeError, ValueError) as exc:
            self.failures.append(dict(file='index.html', stage='html_ui', reason=str(exc)))
