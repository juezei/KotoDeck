"""Unreal localization resources and cooked, explicitly multilingual data tables."""
from collections import Counter, defaultdict
from pathlib import Path
import re
import struct
import subprocess

from core.common import CJK_RE, HANGUL_RE, KANA_RE, validate
from core.library.text_evidence import classify_text
from .unreal_archive import Container, Reader, packed_locales

_ERRORS = (OSError, ValueError, struct.error, subprocess.SubprocessError)
_CHINESE = ('zh-cn', 'zh-hans', 'zh-tw', 'zh-hant')
_LANG = re.compile(r'(?:^|_)(zh-TW|zh-CN|en|jp|kr)(?=[_-]|$)')


def _row(file, table, key, text, destinations, kind='unknown', speaker=None):
    dst = next((s for s in destinations if s and CJK_RE.search(s) and not KANA_RE.search(s)
                and not HANGUL_RE.search(s) and not validate(text, s, engine='generic')), '')
    row = dict(file=file, id=f'{file}:{table}:{key}', node=[table, str(key)], type='unreal_text',
               text=text, dst=dst, **classify_text(text, kind=kind, speaker=speaker))
    if dst:
        row['translation_source'] = 'builtin'
    return row


def localized_strings(data):
    reader = Reader(data)
    if reader.take(17) != bytes.fromhex('0e147475674a03fc4a15909dc3377f1b03'):
        raise ValueError('unsupported locres version')
    offset, total = reader.unpack('QI')
    pool = Reader(data, offset)
    strings, references = [], []
    for _ in range(pool.count()):
        strings.append(pool.text())
        references.append(pool.count(1_000_000))
    entries, usage = {}, Counter()
    for _ in range(reader.count()):
        reader.take(4)
        namespace = reader.text()
        for _ in range(reader.count()):
            reader.take(4)
            key = reader.text()
            source_hash, index = reader.unpack('II')
            address = namespace, key, source_hash
            if address in entries or index >= len(strings):
                raise ValueError('invalid locres index')
            entries[address] = strings[index]
            usage[index] += 1
    if (len(entries) != total or reader.pos != offset or pool.pos != len(data)
            or any(usage[i] != n for i, n in enumerate(references))):
        raise ValueError('incomplete locres')
    return entries


def _locres_rows(file, tables):
    src = tables.get('en') or tables.get('ja') or {}
    for (group, key, checksum), value in src.items():
        if value.strip():
            destinations = [tables[lang].get((group, key, checksum)) for lang in _CHINESE if lang in tables]
            yield _row(file, 'Game.locres', (group, key, checksum), value, destinations)


def _names(raw, offset, header):
    reader = Reader(raw, offset)
    count = reader.count()
    length, = reader.unpack('I')
    reader.take(8 + count * 8)
    codes = reader.take(count * 2)
    end = reader.pos + length
    names = []
    for code, in struct.iter_unpack('>H', codes):
        size = code & 32767
        names.append(reader.take(2 * size).decode('utf-16le') if code & 32768 else reader.take(size).decode())
    if reader.pos != end or end > header:
        raise ValueError('invalid Unreal name map')
    return names


def _dialogue(raw):
    header, = struct.unpack_from('<I', raw, 4)
    names = _names(raw, 52, header)
    reader = Reader(raw, header + 10)
    rows = {}
    for _ in range(reader.count()):
        index, number = reader.unpack('II')
        if index >= len(names) or reader.take(2) != bytes((0, 7)):
            raise ValueError('unknown dialogue layout')
        key = names[index], number
        if key in rows:
            raise ValueError('duplicate dialogue row')
        rows[key] = reader.text(), reader.text()
        reader.text()  # sound cue
    if reader.take(4) != bytes.fromhex('c1832a9e') or reader.pos != len(raw):
        raise ValueError('unexpected dialogue trailer')
    return rows


