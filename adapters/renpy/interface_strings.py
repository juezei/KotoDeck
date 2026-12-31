"""Find installed UI literals referenced by Ren'Py TranslateString declarations."""
import re

from adapters.base import is_resource_path
from .extractor import unescape_renpy

_LITERAL = re.compile(r'''#[^\n]*|(["'])((?:\\.|(?!\1)[^\\\n])*)\1''')
_FIELDS = {'positional', 'keyword', 'arguments', 'source', 'expression'}


def compiled_expressions(nodes):
    """Traverse the already-decoded AST once, ignoring translation and control-flow backlinks."""
    pending = [(nodes, 0, False)]
    seen = set()
    while pending:
        node, line, expression = pending.pop()
        if isinstance(node, str):
            if expression:
                yield line, node
            continue
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, (list, tuple)):
            pending.extend((item, line, expression) for item in reversed(node))
        elif isinstance(node, dict):
            pending.extend((item, line, expression) for item in node.values())
        elif hasattr(node, '_renpy_type'):
            if str(node._renpy_type).rsplit('.', 1)[-1].startswith('Translate'):
                continue
            number = getattr(node, 'linenumber', None)
            if isinstance(number, int) and number > 0:
                line = number
            for key, value in vars(node).items():
                if key not in ('next', 'parent', 'previous', 'location'):
                    pending.append((value, line, key in _FIELDS))


class InterfaceStrings:
    def __init__(self, units):
        self.locations = {}
        self.expected = set()
        for unit in units:
            src = unit.src
            if (unit.identifier or not src.strip() or is_resource_path(src) or '\0' in src
                    or not any(c.isalpha() for c in src)):
                continue
            if unit.file.lower().endswith(('/common.rpy', '/common.rpyc')):
                # The base framework screens live in Ren'Py, outside game/.
                if unit.dst.strip():
                    self.locations.setdefault(src, (unit.file, unit.line))
            else:
                self.expected.add(src)

    def scan(self, file, expressions):
        if not self.expected:
            return
        for line, expression in expressions:
            for match in _LITERAL.finditer(expression):
                if not match[1]:
                    continue
                text = unescape_renpy(match[2])
                if text in self.expected:
                    self.locations[text] = file, line
                    self.expected.remove(text)
                    if not self.expected:
                        return

    @staticmethod
    def source_lines(lines):
        translation = False
        for number, line in enumerate(lines, 1):
            if line.strip() and not line[0].isspace() and not line.startswith('#'):
                translation = line.startswith('translate ')
            if not translation:
                yield number, line

    def append(self, sources, results):
        for rel, lines in sources.items():
            self.scan(rel, self.source_lines(lines))
        if not self.locations:
            return
        known = {row['text'] for result in results for row in result['ui']['items']}
        known.update(row['text'] for result in results for scene in result['contexts']['scenes']
                     for row in scene['entries'])
        ui = results[0]['ui']
        for text, (file, line) in self.locations.items():
            if text not in known:
                ui['items'].append(dict(id=f'{file}:{line}:ui{len(ui["items"])}', file=file,
                                        line=line, type='ui_ts', kind='ui', text=text, dst=''))
        ui['count'] = len(ui['items'])
        stats = results[0]['contexts']['stats']
        if 'ui_text' in stats:
            stats['ui_text'] = ui['count']
