"""Read Godot localization resources from the five installed PCKs without starting Godot."""
from collections import defaultdict
import csv
import io
import json
import re
import struct
import subprocess

from gold_assets import _pair


PATTERNS = {'gamblers': r'.*/locales/.*\.csv', '30days': r'.*timelines/.*\.dtl',
            'alien': r'locale/(en|zh_CN)\.gdc', 'wuxia': r'scripts/.*\.gdc',
            'wakayama': r'.*\.dialogue-.*\.tres'}


def _resources(path, pattern):
    size = path.stat().st_size
    start = 0
    with path.open('rb') as stream:
        if path.suffix.lower() == '.exe':
            stream.seek(-12, 2)
            start = size - 12 - struct.unpack('<Q', stream.read(8))[0]
        stream.seek(start)
        magic, version, major, _, _, flags, base, index = struct.unpack('<4s5IQQ', stream.read(40))
        if magic != b'GDPC' or version not in (2, 4) or major != 4 or flags & 1:
            raise ValueError('unsupported PCK index')
        stream.seek(start + (index if version == 4 else 96))
        count, = struct.unpack('<I', stream.read(4))
        if count > 500_000:
            raise ValueError('invalid PCK size')
        entries = {}
        for _ in range(count):
            length, = struct.unpack('<I', stream.read(4))
            if length > 16384:
                raise ValueError('invalid PCK path')
            name = stream.read(length).rstrip(b'\0').decode('utf-8')
            offset, length, attr = struct.unpack('<QQ16xI', stream.read(36))
            if not re.fullmatch(pattern, name):
                continue
            position = start + base + offset
            if attr or name in entries or position + length > size or length > 64 << 20:
                raise ValueError(f'invalid PCK resource {name}')
            entries[name] = (position, length)
        for name, (position, length) in entries.items():
            stream.seek(position)
            yield name, stream.read(length)


def _script(raw):
    magic, _, size = struct.unpack_from('<4sII', raw)
    if magic != b'GDSC' or size > 64 << 20:
        raise ValueError('invalid GDC')
    data = raw[12:]
    if size:
        try:
            from compression import zstd
        except ImportError:
            code = ("const packed = require('node:fs').readFileSync(0);"
                    "process.stdout.write(require('node:zlib').zstdDecompressSync(packed,{maxOutputLength:67108864}))")
            data = subprocess.run(['node', '-e', code], input=data, capture_output=True, check=True, timeout=30).stdout
        else:
            data = zstd.decompress(data)
        if len(data) != size:
            raise ValueError('incomplete GDC')
    names, count, lines, tokens = struct.unpack_from('<4I', data)
    offset = 16

    def number():
        nonlocal offset
        value, = struct.unpack_from('<I', data, offset)
        offset += 4
        return value

    for _ in range(names):
        chars = number()
        offset += chars * 4
    strings = {}
    for i in range(count):
        tag = number()
        if tag & 255 in (4, 21):
            length = number()
            strings[i] = data[offset:offset+length].decode('utf-8')
            offset += (length + 3) & ~3
        elif tag & 255 in (1, 2, 3):
            offset += 8 if tag & 65536 else 4
        elif tag:
            raise ValueError(f'unsupported GDC constant {tag}')
    return strings, data[offset+16*lines:], tokens


def _locale(raw):
    strings, body, count = _script(raw)
    if len(body) != count * 8:
        raise ValueError('unexpected locale token layout')
    # Constants are interned. Decode each dictionary entry's actual key/value references.
    tokens = [n for n, in struct.iter_unpack('<I4x', body)]
    table = {}
    for i, token in enumerate(tokens):
        if token != 0xd4 or tokens[i-1] & 255 != 0x83 or tokens[i+1] & 255 != 0x83:
            continue
        key = strings[tokens[i-1] >> 8]
        if key in table:
            raise ValueError('duplicate GDC localization key')
        table[key] = strings[tokens[i+1] >> 8]
    if not table or len(table) * 2 != sum(n & 255 == 0x83 for n in tokens):
        raise ValueError('incomplete locale dictionary')
    return table


def _dialogue(name, text):
    groups = defaultdict(list)
    parts = re.split(r'(?m)^"(\d+)": \{\s*$', text.split('\nraw_text =', 1)[0])
    title = ''
    for line, block in sorted(zip(parts[1::2], parts[2::2]), key=lambda x: int(x[0])):
        kind = re.search(r'(?m)^"type": &"(title|dialogue|response)"', block)
        if not kind:
            continue
        at = block.index('"text": ') + len('"text": ')
        value, _ = json.JSONDecoder(strict=False).raw_decode(block[at:])
        if kind[1] == 'title':
            title = value
        elif value.strip():
            groups[title].append((line, kind[1], value))
    for title, cn in groups.items():
        if not title.endswith('Chi'):
            continue
        jp = groups.get(title[:-3] + 'Jap', [])
        if [kind for _, kind, _ in jp] == [kind for _, kind, _ in cn]:
            for (line, _, src), (_, _, dst) in zip(jp, cn):
                yield from _pair(f'{name}#{line}', src, dst)
        else:
            for line, _, value in cn:
                yield from _pair(f'{name}#{line}', '', value)
            for line, _, value in jp:
                yield from _pair(f'{name}#{line}', value, '')


def _rows(key, files):
    if key == 'alien':
        en, cn = (_locale(files[f'locale/{lang}.gdc']) for lang in ('en', 'zh_CN'))
        for label in sorted(en.keys() | cn.keys()):
            yield from _pair(label, en.get(label), cn.get(label))
        return
    for name, raw in files.items():
        if key == 'wuxia':
            strings, _, _ = _script(raw)
            for index, value in strings.items():
                if re.search('[一-龥]', value):
                    yield from _pair(f'{name}#{index}', value, value)
            continue
        text = raw.decode('utf-8-sig')
        if key == 'gamblers':
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                yield from _pair(f'{name}:{reader.line_num}', row['en'].strip(), row['zh-CN'] or row['zh-TW'])
        elif key == '30days':
            for line, statement in enumerate(text.splitlines(), 1):
                value = statement.strip().split(' #id:', 1)[0]
                if value.startswith('[text_input '):
                    value = value.split('text="')[1].split('"')[0]
                elif value.startswith(('[', '#', 'if ', 'set ', 'label ', 'jump ', 'do ')):
                    continue
                value = value.partition(': ')[2] if ': ' in value else value.removeprefix('- ')
                if re.search('[一-龥]', value):
                    yield from _pair(f'{name}:{line}', value, value)
        elif key == 'wakayama':
            yield from _dialogue(name, text)


def read(case, root):
    key = case['id']
    path, = root.iterdir()
    files = dict(_resources(path, PATTERNS[key]))
    rows = list(_rows(key, files))
    if not any(row['dst'] for row in rows):
        raise ValueError('missing PCK translation table')
    return rows, [path]
