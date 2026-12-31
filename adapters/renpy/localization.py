"""Match Ren'Py translation units to active script positions without running game code."""
from dataclasses import dataclass
import hashlib
import re

from adapters.base import CHINESE_LANGUAGE_KEYS, is_resource_path
from core.common import CJK_RE, HANGUL_RE, KANA_RE, RENPY_RE, validate
from .extractor import parse_quoted_prefix
from .interface_strings import InterfaceStrings, compiled_expressions
from .rpyc_reader import _unpickle_rpyc_stmts


_CHINESE = CHINESE_LANGUAGE_KEYS | {
    'chinese_simplified', 'chinese_traditional',
    'tw', 'zhcn', 'zhtw', 'zhhans', 'zhhant', 'simplifiedchinese', 'traditionalchinese',
    '中文', '简体', '繁體', '繁体', '简体中文', '繁體中文', '繁体中文',
}
_TRADITIONAL = {'tw', 'tchinese', 'cht', 'zh_tw', 'zh_hant', 'zhtw', 'zhhant',
                'traditional_chinese', 'chinese_traditional', 'traditionalchinese', '繁體', '繁体', '繁體中文', '繁体中文'}
_BLOCK = re.compile(r'^translate\s+([\w-]+)\s+([\w.]+)\s*:')
_LOCATION = re.compile(r'^#\s*(?:game/)?(.+?\.rpy)c?:(\d{1,9})\s*$', re.I)
_EXPLICIT_ID = re.compile(r'''["']\s+id\s+([\w.]+)\b''')


def is_translation_path(rel):
    parts = rel.casefold().split('/')
    return (len(parts) >= 3 and parts[0] == 'tl' and parts[1] in _CHINESE
            and not parts[-1].startswith(('00_nexttrans', 'nexttrans_strings.')))


@dataclass(frozen=True)
class _Unit:
    file: str
    line: int
    src: str
    dst: str
    identifier: str = ''
    location: tuple = ()


def _speech(line):
    # A quoted speaker name may precede the actual line. Attributes, id and
    # transitions are not part of the original text.
    prefix = re.match(r'''(?:[\w.@-]+\s+)*(["'])''', line)
    if not prefix:
        return None
    parsed = parse_quoted_prefix(line[prefix.start(1):])
    if parsed:
        second = parse_quoted_prefix(parsed[1].lstrip())
        return second[0] if second else parsed[0]
    return None


def _source_units(rel, lines):
    block, old, location, pending = '', None, (), ()
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        if match := _LOCATION.fullmatch(line.replace('\\', '/')):
            pending = match[1].casefold(), int(match[2])
            old = None
            continue
        if not raw[0].isspace():
            header = _BLOCK.match(line)
            block = header[2] if header and header[1].casefold() in _CHINESE else ''
            old = None
            location, pending = pending if block else (), ()
            continue
        if not block or block in ('python', 'style'):
            continue
        if block == 'strings':
            if line.startswith('#'):
                continue
            parts = line.split(None, 1)
            literal = parse_quoted_prefix(parts[1]) if len(parts) == 2 else None
            if literal and literal[1].strip() and not literal[1].lstrip().startswith('#'):
                literal = None
            if parts[0] == 'new' and old and literal:
                yield _Unit(rel, number, old, literal[0])
            old = literal[0] if parts[0] == 'old' and literal else None
        elif line.startswith('#'):
            old = _speech(line[1:].strip()) or old
        elif (translated := _speech(line)) is not None:
            yield _Unit(rel, number, old or '', translated, block, location)
            old, location = None, ()


def _nodes(stmts):
    """Follow only structural edges. Compiled nodes can have cyclic next links."""
    pending = list(reversed(stmts))
    seen = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        tag = str(getattr(node, '_renpy_type', '')).rsplit('.', 1)[-1]
        if tag in ('TranslateString', 'Translate', 'TranslateSay', 'Say'):
            yield tag, node
        elif tag in ('If', 'Menu'):
            items = getattr(node, 'entries' if tag == 'If' else 'items', None) or []
            for item in reversed(items if isinstance(items, (tuple, list)) else []):
                if isinstance(item, (list, tuple)) and item and isinstance(item[-1], list):
                    pending.extend(reversed(item[-1]))
        elif isinstance(block := getattr(node, 'block', None), (list, tuple)):
            pending.extend(reversed(block))


