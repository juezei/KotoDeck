"""Independent UE localizations on the two original, unencrypted UE5 installs."""
from collections import Counter
import re
import struct
import subprocess

from gold_assets import _pair
from run_comparison import REPO


def _decode(blocks):
    helper = REPO / 'cache/official-comparison/ue-blocks/release/ue_blocks.exe'
    if not helper.is_file():
        raise FileNotFoundError('建库需先编译 ue_blocks，请见 09-全库固定参考集.md')
    payload = bytearray()
    size = 0
    for packed, count in blocks:
        payload.extend(struct.pack('<II', len(packed), count))
        payload.extend(packed)
        size += count
    payload.extend(bytes(8))
    data = subprocess.run([helper], input=payload, capture_output=True, timeout=120, check=True).stdout
    if size != len(data):
        raise ValueError('incomplete Kraken output')
    return data


class Cursor:
    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def number(self):
        n, = struct.unpack_from('<i', self.data, self.pos)
        self.pos += 4
        return n

    def text(self):
        length = self.number()
        if not length:
            return ''
        size = length if length > 0 else -2 * length
        if size > len(self.data) - self.pos:
            raise ValueError('truncated FString')
        start = self.pos
        self.pos += size
        value = self.data[start:self.pos].decode('utf-8' if length > 0 else 'utf-16le')
        if not value.endswith('\0'):
            raise ValueError('invalid FString terminator')
        return value[:-1]


def _locres(raw):
    if not raw.startswith(bytes.fromhex('0e147475674a03fc4a15909dc3377f1b03')):
        raise ValueError('unsupported locres version')
    offset, total, groups = struct.unpack_from('<QII', raw, 17)
    cursor = Cursor(raw, offset)
    values = []
    refs = []
    for _ in range(cursor.number()):
        values.append(cursor.text())
        refs.append(cursor.number())
    if cursor.pos != len(raw):
        raise ValueError('trailing locres strings')
    cursor.pos = 33
    table = {}
    usage = Counter()
    for _ in range(groups):
        cursor.number()  # namespace hash
        namespace = cursor.text()
        for _ in range(cursor.number()):
            cursor.number()  # key hash
            key = cursor.text()
            source_hash = cursor.number()
            index = cursor.number()
            address = namespace, key, source_hash
            if address in table or not 0 <= index < len(values):
                raise ValueError('invalid locres entry')
            table[address] = values[index]
            usage[index] += 1
    if total != len(table) or cursor.pos != offset or any(usage[i] != n for i, n in enumerate(refs)):
        raise ValueError('incomplete locres')
    return table


def _resource(data, entry):
    flags, start, size = struct.unpack_from('<III', data, entry)
    _, packed, actual, codec = struct.unpack_from('<QQQI', data, start)
    if flags >> 29 != 7 or size != actual or size > 32 << 20 or flags & (1 << 22):
        raise ValueError('unexpected game resource')
    if not codec and packed == size:
        return data[start+53:start+53+size]
    count, = struct.unpack_from('<I', data, start+48)
    if codec != 1 or count != (size + 65535) // 65536:
        raise ValueError('unexpected compression method or block count')
    blocks = []
    for i in range(count):
        a, b = struct.unpack_from('<QQ', data, start + 52 + 16*i)
        if not 0 < a < b <= len(data) - start:
            raise ValueError('invalid locres block')
        blocks.append((data[start+a:start+b], min(65536, size-i*65536)))
    if sum(len(chunk) for chunk, _ in blocks) != packed:
        raise ValueError('incomplete locres blocks')
    return _decode(blocks)


def languages(path, wanted):
    data = path.read_bytes()
    if data[-205] or not data[-204:].startswith(bytes.fromhex('e1126f5a0b000000')):
        raise ValueError('expected plain PAK v11 index')
    index, = struct.unpack_from('<Q', data, len(data)-196)
    cursor = Cursor(data, index)
    cursor.text()  # mount point
    cursor.pos += 12  # count and path hash seed
    for _ in range(2):
        if cursor.number() != 1:
            raise ValueError('missing PAK index')
        directory, length = struct.unpack_from('<QQ', data, cursor.pos)
        cursor.pos += 36
    entries = cursor.number()
    found = {}
    for match in re.finditer(rb'Content/Localization/Game/([\w-]+)/\0\x01\0\0\0\x0c\0\0\0Game\.locres\0',
                             data[directory:directory+length]):
        tag = match[1].decode('ascii')
        if tag in wanted:
            offset, = struct.unpack_from('<i', data, directory+match.end())
            if not 0 <= offset < entries or tag in found:
                raise ValueError('duplicate or invalid localization path')
            found[tag] = _locres(_resource(data, cursor.pos + offset))
    if found.keys() != set(wanted):
        raise ValueError('missing Game.locres')
    return found


def _director_table(raw):
    header, = struct.unpack_from('<I', raw, 4)
    strings, length = struct.unpack_from('<II', raw, 52)
    start = 68 + strings * 8
    at = start + strings * 2
    end = at + length
    names = []
    for code, in struct.iter_unpack('>H', raw[start:at]):
        wide = bool(code & 32768)
        size = (code & 32767) * (2 if wide else 1)
        names.append(raw[at:at+size].decode('utf-16le' if wide else 'utf-8'))
        at += size
    if at != end or end > header:
        raise ValueError('incomplete UE name map')
    cursor = Cursor(raw, header + 10)
    records = {}
    for _ in range(cursor.number()):
        key = (names[cursor.number()], cursor.number())
        if key in records or raw[cursor.pos:cursor.pos+2] != bytes((0, 7)):
            raise ValueError('unexpected dialogue fields or duplicate key')
        cursor.pos += 2
        records[key] = cursor.text(), cursor.text()
        cursor.text()  # audio cue
    if raw[cursor.pos:] != bytes.fromhex('c1832a9e'):
        raise ValueError('incomplete dialogue table')
    return records


def _director(store):
    tables = {}
    for name, index in store.entries:
        if name.startswith(('Cn_', 'En_')) and name.endswith('.uasset'):
            if name in tables:
                raise ValueError('duplicate dialogue asset')
            tables[name] = _director_table(store.read(index))
    en = {n[3:] for n in tables if n.startswith('En_')}
    cn = {n[3:] for n in tables if n.startswith('Cn_')}
    if len(cn) != 101 or en != cn:
        raise ValueError('incomplete dialogue assets')
    for name in sorted(en):
        english = tables['En_' + name]
        chinese = tables['Cn_' + name]
        for key in sorted(english.keys() | chinese.keys()):
            left, speaker = english.get(key, ('', ''))
            right, _ = chinese.get(key, ('', ''))
            yield from _pair(f'{name}/{key[0]}:{key[1]}', left, right, speaker=speaker)


def read(case, root):
    from ue_assets import IoStore
    director = case['id'] == 'director'
    pak = max(root.rglob('*.pak'), key=lambda path: path.stat().st_size)
    toc = pak.with_suffix('.utoc')
    store = IoStore(toc)
    lang = 'zh-Hans' if director else 'zh-TW'
    data = languages(pak, ['en', lang])
    en, cn = data['en'], data[lang]
    rows = []
    for address in sorted(en.keys() | cn.keys()):
        group, key, checksum = address
        pos = f'Game.locres/{group}/{key}/{checksum}'
        rows.extend(_pair(pos, en.get(address), cn.get(address)))
    if director:
        rows.extend(_director(store))
    else:
        from gold_idol import dialogue
        rows.extend(dialogue(store))
    return rows, [pak, toc, store.file]
