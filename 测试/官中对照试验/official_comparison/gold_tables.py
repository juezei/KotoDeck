"""Read shipped Unity StringTables by table name + signed 64-bit entry ID."""
import re
import struct

from gold_unity import _bundle_tables, _Cursor, _fallen_position


def _blocks(payload):
    """UnityFS 9 stores explicit 64-bit block offsets. Support the single-CAB layout here."""
    import lz4.block

    offset = payload.index(b'\0', payload.index(b'\0', 12, 96) + 1, 128) + 1
    size, packed, unpacked, flags = struct.unpack_from('>QIII', payload, offset)
    if size != len(payload) or flags != 0x243 or unpacked > 1 << 20:
        raise ValueError('unsupported UnityFS 9 StringTable header')
    start = (offset + 20 + 15) & ~15
    index = lz4.block.decompress(payload[start:start+packed], unpacked)
    base = (start + packed + 15) & ~15
    count, = struct.unpack_from('>I', index, 16)
    directory = 20 + 18 * count
    members, origin, length, kind = struct.unpack_from('>IQQI', index, directory)
    if (members, origin, kind) != (1, 0, 4) or length > 64 << 20:
        raise ValueError('unexpected CAB directory')
    cab = bytearray()
    for i in range(count):
        raw, compressed, mode, at = struct.unpack_from('>IIHQ', index, 20 + i * 18)
        if raw > length - len(cab) or base + at + compressed > size or mode not in (0, 2, 3):
            raise ValueError('invalid UnityFS block')
        data = payload[base+at:base+at+compressed]
        cab.extend(lz4.block.decompress(data, raw) if mode else data)
    if len(cab) != length or struct.unpack_from('>I', cab, 8)[0] != 26:
        raise ValueError('unexpected serialized StringTable version')
    return bytes(cab)


def _v9_tables(path, locale, values, addresses):
    data = _blocks(path.read_bytes())
    first, = struct.unpack_from('>Q', data, 32)
    cursor = _Cursor(data, '<')
    suffix = ('_' + locale).encode()
    # v26 inserts an object metadata section between the table name and locale.
    marker = re.compile(re.escape(suffix) + rb'\0{0,3}\x03\0\0\0')
    seen = set()
    for found in marker.finditer(data, first):
        end = found.end() - 4
        name_end = found.start() + len(suffix)
        candidates = [at for at in range(end - 4, max(first, end - 520), -4)
                      if struct.unpack_from('<I', data, at)[0] == name_end - at - 4
                      and data[at-28:at-12] == bytes(12) + b'\1\0\0\0']
        if len(candidates) != 1:
            raise ValueError('ambiguous Unity v26 table name')
        table = data[candidates[0]+4:name_end-len(suffix)].decode()
        if table in seen:
            raise ValueError('duplicate table')
        seen.add(table)
        cursor.offset = end + 4
        cursor.take(cursor.count(1 << 20, 1))
        if cursor.string() != locale or not cursor.pointer()[1]:
            raise ValueError('invalid locale or shared data pointer')
        cursor.take(8 * cursor.count(1024, 8))
        for _ in range(cursor.count(100_000, 16)):
            key = (table, cursor.number('q'))
            if key in values:
                raise ValueError(f'duplicate table key {key}')
            values[key] = cursor.string()
            addresses[key] = path
            cursor.take(8 * cursor.count(1024, 8))
    if len(seen) != 41:
        raise ValueError(f'Fallen table count changed: {len(seen)} (expected 41)')


def read(case, root):
    key = case['id']
    title_locale = 'zh-CN' if key in ('dusk', 'dorm', 'office') else 'zh-Hans'
    english, chinese, addresses, files = {}, {}, {}, []
    for path in sorted(root.rglob('localization-string-tables-*.bundle')):
        name = path.name.casefold()
        if '-english' in name:
            lang, target = 'en', english
        elif ('-chinese' in name or '-简体中文' in name) and 'traditional' not in name:
            lang, target = title_locale, chinese
        else:
            continue
        with path.open('rb') as stream:
            v9 = stream.read(12) == b'UnityFS\0\0\0\0\x09'
        reader = _v9_tables if v9 else _bundle_tables
        reader(path, lang, target, addresses if lang == 'en' else {})
        files.append(path)
    if not english or not chinese:
        raise ValueError('missing English or Chinese StringTables')
    rows = []
    for address in sorted(english.keys() | chinese.keys()):
        table, number = address
        src, dst = english.get(address, ''), chinese.get(address, '')
        if src.strip():
            rows.append(dict(position=_fallen_position(*address), src=src, dst=dst,
                             file=addresses[address].relative_to(root).as_posix(), api_position=[table, str(number)]))
        elif dst.strip():
            rows.append(dict(position=_fallen_position(*address), src=dst, dst=dst, reference_group='target_only'))
    if key == 'dusk':
        from gold_assets import dusk_rows
        rows.extend(dusk_rows(root, files))
    if key == 'asagiri':
        from gold_assets import _texts
        path, = root.glob('*_Data/resources.assets')
        files.append(path)
        texts = {name: [line.strip() for line in text.splitlines() if line.strip()]
                 for name, text in _texts(path) if name.startswith('Letter_')}
        en, cn = texts['Letter_En'], texts['Letter_Sc']
        if (len(en), len(cn)) != (21, 20):
            raise ValueError('Letter layout changed')
        # Two lines of the same English sentence occupy one Chinese paragraph.
        en[2:4] = [' '.join(en[2:4])]
        for i, (src, dst) in enumerate(zip(en, cn, strict=True)):
            rows.append(dict(position=f'Letter/{i}', src=src, dst=dst))
    return rows, files