def _compiled_units(rel, stmts, *, originals=False, embedded=False):
    for tag, node in _nodes(stmts):
        language = getattr(node, 'language', None)
        if (embedded and not language) or (language and (originals or str(language).casefold() not in _CHINESE)):
            continue
        line = getattr(node, 'linenumber', 0) or 0
        if not isinstance(line, int):
            continue
        if tag == 'TranslateString':
            old, new = getattr(node, 'old', None), getattr(node, 'new', None)
            if not originals and isinstance(old, str) and isinstance(new, str):
                yield _Unit(rel, line, old, new)
            continue
        identifier = getattr(node, 'identifier', None)
        if not isinstance(identifier, str) or not identifier:
            continue
        if tag == 'Translate':
            # Extra Python statements are common. Splitting or joining several
            # translated Say nodes cannot be resolved by their ordinal alone.
            block = getattr(node, 'block', None)
            if not isinstance(block, (tuple, list)):
                continue
            speeches = [child for child in block if str(getattr(child, '_renpy_type', '')).endswith('.Say')]
            if len(speeches) != 1:
                continue
            node = speeches[0]
        text = getattr(node, 'what', None)
        line = getattr(node, 'linenumber', None) or line
        if isinstance(text, str) and isinstance(line, int):
            yield _Unit(rel, line, '', text, identifier)


def _valid_pair(src, dst):
    if not src.strip() or src == dst or is_resource_path(src) or is_resource_path(dst) or '\ufffd' in dst:
        return False
    plain = RENPY_RE.sub('', dst)
    return (CJK_RE.search(plain) and not KANA_RE.search(plain) and not HANGUL_RE.search(plain)
            and not validate(src, dst, engine='renpy'))


def _chinese_body(src):
    # Shared kanji, language labels and interpolated names alone are ambiguous.
    plain = RENPY_RE.sub('', src)
    return (re.search(r'[你们这说吗让给还对嗎們這說讓給還]|謝謝|谢谢|歡迎|欢迎|這是|这是|我们|我們', plain)
            and not re.search(r'[a-zA-Z\u3040-\u30ff\uac00-\ud7af]', plain)
            and not validate(src, src, engine='renpy'))


def _source_path(rel):
    path = rel.casefold()
    return path[:-1] if path.endswith('.rpyc') else path


def _automatic_id(label, row):
    """Ren'Py single-Say resource name when the transformed RPC2 slot is absent."""
    text = row['text'].replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\t', '\\t')
    who = row.get('speaker_raw') or row.get('speaker_var') or ''
    if not who and row['type'] in ('extend', 'centered'):
        who = row['type']
    code = (who + ' ' if who else '') + '"' + text + '"\r\n'
    digest = hashlib.md5(code.encode('utf-8'), usedforsecurity=False).hexdigest()[:8]
    return label.replace('.', '_') + '_' + digest if label else digest


