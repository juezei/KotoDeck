"""Read Godot 4 tokenized localization dictionaries without executing GDScript."""
from pathlib import PurePosixPath
import struct

from core.common import CJK_RE
from .gdscript3 import ui_assignments
from .localization import _chinese_pair, _CHINESE_COLUMNS, _SOURCE_COLUMNS

_MAX_BYTES = 16 << 20


def _decode(raw):
    magic, version, size = struct.unpack_from('<4sII', raw)
    if magic != b'GDSC' or version != 101 or size > _MAX_BYTES:
        raise ValueError('unsupported GDC header or size')
    data = raw[12:]
    if size:
        import zstandard
        try:
            declared = zstandard.frame_content_size(data)
            if declared not in (-1, size):
                raise ValueError('invalid GDC frame size')
            data = zstandard.ZstdDecompressor(max_window_size=_MAX_BYTES // 1024).decompress(
                data, max_output_size=size, allow_extra_data=False)
        except zstandard.ZstdError as exc:
            raise ValueError('invalid GDC compression') from exc
        if len(data) != size:
            raise ValueError('truncated GDC frame')
    identifiers, constants, lines, tokens = struct.unpack_from('<4I', data)
    offset = 16
    end = len(data) - lines * 16 - tokens * 8
    if identifiers + constants > 300_000 or end < offset or tokens > 1_000_000:
        raise ValueError('invalid GDC counts')
    for _ in range(identifiers):
        length, = struct.unpack_from('<I', data, offset)
        offset += 4 + 4 * length
    strings = {}
    for index in range(constants):
        tag, = struct.unpack_from('<I', data, offset)
        offset += 4
        if tag in (4, 21):  # String or StringName
            length, = struct.unpack_from('<I', data, offset)
            offset += 4
            if length > 1 << 20 or offset + length > end:
                raise ValueError('invalid GDC string')
            strings[index] = data[offset:offset + length].decode('utf-8')
            offset += (length + 3) & ~3
        elif tag in (1, 2, 3):
            offset += 4
        elif tag in (65538, 65539):
            offset += 8
        elif tag:
            raise ValueError(f'unsupported GDC variant {tag}')
    if offset != end:
        raise ValueError('invalid GDC token offset')
    return strings, data[end + lines * 16:]


def _dictionary(strings, body):
    # Token kind occupies the low byte. Reused strings reference the same constant index.
    words = [word for word, in struct.iter_unpack('<I4x', body)]
    result = {}
    for i in range(1, len(words) - 1):
        if words[i] != 0xd4 or words[i-1] & 255 != 0x83 or words[i+1] & 255 != 0x83:
            continue
        key, value = strings.get(words[i-1] >> 8), strings.get(words[i+1] >> 8)
        if not key or key in result or value is None or '\0' in key or '\0' in value:
            raise ValueError('invalid or ambiguous GDC dictionary entry')
        result[key] = value
    if not result or len(result) * 2 != sum(word & 255 == 0x83 for word in words):
        raise ValueError('incomplete GDC dictionary')
    return result


def _language(stem):
    key = stem.casefold().replace('_', '').replace('-', '')
    return next((group[0] for group in (*_SOURCE_COLUMNS, *_CHINESE_COLUMNS) if key in group), None)


class CompiledScripts:
    def __init__(self):
        self.locales = {}
        self.read = 0

    def ingest(self, rel, data):
        if data.startswith(b'GDSC\x0d\x00\x00\x00'):
            rows = ui_assignments(rel, data)
            self.read += 1
            return rows
        path = PurePosixPath(rel)
        is_locale = path.parent.name.lower() in ('locale', 'locales', 'localization', 'translations', 'i18n')
        language = _language(path.stem) if is_locale else None
        if is_locale and not language:
            return []
        strings, body = _decode(data)
        if is_locale:
            table = _dictionary(strings, body)
            self.locales.setdefault(path.parent, {}).setdefault(language, (rel, table))
            rows = []
        else:
            rows = [dict(id=f'{rel}:{i}', file=rel, node=[i], type='godot_gdc', kind='unknown', text=value, dst='')
                    for i, value in strings.items() if '\0' not in value and CJK_RE.search(value)
                    and not value.startswith(('res://', 'user://', 'http://', 'https://'))]
        self.read += 1
        return rows

    def entries(self):
        for tables in self.locales.values():
            source = next((g[0] for g in _SOURCE_COLUMNS if g[0] in tables), None)
            targets = [tables[g[0]][1] for g in _CHINESE_COLUMNS if g[0] in tables]
            if not source:
                continue
            rel, values = tables[source]
            for key, text in values.items():
                if not text.strip():
                    continue
                dst = next((t[key] for t in targets if key in t and _chinese_pair(text, t[key])), '')
                row = dict(id=f'{rel}:{key}', file=rel, node=[key], type='godot_gdc', kind='unknown', text=text, dst=dst)
                if dst:
                    row['translation_source'] = 'builtin'
                yield row
