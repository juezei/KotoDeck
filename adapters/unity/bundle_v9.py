"""Single-CAB UnityFS 9 localization bundles. Validate directory and object boundaries first."""
from pathlib import PurePosixPath
import struct

from .languages import locale, split_locale
from .raw_string_table import _MAX_ENTRIES, _MAX_OBJECT, _MAX_STRING, _Reader, _STRING_BUNDLE, _read_metadata

_MAX_BUNDLE = 64 << 20
_MAGIC = b'UnityFS\0\0\0\0\x09'


def _cab(data):
    import lz4.block

    header = data.index(b'\0', data.index(b'\0', 12, 128) + 1, 256) + 1
    size, packed, unpacked, flags = struct.unpack_from('>QIII', data, header)
    if size != len(data) or flags != 0x243 or not 20 <= unpacked <= 1 << 20:
        raise ValueError('unsupported UnityFS 9 header')
    start = (header + 35) & ~15
    base = (start + packed + 15) & ~15
    directory = lz4.block.decompress(data[start:start + packed], unpacked)
    count, = struct.unpack_from('>I', directory, 16)
    if len(directory) != unpacked or not 0 < count <= 8192:
        raise ValueError('invalid UnityFS 9 block count')
    files, offset, length, kind = struct.unpack_from('>IQQI', directory, 20 + count * 18)
    if (files, offset, kind) != (1, 0, 4) or not 48 <= length <= _MAX_BUNDLE:
        raise ValueError('expected one serialized file')
    result = bytearray()
    previous = 0
    for i in range(count):
        raw, compressed, mode, at = struct.unpack_from('>IIHQ', directory, 20 + 18 * i)
        if (not 0 < raw <= length - len(result) or mode not in (0, 2, 3) or at < previous
                or not 0 < compressed <= size - base - at):
            raise ValueError('invalid UnityFS 9 block bounds')
        block = data[base + at:base + at + compressed]
        decoded = lz4.block.decompress(block, raw) if mode else block
        if len(decoded) != raw:
            raise ValueError('invalid UnityFS 9 block size')
        result.extend(decoded)
        previous = at + compressed
    if len(result) != length:
        raise ValueError('incomplete serialized file')
    return bytes(result)


def _objects(cab):
    version, = struct.unpack_from('>I', cab, 8)
    size, first = struct.unpack_from('>QQ', cab, 24)
    if version != 26 or cab[16] or size != len(cab) or not 48 < first < min(size, 4 << 20):
        raise ValueError('unsupported serialized file')
    # v26 has variable-length type metadata. Accept only a unique object table with
    # contiguous, 16-byte aligned extents spanning the complete data section.
    candidates = []
    for pos in range(48, first - 24, 4):
        count, = struct.unpack_from('<I', cab, pos)
        end = pos + 4 + 24 * count
        if not 2 <= count <= 8192 or end > first or cab[pos + 12:pos + 20] != bytes(8):
            continue
        last = 0
        objects = {}
        for key, offset, length, kind in struct.iter_unpack('<qQIi', memoryview(cab)[pos + 4:end]):
            if (not key or key in objects or offset != (last + 15) & ~15 or kind not in (0, 1)
                    or not 32 <= length <= _MAX_OBJECT or first + offset + length > size):
                break
            last = offset + length
            objects[key] = (kind, first + offset, first + last)
        else:
            if first + last == size and sum(kind for kind, _, _ in objects.values()) == 1:
                candidates.append(objects)
    if len(candidates) != 1:
        raise ValueError('missing or ambiguous v26 object directory')
    for kind, start, end in candidates[0].values():
        if kind == 0:
            yield _Reader(cab[start:end], '<')


def _table(reader, language):
    if reader.read('iqI') != (0, 0, 1) or not reader.read('iq')[1]:
        raise ValueError('invalid v26 script header')
    name = reader.string(512)
    collection, suffix = split_locale(name)
    if not collection or suffix != language or reader.read('i') != (3,):
        raise ValueError('invalid localization object')
    reader.take(reader.count(1 << 20, 1))
    code = reader.string(64)
    if locale(code) != language or not reader.read('iq')[1]:
        raise ValueError('invalid locale or shared data')
    references, ids, rows = set(), set(), []
    _read_metadata(reader, references)
    for _ in range(reader.count(_MAX_ENTRIES, 16)):
        key, = reader.read('q')
        if not key or key in ids:
            raise ValueError('invalid StringTable key')
        ids.add(key)
        rows.append(dict(m_Id=key, m_Localized=reader.string(_MAX_STRING)))
        _read_metadata(reader, references)
    if reader.remaining:
        raise ValueError('trailing v26 data')
    return dict(m_Name=name, m_LocaleId=dict(m_Code=code), m_TableData=rows)


def string_tables(stream, rel):
    match = _STRING_BUNDLE.fullmatch(PurePosixPath(rel).name)
    if not match or not (language := locale(match[1])):
        return None
    header = stream.read(12)
    stream.seek(0)
    if header != _MAGIC:
        return None
    cab = _cab(stream.read(_MAX_BUNDLE + 1))
    return [_table(reader, language) for reader in _objects(cab)]