class TranslationTable:
    def __init__(self, game_dir):
        from .script_index import script_index
        sources, compiled, self.issues = script_index(game_dir, translations_only=True)
        self.units = []
        self.originals = {}
        for rel, lines in sorted(sources.items()):
            self.units.extend(_source_units(rel, lines))
        covered = {rel.casefold() for rel in sources}
        for rel, raw in sorted(compiled.items()):
            if rel[:-1].casefold() in covered:
                continue
            stmts = _unpickle_rpyc_stmts(raw) or _unpickle_rpyc_stmts(raw, 2)
            if not stmts:
                self.issues.append(dict(file=rel, stage='unpickle', reason='empty_or_unreadable_rpyc'))
            self.units.extend(_compiled_units(rel, stmts))
        self.needs_identifiers = {u.identifier for u in self.units if u.identifier and not u.src}
        self.interface = InterfaceStrings(self.units)

    def add_sources(self, sources):
        for rel, lines in sources.items():
            if any(line.startswith('translate ') for line in lines):
                for unit in _source_units(rel, lines):
                    self.units.append(unit)
                    if unit.identifier and not unit.src:
                        self.needs_identifiers.add(unit.identifier)

    def embedded(self, rel, stmts):
        self.interface.scan(rel, compiled_expressions(stmts))
        for unit in _compiled_units(rel, stmts, embedded=True):
            self.units.append(unit)
            if unit.identifier:
                self.needs_identifiers.add(unit.identifier)

    def index_sources(self, sources):
        for rel, lines in sources.items():
            for number, line in enumerate(lines, 1):
                if 'id' in line and (match := _EXPLICIT_ID.search(line)) and (src := _speech(line.strip())):
                    self._index(match[1], (rel.casefold(), number, src))

    def _index(self, identifier, address):
        if identifier not in self.needs_identifiers:
            return
        if self.originals.setdefault(identifier, address) != address:
            self.originals[identifier] = None

    def index_originals(self, rel, stmts, raw):
        # RPC2 slot 1 usually contains plain Say. Slot 2 has the translation
        # identifiers assigned by Ren'Py, including duplicates and custom ids.
        for slot in (stmts, _unpickle_rpyc_stmts(raw, 2)):
            for unit in _compiled_units(rel, slot, originals=True):
                self._index(unit.identifier, (rel[:-1].casefold(), unit.line, unit.dst))

    def index_scenes(self, results):
        if self.needs_identifiers.issubset(self.originals):
            return
        counts = {}
        for result in results:
            for scene in result['contexts']['scenes']:
                path = _source_path(scene['file'])
                label = scene['label'] if scene.get('label_explicit') else ''
                for row in scene['entries']:
                    if row['type'] not in ('narration', 'dialogue', 'extend', 'centered'):
                        continue
                    base = _automatic_id(label, row)
                    ordinal = counts.get(base, 0)
                    counts[base] = ordinal + 1
                    key = f'{base}_{ordinal}' if ordinal else base
                    if key not in self.originals:
                        self._index(key, (path, row['line'], row['text']))

    def pairs(self, *, include_empty=False):
        for unit in self.units:
            src, location = unit.src, unit.location
            if not src and (address := self.originals.get(unit.identifier)):
                src, location = address[2], address[:2]
            if _valid_pair(src, unit.dst):
                yield unit, src, location, unit.dst
            elif include_empty and src and location and unit.identifier:
                yield unit, src, location, ''

    def apply(self, sources, *results):
        self.interface.append(sources, results)
        if self.needs_identifiers:
            self.index_sources(sources)
            self.index_scenes(results)
        positions, dialogue, strings = {}, {}, {}

        def remember(index, key, value):
            if index.setdefault(key, value) != value:
                index[key] = ''  # Conflicting translations need stronger evidence.

        for unit, src, location, dst in self.pairs(include_empty=True):
            folder = unit.file.partition('/')[2].partition('/')[0]
            traditional = folder.casefold().replace('-', '_') in _TRADITIONAL
            if location and unit.identifier:
                remember(positions, (traditional, *location, src), dst)
            if unit.src and dst:
                remember(dialogue if unit.identifier else strings, (traditional, src), dst)

        matched = set()

        def fill(entry, path=None):
            src = entry['text']
            entry['dst'] = ''
            for traditional in (False, True):
                dst = None
                if path and entry['type'] not in ('choice', 'menu_choice'):
                    dst = positions.get((traditional, path, entry['line'], src), dialogue.get((traditional, src)))
                if dst is None:
                    dst = strings.get((traditional, src))
                if dst:
                    entry.update(dst=dst, translation_source='builtin')
                    matched.add(src)
                    return
            if CJK_RE.search(src) and _chinese_body(src):
                entry.update(dst=src, translation_source='builtin')

        for result in results:
            for scene in result['contexts']['scenes']:
                path = _source_path(scene['file'])
                for entry in scene['entries']:
                    fill(entry, path)
            for item in result['ui']['items']:
                fill(item)
        return len(matched)


def preview(game_dir, *, offset, limit):
    table = TranslationTable(game_dir)
    if table.needs_identifiers:
        from .script_index import extract_scripts
        extract_scripts(game_dir, [], translations=table)
    rows = []
    hits = 0
    for unit, src, _, dst in table.pairs():
        hits += 1
        if hits <= offset:
            continue
        if len(rows) == limit:
            return {'rows': rows, 'has_more': True, 'reason': ''}
        rows.append(dict(src=src, dst=dst, line=unit.line, file=unit.file))
    reason = '' if hits else '未找到可配对的中文译句'
    if table.issues:
        reason = '部分脚本无法读取或超过预览上限'
    return {'rows': rows, 'has_more': False, 'reason': reason}
