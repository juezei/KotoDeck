"""Read the Butterfly Soup 2.20 script and official Traditional Chinese RPA members.

Positions name a physical source line in the archive. Engine strings with an
explicit old/new pair use their translation declaration's position instead.
"""

import ast
from collections import defaultdict
from hashlib import md5
import io
from pathlib import Path, PurePosixPath
import pickle
import re
import zlib

_INDEX_LIMIT = 8 << 20
_SCRIPT_LIMIT = 8 << 20
_LANGUAGE = 'tl/traditional_chinese'
_CHAPTERS = ('1_diya.rpy', '2_noelle.rpy', '3_akarsha.rpy', '4_min.rpy')
_SOURCE_FILES = (*_CHAPTERS, 'gui.rpy', 'options.rpy', 'screens.rpy', 'script.rpy')
_LITERAL = r'''(?:"(?:[^"\\]|\\[\s\S])*"|'(?:[^'\\]|\\[\s\S])*'|`(?:[^`\\]|\\[\s\S])*`)'''
_TOKENS = re.compile(rf'{_LITERAL}|#[^\n]*|\n')
_TRANSLATE = re.compile(r'^translate traditional_chinese (\w+)\s*:$')
_LABEL = re.compile(r'label\s+([\w.]+)')
_CHARACTER = re.compile(r'^\s*define\s+(\w+)\s*=\s*(?:Dynamic)?Character\s*\(', re.M)
_SAY = re.compile(rf'(?:(\w+)\s+)?(r?{_LITERAL})(.*)', re.S)
_STRING_PAIR = re.compile(rf'(old|new)\s+(r?{_LITERAL})\s*', re.S)
_STRING_CALL = re.compile(rf'(?<![\w.])_\s*\(\s*(r?{_LITERAL})\s*\)', re.S)
_SCREEN_TEXT = re.compile(rf'(?:text|textbutton|label)\s+(r?{_LITERAL})', re.S)
_ARTICLE_TAG = re.compile(r'\{[^{}]*\}')
_STRING_TAG = re.compile(r'\{#.*?\}')
_ESCAPE = re.compile(r'\\(u([0-9a-fA-F]{1,4})|.)')


def _legacy_bytes(value, encoding):
    if type(value) is not str or encoding != 'latin1':
        raise ValueError('invalid RPA index byte representation')
    return value.encode('latin1')


class _IndexReader(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) == ('_codecs', 'encode'):
            return _legacy_bytes
        raise pickle.UnpicklingError(f'unexpected RPA index global {module}.{name}')

    def persistent_load(self, pid):
        raise pickle.UnpicklingError('unexpected persistent RPA index reference')


def _archive_scripts(path):
    with path.open('rb') as stream:
        header = stream.readline(128)
        magic, offset_text, key_text = header.split()
        if magic != b'RPA-3.0':
            raise ValueError('expected RPA-3.0')
        offset, key = int(offset_text, 16), int(key_text, 16)
        if offset < len(header) or not 0 <= key <= 0xffffffff:
            raise ValueError('invalid RPA header')
        stream.seek(offset)
        compressed = stream.read(_INDEX_LIMIT + 1)
        if len(compressed) > _INDEX_LIMIT:
            raise ValueError('oversized compressed RPA index')
        inflater = zlib.decompressobj()
        index_data = inflater.decompress(compressed, _INDEX_LIMIT + 1)
        if len(index_data) > _INDEX_LIMIT or not inflater.eof or inflater.unused_data:
            raise ValueError('invalid or oversized RPA index')
        index = _IndexReader(io.BytesIO(index_data), encoding='bytes').load()
        if type(index) is not dict:
            raise ValueError('invalid RPA member directory')

        allowed = set(_SOURCE_FILES) | {f'{_LANGUAGE}/{name}' for name in (*_SOURCE_FILES, 'common.rpy')}
        scripts = {}
        for name, chunks in index.items():
            name = name.decode('utf-8') if isinstance(name, bytes) else name
            if name not in allowed:
                continue
            if name in scripts or type(chunks) is not list or not chunks:
                raise ValueError(f'invalid RPA member {name}')
            payload = bytearray()
            for chunk in chunks:
                if not isinstance(chunk, tuple) or len(chunk) not in (2, 3):
                    raise ValueError(f'invalid RPA chunk for {name}')
                raw_start, raw_size = chunk[:2]
                prefix = chunk[2] if len(chunk) == 3 else b''
                if isinstance(prefix, str):
                    prefix = prefix.encode('latin1')
                if type(raw_start) is not int or type(raw_size) is not int or type(prefix) is not bytes:
                    raise ValueError(f'invalid RPA chunk fields for {name}')
                start, size = raw_start ^ key, raw_size ^ key
                count = size - len(prefix)
                if not (len(header) <= start <= offset and 0 <= count <= offset - start
                        and size <= _SCRIPT_LIMIT - len(payload)):
                    raise ValueError(f'RPA member span out of range for {name}')
                stream.seek(start)
                data = stream.read(count)
                if len(data) != count:
                    raise ValueError(f'truncated RPA member {name}')
                payload.extend(prefix)
                payload.extend(data)
            scripts[name] = payload.decode('utf-8-sig').replace('\r\n', '\n')
        return scripts