def _camera(raw, start):
    names = _names(raw, 44, start)
    reader = Reader(raw, start + 10)
    rows = defaultdict(dict)
    for _ in range(reader.count(32)):
        index, number = reader.unpack('II')
        if index >= len(names) or number:
            raise ValueError('invalid camera language')
        reader.take(3)
        lang = names[index].lower()
        if lang in ('zh-cn', 'zh-tw', 'en'):
            for i in range(4):
                rows[i][lang] = reader.text()
        else:
            break
    return rows


def _multilingual(table, raw):
    start, = struct.unpack_from('<I', raw, 4)
    if table == 'DT_CameraUI_language':
        return _camera(raw, start)
    marker = struct.pack('<I', len(table) + 1) + table.encode('ascii') + b'\0'
    records = []
    for match in re.compile(re.escape(marker)).finditer(raw, start):
        reader = Reader(raw, match.end())
        label = reader.text()
        records.append((label, _LANG.search(label), reader))
    rows = defaultdict(dict)
    if any(tag and tag[1] == 'en' for _, tag, _ in records):
        # Each language has its own FText key. Match the rest of the key, not row order.
        for label, tag, reader in records:
            if tag:
                key = label[:tag.start(1)] + label[tag.end(1):]
                lang = tag[1].lower()
                if lang in rows[key]:
                    raise ValueError('duplicate multilingual field')
                rows[key][lang] = reader.text()
        return rows
    for label, tag, reader in records:
        if not ((tag and tag[1] == 'zh-TW') or label.endswith('_TW')):
            continue
        # Inline Taiwanese, simplified, English, Japanese and Korean cells. Dialogue
        # places Japanese before English. An abbreviated record has no source.
        try:
            values = [reader.text() for _ in range(5)]
        except ValueError:
            continue
        en = values[3] if label.endswith('_DialogueText_TW') else values[2]
        if label in rows:
            raise ValueError('duplicate multilingual row')
        rows[label] = {'zh-tw': values[0], 'zh-cn': values[1], 'en': en}
    return rows


def _assets(store, file, failed, stop_event):
    for name, index in sorted(store.assets.items()):
        if stop_event and stop_event.is_set():
            return
        try:
            if name.startswith('En_') and 'Cn_' + name[3:] in store.assets:
                en = _dialogue(store.read(index))
                cn = _dialogue(store.read(store.assets['Cn_' + name[3:]]))
                for key, (text, speaker) in en.items():
                    if text.strip():
                        yield _row(file, name, key, text, [cn.get(key, ('', ''))[0]], 'dialogue', speaker)
            elif name.lower().startswith('dt_') and name.isascii():
                rows = _multilingual(name, store.read(index))
                for key, cells in rows.items():
                    text = cells.get('en', '')
                    if text.strip():
                        kind = 'dialogue' if name in ('DT_Drama', 'DT_talktosome', 'DT_ChatRoom') else 'ui'
                        yield _row(file, name, key, text, [cells.get(lang) for lang in _CHINESE], kind)
        except _ERRORS as exc:
            failed.append(dict(file=file, asset=name, reason=str(exc)[:160]))


def extract_unreal(root, files, failed, stop_event):
    """Keep successful packages independent. Ignore encrypted indexes and unrelated directories."""
    rows = []
    loose = defaultdict(dict)
    for rel in files:
        if stop_event and stop_event.is_set():
            break
        path = Path(root, rel)
        try:
            if path.suffix.lower() == '.pak':
                tables = {lang: localized_strings(data) for lang, data in packed_locales(path)}
                rows.extend(_locres_rows(rel, tables))
            elif (path.suffix.lower() == '.utoc' and path.name.lower() != 'global.utoc'
                  and path.with_suffix('.ucas').is_file()):
                rows.extend(_assets(Container(path), rel, failed, stop_event))
            elif path.name.lower() == 'game.locres' and path.stat().st_size <= 32 << 20:
                loose[path.parent.parent][path.parent.name.lower()] = localized_strings(path.read_bytes())
        except _ERRORS as exc:
            failed.append(dict(file=rel, reason=str(exc)[:160]))
    for parent, tables in loose.items():
        rows.extend(_locres_rows(parent.relative_to(root).as_posix(), tables))
    return rows
