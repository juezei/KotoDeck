"""Independently audited Godot 3 PCK v1 scene properties and GDSC 13 constant slots."""
import hashlib
import json
import re
import struct


# Reviewed in the shipped Level script: the two literal assignments to Countdown Label.text.
# Pin the exact script before using offsets. A new edition needs a fresh slot audit.
LEVEL_SHA256 = '2784690c2a294d037fb73ba254dbc7f32bfb597094cba1d34abb4dd7a0196afb'


def read(case, root):
    path = root / 'Pong.pck'
    data = path.read_bytes()
    if struct.unpack_from('<4sII', data) != (b'GDPC', 1, 3):
        raise ValueError('expected Godot 3 PCK v1')
    count, = struct.unpack_from('<I', data, 84)
    if count != 35:
        raise ValueError('unexpected Pong resource inventory')
    pos = 88
    files = {}
    for _ in range(count):
        size, = struct.unpack_from('<I', data, pos)
        pos += 4
        name = data[pos:pos + size].rstrip(b'\0').decode()
        pos += size
        offset, length, checksum = struct.unpack_from('<QQ16s', data, pos)
        pos += 32
        content = data[offset:offset + length]
        if (name in files or len(content) != length
                or hashlib.md5(content, usedforsecurity=False).digest() != checksum):
            raise ValueError(f'invalid resource {name}')
        files[name] = content
    rows = []
    for name, content in files.items():
        if name.endswith('.tscn'):
            for line, raw in enumerate(content.decode().splitlines(), 1):
                if re.match(r'^text\s*=', raw):
                    value = json.loads(raw.split('=', 1)[1])
                    if any(char.isalpha() for char in value):
                        rows.append(dict(position=f'{name}:{line}', src=value, dst='', kind='ui'))
    name = 'res://Level/level.gdc'
    script = files[name]
    if hashlib.sha256(script).hexdigest() != LEVEL_SHA256:
        raise ValueError('level script changed, recheck literal assignments')
    for offset in (604, 664):
        tag, size = struct.unpack_from('<II', script, offset)
        if tag != 4 or not 0 < size <= len(script) - offset - 8:
            raise ValueError('invalid string slot')
        value = script[offset + 8:offset + 8 + size].decode()
        rows.append(dict(position=f'{name}@{offset}', src=value, dst='', kind='ui'))
    return rows, [path]
