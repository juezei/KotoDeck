"""Read literal UI assignments from Godot 3 GDScript tokenizer buffers (v13)."""
import struct

from adapters.base import is_resource_path

# GDScript tokens use the low 7 bits for the kind. Long tokens carry the
# identifier or constant index above the first byte.
_IDENTIFIER, _CONSTANT, _ASSIGN, _PERIOD, _NEWLINE = 1, 2, 23, 84, 89
_PROPERTIES = {'text', 'bbcode_text', 'hint_tooltip', 'placeholder_text', 'dialog_text', 'window_title'}
_FIXED_SIZE = {0: 0, 1: 4, 2: 4, 3: 4, 65538: 8, 65539: 8, 5: 8, 6: 16, 7: 12, 14: 16}
_IDENTIFIER_BYTES = bytes(x ^ 0xb6 for x in range(256))


def _tokens(data, start, count, names, constants):
    pos = start
    for _ in range(count):
        if pos >= len(data):
            raise ValueError('truncated GDSC token stream')
        token = data[pos]
        if token & 128:
            token, = struct.unpack_from('<I', data, pos)
            pos += 4
        else:
            pos += 1
        kind, index = token & 127, token >> 8
        if (kind == _IDENTIFIER and index >= names) or (kind == _CONSTANT and index >= constants):
            raise ValueError('invalid GDSC token reference')
        yield kind, index
    if pos != len(data):
        raise ValueError('unexpected GDSC trailing data')


def ui_assignments(rel, data):
    magic, version, names, constants, lines, count = struct.unpack_from('<4s5I', data)
    if magic != b'GDSC' or version != 13 or names + constants > 200_000 or count > 1_000_000:
        raise ValueError('unsupported GDSC buffer')
    pos = 24
    end = len(data) - lines * 8 - count
    properties = set()
    for i in range(names):
        size, = struct.unpack_from('<I', data, pos)
        pos += 4
        if not 0 < size <= 65536 or pos + size > end:
            raise ValueError('invalid GDSC identifier size')
        name = data[pos:pos + size].translate(_IDENTIFIER_BYTES).rstrip(b'\0').decode('utf-8')
        if name in _PROPERTIES:
            properties.add(i)
        pos += size
    strings = {}
    for i in range(constants):
        tag, = struct.unpack_from('<I', data, pos)
        pos += 4
        if tag == 4:
            size, = struct.unpack_from('<I', data, pos)
            pos += 4
            if size > 1 << 20 or pos + size > end:
                raise ValueError('invalid GDSC string length')
            strings[i] = data[pos:pos + size].decode('utf-8')
            pos += (size + 3) & ~3
        elif tag in _FIXED_SIZE:
            pos += _FIXED_SIZE[tag]
        else:
            raise ValueError(f'unsupported GDSC variant {tag}')
    if pos > end:
        raise ValueError('invalid GDSC line table')

    # Only complete .text = "..." style statements. Node paths, debugging
    # strings and fragments of concatenated expressions are not UI labels.
    recent = []
    rows = []
    stream = _tokens(data, pos + lines * 8, count, names, constants)
    for ordinal, (kind, index) in enumerate(stream):
        if kind == _NEWLINE and len(recent) == 4:
            dot, field, op, value = recent
            if (dot[0] == _PERIOD and field[0] == _IDENTIFIER and field[1] in properties
                    and op[0] == _ASSIGN and value[0] == _CONSTANT):
                text = strings.get(value[1], '')
                if '\0' not in text and any(c.isalpha() for c in text) and not is_resource_path(text):
                    node = ordinal - 1
                    rows.append(dict(id=f'{rel}:{node}', file=rel, node=[node], type='godot_gdc',
                                     kind='ui', text=text, dst=''))
        recent = [*recent[-3:], (kind, index)]
    return rows
