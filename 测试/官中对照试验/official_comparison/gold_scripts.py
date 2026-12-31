"""Read Ren'Py's compiled translation identifiers and literal tables without running scripts."""
from collections import defaultdict, OrderedDict
import io
import pickle
import re
import struct
import zlib

from gold_renpy import _IndexReader, _LITERAL, _python_literal


class _Node:
    def __new__(cls, *args):
        return object.__new__(cls)

    def __init__(self, *args):
        pass

    def __setstate__(self, state):
        for component in state if isinstance(state, tuple) else (state,):
            if isinstance(component, dict):
                self.__dict__.update(component)


class _Expression(str):
    def __new__(cls, value, *args):
        return str.__new__(cls, value)


class _Script(pickle.Unpickler):
    containers = {'defaultdict': defaultdict, 'OrderedDict': OrderedDict, 'list': list, 'dict': dict,
                  'set': set, 'RevertableList': list, 'RevertableDict': dict, 'RevertableSet': set,
                  'PyExpr': _Expression, 'PyCodeString': _Expression}

    def find_class(self, module, name):
        if name in self.containers:
            return self.containers[name]
        # Never import a game-supplied global. Only inert placeholders receive state.
        return type(name, (_Node,), {})


def _inflate(data):
    reader = zlib.decompressobj()
    raw = reader.decompress(data, 64 << 20)
    if not reader.eof:
        raise ValueError('incomplete or oversized script')
    return raw


def _archive(path, language):
    with path.open('rb') as stream:
        magic, index, key = stream.readline(128).split()
        if magic != b'RPA-3.0':
            raise ValueError('unsupported RPA format')
        index, key = int(index, 16), int(key, 16)
        stream.seek(index)
        names = _IndexReader(io.BytesIO(_inflate(stream.read(16 << 20))), encoding='utf-8').load()
        for name, pieces in sorted(names.items()):
            if not name.endswith('.rpyc') or (name.startswith('tl/') and not name.startswith(language)):
                continue
            buf = bytearray()
            for raw_offset, raw_size, first in pieces:
                offset, size = raw_offset ^ key, raw_size ^ key
                length = size - len(first)
                if not 0 <= length <= index - offset or size + len(buf) > 32 << 20:
                    raise ValueError('invalid archive script extent')
                stream.seek(offset)
                buf.extend(first)
                buf.extend(stream.read(length))
            yield name, bytes(buf)


def _walk(nodes):
    for node in nodes:
        name = type(node).__name__
        yield name, node
        if name == 'If':
            for _, branch in node.entries:
                yield from _walk(branch)
        elif name == 'Menu':
            for _, _, branch in node.items:
                yield from _walk(branch or [])
        elif name != 'Translate' and isinstance(getattr(node, 'block', None), list):
            yield from _walk(node.block)


def _script(data):
    if not data.startswith(b'RENPY RPC2'):
        raise ValueError('expected RPC2 script')
    slot, start, length = struct.unpack_from('<III', data, 22)
    if slot != 2 or start + length > len(data):
        raise ValueError('missing compiled translation slot')
    obj = _Script(io.BytesIO(_inflate(data[start:start+length])), encoding='utf-8').load()
    return _walk(obj[1])


def _messages(path):
    text = path.read_text(encoding='utf-8-sig')
    sender = rf'(?:{_LITERAL}|[\w.]+(?:\[{_LITERAL}\])?)'
    call = re.compile(rf'\bsend_phone_message\s*\(\s*{sender}\s*,\s*(?:_\(\s*)?({_LITERAL})')
    for line, statement in enumerate(text.splitlines(), 1):
        if statement.lstrip().startswith('#'):
            continue
        for match in call.finditer(statement):
            value = _python_literal(match[1])
            if value and value.strip():
                yield line, value


def _records(name, data, declarations, strings, originals, localized):
    file = name[:-1]
    for typ, obj in _script(data):
        line = getattr(obj, 'linenumber', 0)
        if typ == 'TranslateString' and localized:
            if obj.old.strip() and obj.new.strip():
                strings[obj.old].append((file, line, obj.new))
        elif typ == 'Menu' and not localized:
            for label, _, block in obj.items:
                if block is not None and label.strip():
                    originals.append((file, line, 'choice', None, label, None))
        elif typ in ('Translate', 'TranslateSay', 'Say'):
            block = obj.block if typ == 'Translate' else [obj]
            words = [n for n in block if type(n).__name__ in ('Say', 'TranslateSay')]
            for i, word in enumerate(words):
                identifier = getattr(obj, 'identifier', None)
                addr = (identifier, i) if identifier else None
                if not word.what.strip():
                    continue
                if localized:
                    if addr:
                        declarations[addr].add(word.what)
                else:
                    speaker = getattr(word, 'who', None)
                    originals.append((file, word.linenumber, 'dialogue' if speaker else 'narration',
                                      speaker, word.what, addr))


def read(case, root):
    key = case['id']
    language = 'tl/' + {'mybully': 'chinese', 'myplace': 'schinese', 'agent17': 'chinese_simplified',
                        'scarlet-040': 'none'}.get(key, 'chinese') + '/'
    game = root / 'game'
    files, originals = [], []
    declarations, strings = defaultdict(set), defaultdict(list)
    if key in ('agent17', 'scarlet-042'):
        archive = game / 'archive.rpa'
        files.append(archive)
        for name, raw in _archive(archive, language):
            _records(name, raw, declarations, strings, originals, name.startswith(language))
    else:
        for path in sorted(game.rglob('*.rpyc')):
            name = path.relative_to(game).as_posix()
            if name.startswith('tl/') and not name.startswith(language):
                continue
            files.append(path)
            _records(name, path.read_bytes(), declarations, strings, originals, name.startswith(language))
        if key == 'mybully':
            for path in sorted(game.glob('*.rpy')):
                files.append(path)
                for line, text in _messages(path):
                    originals.append((path.name, line, 'message', None, text, None))
    if not declarations and case['reader'] != 'script':
        raise ValueError('missing Chinese dialogue declarations')
    rows = []
    used = set()
    for index, (file, line, kind, speaker, src, identifier) in enumerate(originals):
        if identifier:
            options = sorted(declarations.get(identifier, ()))
        else:
            used.add(src)
            options = sorted({t[2] for t in strings.get(src, ())})
        rows.append(dict(position=f'{file}:{line}:{index}', src=src, dst=options[0] if len(options) == 1 else '',
                         dst_variants=options if len(options) > 1 else [], file=file, api_position=line,
                         kind=kind, speaker=speaker, speaker_field='speaker_id', reference_group=kind))
    for src, locations in strings.items():
        if src not in used:
            for file, line, dst in locations:
                rows.append(dict(position=f'{file}:{line}:string:{len(rows)}', src=src, dst=dst,
                                 reference_group='strings'))
    if case['reader'] != 'script' and not any(r['dst'] for r in rows if r['reference_group'] == 'dialogue'):
        raise ValueError('no Chinese dialogue ID pairs')
    return rows, files