def _logical_lines(text, *, comments=False):
    """Keep quoted multiline statements intact and count physical lines from one."""
    start = line = first = 0
    comment_at = None
    for token in _TOKENS.finditer(text + '\n'):
        value = token.group()
        if value[0] == '#':
            if not comments or text[start:token.start()].strip():
                comment_at = token.start()
        elif value == '\n':
            body = text[start:comment_at if comment_at is not None else token.start()]
            if body.strip():
                yield first + 1, len(body) - len(body.lstrip()), body.strip()
            start = token.end()
            comment_at = None
            line += 1
            first = line
        else:
            line += value.count('\n')


def _unescape(match):
    code = match[1]
    if match[2]:
        return chr(int(match[2], 16))
    return {'n': '\n', '[': '[[', '{': '{{', '%': '%%'}.get(code, code)


def _renpy_literal(token):
    if token.startswith('r'):
        return token[2:-1]
    return _ESCAPE.sub(_unescape, re.sub(r'\s+', ' ', token[1:-1]))


def _python_literal(token):
    try:
        value = ast.literal_eval(token)
    except (SyntaxError, ValueError):
        return None
    return value if isinstance(value, str) else None


def _say(line, characters):
    match = _SAY.fullmatch(line)
    if not match:
        return None
    who, token, tail = match.groups()
    if who and who not in characters:
        return None
    return who, _renpy_literal(token), tail.strip()


def _visible(text):
    return text is not None and bool(_ARTICLE_TAG.sub('', text).strip())


def _translate_id(label, who, text, tail):
    encoded = text.replace('\\', '\\\\').replace('\n', '\\n').replace('"', '\\"')
    encoded = re.sub(r'(?<= ) ', r'\\ ', encoded)
    code = ' '.join(part for part in (who, f'"{encoded}"', tail) if part)
    # Ren'Py's script ID is a compatibility identifier, not a cryptographic use.
    digest = md5((code + '\r\n').encode('utf-8'), usedforsecurity=False).hexdigest()[:8]
    return f'{label.replace(".", "_")}_{digest}' if label else digest


def _translation_rows(scripts, characters):
    dialogue = {}
    strings = defaultdict(set)
    declarations = []
    for member in sorted(scripts):
        if not member.startswith(_LANGUAGE + '/'):
            continue
        mode = None
        sources, targets = [], []
        old = None

        def save_block(mode, sources, targets):
            if mode and mode != 'strings' and len(sources) == len(targets) == 1:
                if mode in dialogue:
                    raise ValueError(f'duplicate translation ID {mode}')
                dialogue[mode] = (sources[0], targets[0][1])

        for number, indent, line in _logical_lines(scripts[member], comments=True):
            if not indent and not line.startswith('#'):
                save_block(mode, sources, targets)
                match = _TRANSLATE.fullmatch(line)
                mode = match[1] if match else None
                sources, targets = [], []
                old = None
                continue
            if not indent:
                continue
            if mode == 'strings':
                match = _STRING_PAIR.fullmatch(line)
                if match and match[1] == 'old':
                    old = number, _renpy_literal(match[2])
                elif match and old:
                    new = _renpy_literal(match[2])
                    strings[old[1]].add(new)
                    declarations.append((member, old[0], old[1], new))
                    old = None
            elif mode:
                if line.startswith('#'):
                    entry = _say(line[1:].lstrip(), characters)
                    if entry is not None:
                        sources.append(entry)
                else:
                    entry = _say(line, characters)
                    if entry is not None:
                        targets.append(entry)
        save_block(mode, sources, targets)
    return dialogue, strings, declarations


def _character_name(who, characters):
    name = who.removesuffix('T')
    if who.startswith('c'):
        name = who[1:].rstrip('0123456789')
    return name if name in characters else who


def _string_target(text, strings):
    key = text if text in strings else _STRING_TAG.sub('', text)
    variants = sorted(target for target in strings.get(key, ()) if target)
    return key, {'dst': variants[0]} if len(variants) == 1 else {
        'dst': '', 'dst_variants': variants,
        'reference_dst_status': 'multiple_declarations' if variants else 'no_declaration',
    }


def _script_rows(member, script, characters, dialogue, strings, used_strings, seen_ids):
    menu = ui_scope = hidden = None
    label, last_chat = '', None
    for number, indent, line in _logical_lines(script):
        if hidden is not None:
            if indent > hidden:
                continue
            hidden = None
        if line.startswith('translate '):
            hidden = indent
            continue
        if menu is not None and indent <= menu:
            menu = None
        if ui_scope is not None and indent <= ui_scope:
            ui_scope = None
        label_match = _LABEL.match(line)
        if label_match:
            new_label = label_match[1]
            label = label.split('.', 1)[0] + new_label if new_label.startswith('.') else new_label
            last_chat = None
        if re.match(r'menu\b', line) and line.endswith(':'):
            menu = indent
        if line.startswith('screen ') and line.endswith(':'):
            ui_scope = indent
        if line == 'nvl clear':
            last_chat = None

        position = f'game/archive.rpa!{member}:{number}'
        expression = _SCREEN_TEXT.match(line) if ui_scope is not None else None
        literals = ([expression[1]] if expression else []) + [
            match[1] for match in _STRING_CALL.finditer(line) if match.start() not in _quoted_offsets(line)
        ]
        for index, token in enumerate(literals, 1):
            text = _python_literal(token)
            if _visible(text):
                key, target = _string_target(text, strings)
                used_strings.add(key)
                yield {'position': f'{position}:ui:{index}', 'src': text, **target, 'kind': 'ui',
                       'file': member, 'api_position': number}

        if member not in _CHAPTERS and menu is None:
            continue
        statement = _say(line, characters)
        if statement is None:
            continue
        who, text, tail = statement
        if who is None and menu is not None and tail.endswith(':'):
            if _visible(text):
                key, target = _string_target(text, strings)
                used_strings.add(key)
                yield {'position': position, 'src': text, **target, 'file': member, 'api_position': number,
                       'kind': 'ui' if member == 'script.rpy' else 'choice'}
            continue
        if tail and not re.fullmatch(r'(?:nointeract(?: with \w+)?|with \w+)', tail):
            continue
        identifier = _translate_id(label, who, text, tail)
        suffix = seen_ids[identifier]
        seen_ids[identifier] += 1
        if suffix:
            identifier += f'_{suffix}'
        pair = dialogue.get(identifier)
        dst = pair[1] if pair and pair[0] == statement else ''
        speaker = None
        if who == 'cSame':
            speaker = last_chat
        elif who not in (None, 'narrator', 'nvl', 'cNarrator', 'cFirstLine', 'extend'):
            speaker = _character_name(who, characters)
            if who.startswith('c'):
                last_chat = speaker
        if _visible(text):
            row = {'position': position, 'src': text, 'dst': dst, 'kind': 'dialogue' if speaker else 'narration',
                   'file': member, 'api_position': number}
            if not dst:
                row['reference_dst_status'] = 'unresolved_translation_block'
            if speaker:
                row.update(speaker=speaker, speaker_field='speaker_id')
            yield row


def _quoted_offsets(line):
    return {index for token in re.finditer(_LITERAL, line) for index in range(token.start(), token.end())}


def read(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    """Return one row per independently located original and the archive read."""
    archive = root / 'game' / 'archive.rpa'
    scripts = _archive_scripts(archive)
    missing = (set(_SOURCE_FILES) | {f'{_LANGUAGE}/{name}' for name in _CHAPTERS}) - scripts.keys()
    if missing:
        raise ValueError(f'Butterfly Soup source or Chinese members missing: {sorted(missing)}')
    characters = set(_CHARACTER.findall(scripts['script.rpy'])) | {'extend', 'nvl'}
    dialogue, strings, declarations = _translation_rows(scripts, characters)
    used_strings = set()
    seen_ids = defaultdict(int)
    rows = []
    for member in sorted(_SOURCE_FILES):
        rows.extend(_script_rows(member, scripts[member], characters, dialogue, strings, used_strings, seen_ids))
    for member, number, old, new in declarations:
        if PurePosixPath(member).name == 'common.rpy' and old not in used_strings and _visible(old) and new:
            rows.append({'position': f'game/archive.rpa!{member}:{number}', 'src': old, 'dst': new,
                         'kind': 'ui', 'reference_group': 'renpy_framework'})
    return rows, [archive]
