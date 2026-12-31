"""Read first-tranche Unity references without KotoDeck extraction code.

read() returns source-position records and the files actually inspected. Missing or
unsupported original inputs raise an explicit exception; only historical-csv reads
archived CSV. Values are literal, including unchanged targets and placeholders.
"""
import csv
import json
from pathlib import Path
import re
import struct
from urllib.parse import quote


_FALLEN_COLUMNS = frozenset({'table', 'id', 'src_en', 'dst_zh'})
_RIA_COLUMNS = frozenset({'file', 'path', 'en', 'zhCN'})
_LOCALES = {'en': 'en', 'zh-hans': 'zh-Hans', 'zh-cn': 'zh-CN', 'zh-tw': 'zh-TW', 'zh-hant': 'zh-Hant'}
_BUNDLE = re.compile(
    r'localization-string-tables-(?:english\(en\)|chinese\(simplified\)\(zh-hans\))'
    r'_assets_all(?:_[0-9a-f]+)?\.bundle', re.IGNORECASE,
)
_RIA_FIELDS = {'ja', 'en', 'ko', 'zhCN', 'zhTW'}
_GENERIC_COLUMNS = {'src', 'dst'}
_JSON_SEGMENT = re.compile(r'([^/\[\]]+)((?:\[\d+\])*)')
_FALLEN_REPLAY_EN = ('Fallen_Data/StreamingAssets/aa/StandaloneWindows64/'
                     'localization-string-tables-english(en)_assets_all.bundle')


def _fallen_position(table, key):
    return f'{quote(table, safe="_")}[{key}]'


def _ria_position(file, path):
    return f'{file}:{path}'


def _record(position, src, dst, *, kind=None, speaker=None, file=None, api_position=None):
    if not isinstance(src, str) or not isinstance(dst, str):
        raise ValueError(f'{position}: source and target must be strings')
    row = dict(position=position, src=src, dst=dst)
    if kind:
        row['kind'] = kind
    if speaker:
        row['speaker'] = speaker
    if file and api_position is not None:
        row.update(file=file, api_position=api_position)
    return row


def _row_text(row, field):
    value = row.get(field)
    return value if isinstance(value, str) and value.strip() else ''


def historical_ria_tokens(path):
    if not path.startswith('/') or path == '/':
        raise ValueError(f'unsupported historical Ria path {path!r}')
    for part in path[1:].split('/'):
        match = _JSON_SEGMENT.fullmatch(part)
        if match is None:
            raise ValueError(f'unsupported historical Ria path {path!r}')
        yield match[1]
        for index in re.findall(r'\[(\d+)\]', match[2]):
            if len(index) > 5:
                raise ValueError(f'out-of-range index in Ria path {path!r}')
            yield int(index)


def _read_csv(case):
    path = Path(case['reference_path'])
    if not path.is_absolute():
        raise ValueError('historical-csv requires an absolute reference_path')
    records = []
    positions = set()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream)
        fields = set(rows.fieldnames or ())
        if not any(required <= fields for required in (_FALLEN_COLUMNS, _RIA_COLUMNS, _GENERIC_COLUMNS)):
            raise NotImplementedError(f'{path}: unsupported historical CSV headers {rows.fieldnames}')
        for row in rows:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'{path}:{rows.line_num}: malformed CSV row')
            address = {}
            if _FALLEN_COLUMNS <= fields:
                table = row['table'].strip()
                if not table:
                    raise ValueError(f'{path}:{rows.line_num}: empty table name')
                entry_id = _entry_id(row['id'])
                position = _fallen_position(table, entry_id)
                src, dst = row['src_en'], row['dst_zh']
                if case['id'] == 'fallen-replay':
                    address = dict(file=_FALLEN_REPLAY_EN, api_position=[table, str(entry_id)])
            elif _RIA_COLUMNS <= fields:
                if not row['file'] or not row['path']:
                    raise ValueError(f'{path}:{rows.line_num}: missing Ria file or JSON path')
                position = _ria_position(row['file'], row['path'])
                src = _row_text(row, 'en') or _row_text(row, 'ja')
                dst = row['zhCN']
                if case['id'] == 'ria-replay':
                    tokens = list(historical_ria_tokens(row['path']))
                    if row.get('id') and isinstance(tokens[-1], int):
                        tokens[-1] = row['id']
                    address = dict(file=f"Ria_Data/StreamingAssets/Content/{row['file']}",
                                   api_position=tokens)
            else:
                position = row.get('position') or f'{path.name}:{rows.line_num}'
                src, dst = row['src'], row['dst']
            if not src.strip():
                continue
            if position in positions:
                raise ValueError(f'{path}:{rows.line_num}: duplicate position {position}')
            positions.add(position)
            records.append(_record(position, src, dst, kind=row.get('kind'), speaker=row.get('speaker'), **address))
    return records, [path]


def _streaming_dirs(root):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    return root, sorted(p for p in root.glob('*_Data/StreamingAssets') if p.is_dir()
                        and p.resolve().is_relative_to(root))


def _json_location(path, depth):
    # Keep the historical slash + [index] convention; escape ambiguous key characters.
    key = str(path).replace('~', '~0').replace('/', '~1').replace('[', '~2').replace(']', '~3')
    return depth + '/' + key


def _walk_ria(node, file, api_file, path='', tokens=(), sender=None, kind=None):
    if isinstance(node, list):
        for index, item in enumerate(node):
            item_id = item.get('id') if isinstance(item, dict) else None
            stable = str(item_id) if isinstance(item_id, (str, int)) and str(item_id).strip() else index
            yield from _walk_ria(item, file, api_file, f'{path}[{index}]', (*tokens, stable), sender, kind)
    elif isinstance(node, dict):
        if isinstance(node.get('sender'), str) and node['sender'].strip():
            sender = node['sender']
        if _RIA_FIELDS <= node.keys() and all(isinstance(node[field], str) for field in _RIA_FIELDS):
            src = _row_text(node, 'en') or _row_text(node, 'ja')
            if src:
                yield _record(_ria_position(file, path or '/'), src, node['zhCN'], file=api_file,
                              api_position=list(tokens), kind=kind or ('dialogue' if sender else None), speaker=sender)
            return
        for key, value in node.items():
            label = {'chat': 'dialogue', 'messages': 'dialogue', 'authoredDialogue': 'dialogue',
                     'ui': 'ui', 'choices': 'choice', 'narration': 'narration'}.get(key, kind)
            yield from _walk_ria(value, file, api_file, _json_location(key, path), (*tokens, key), sender, label)


def _read_ria(root):
    root, folders = _streaming_dirs(root)
    content = [p / 'Content' for p in folders if (p / 'Content').is_dir()]
    if len(content) != 1:
        raise NotImplementedError(f'{root}: Ria requires exactly one *_Data/StreamingAssets/Content tree')
    files = sorted(p for p in content[0].rglob('*.json') if p.is_file() and p.resolve().is_relative_to(root))
    if not files:
        raise NotImplementedError(f'{content[0]}: no original JSON files')
    records = []
    for path in files:
        try:
            with path.open(encoding='utf-8-sig') as stream:
                node = json.load(stream)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f'{path}: invalid Ria JSON: {exc}') from exc
        records.extend(_walk_ria(node, path.relative_to(content[0]).as_posix(), path.relative_to(root).as_posix()))
    if not records:
        raise NotImplementedError(f'{content[0]}: no supported Ria five-locale records')
    return records, files


def _entry_id(value):
    if type(value) is not int and (not isinstance(value, str) or not re.fullmatch(r'-?[0-9]+', value)):
        raise ValueError(f'invalid StringTable ID {value!r}')
    key = int(value)
    if not -(1 << 63) <= key < 1 << 63 or key == 0:
        raise ValueError(f'StringTable ID outside nonzero signed 64-bit range: {key}')
    return key


class _Cursor:
    def __init__(self, data, endian):
        self.data = data
        self.endian = endian
        self.offset = 0

    def take(self, length):
        end = self.offset + length
        if length < 0 or end > len(self.data):
            raise ValueError('truncated StringTable field')
        field = self.data[self.offset:end]
        self.offset = end
        return field

    def number(self, fmt):
        return struct.unpack(self.endian + fmt, self.take(struct.calcsize(fmt)))[0]

    def count(self, limit, item_size):
        size = self.number('i')
        if not 0 <= size <= min(limit, (len(self.data) - self.offset) // item_size):
            raise ValueError('invalid StringTable array count')
        return size

    def string(self, limit=1 << 20):
        data = self.take(self.count(limit, 1))
        if any(self.take(-self.offset % 4)) or b'\0' in data:
            raise ValueError('invalid StringTable string padding or embedded NUL')
        return data.decode('utf-8')

    def pointer(self):
        return self.number('i'), self.number('q')


def _table_identity(name, code, expected):
    if not isinstance(name, str) or not isinstance(code, str) or _LOCALES.get(code.casefold()) != expected:
        raise ValueError(f'StringTable locale {code!r} does not match {expected}')
    suffix = '_' + code
    if not name.casefold().endswith(suffix.casefold()) or len(name) == len(suffix):
        raise ValueError(f'StringTable name {name!r} lacks its locale suffix')
    return name[:-len(suffix)]


def _raw_table(obj, locale):
    header = obj.assets_file.header
    if not 17 <= header.version <= 22 or not 24 <= obj.byte_size <= 16_777_216:
        raise NotImplementedError('unsupported stripped Unity serialized-file version or object size')
    cursor = _Cursor(obj.get_raw_data(), header.endian)
    if cursor.pointer() != (0, 0) or cursor.take(4) not in (bytes(4), b'\1\0\0\0'):
        raise NotImplementedError('expected a stripped StringTable ScriptableObject header')
    if not cursor.pointer()[1]:
        raise ValueError('missing StringTable script pointer')
    name, code = cursor.string(512), cursor.string(64)
    if not name.casefold().endswith('_' + locale.casefold()):
        return None
    table = _table_identity(name, code, locale)
    if not cursor.pointer()[1]:
        raise ValueError('missing SharedTableData pointer')
    cursor.take(8 * cursor.count(1024, 8))  # Table metadata references.
    data = []
    for _ in range(cursor.count(100_000, 16)):
        key = cursor.number('q')
        data.append((key, cursor.string()))
        cursor.take(8 * cursor.count(1024, 8))  # Entry metadata references.
    # Both known registry versions follow the entry array. Metadata does not hold text.
    if cursor.number('i') not in (1, 2):
        raise NotImplementedError('unsupported StringTable metadata registry')
    return table, data


def _bundle_tables(path, locale, results, addresses):
    try:
        import UnityPy
    except ImportError as exc:
        raise NotImplementedError('Fallen original UnityFS reading requires UnityPy') from exc
    try:
        # Bytes avoids lazy handles to the original files and external-file lookups.
        payload = path.read_bytes()
        if not payload.startswith(b'UnityFS\0'):
            raise NotImplementedError('expected a UnityFS bundle')
        objects = UnityPy.load(payload).objects
        tables = 0
        for obj in objects:
            if obj.type.name != 'MonoBehaviour':
                continue
            if getattr(obj.serialized_type, 'node', None) is None:
                table_data = _raw_table(obj, locale)
                if table_data is None:
                    continue
                name, rows = table_data
            else:
                table = obj.read_typetree()
                if 'm_TableData' not in table:
                    continue
                code = table.get('m_LocaleId', {}).get('m_Code')
                name = _table_identity(table.get('m_Name'), code, locale)
                rows = [(entry['m_Id'], entry['m_Localized']) for entry in table['m_TableData']]
            seen = set()
            for raw_key, text in rows:
                key = _entry_id(raw_key)
                if not isinstance(text, str) or key in seen:
                    raise ValueError(f'{name}: invalid or duplicate entry {key}')
                seen.add(key)
                position = (name, key)
                previous = results.get(position, text)
                if previous != text:
                    raise ValueError(f'{name}: conflicting value for entry {key}')
                results[position] = text
                addresses.setdefault(position, path)
            tables += 1
        if not tables:
            raise NotImplementedError('no supported StringTable objects')
    except NotImplementedError as exc:
        raise NotImplementedError(f'{path}: {exc}') from exc
    except (OSError, ValueError, KeyError, TypeError, EOFError, struct.error, RuntimeError, MemoryError) as exc:
        raise ValueError(f'{path}: failed to decode StringTable: {exc}') from exc


def _read_fallen(root):
    root, folders = _streaming_dirs(root)
    files = sorted(p for folder in folders for p in (folder / 'aa').rglob('*.bundle')
                   if _BUNDLE.fullmatch(p.name) and p.is_file() and p.resolve().is_relative_to(root))
    grouped = {lang: [p for p in files if f'({lang.casefold()})' in p.name.casefold()]
               for lang in ('en', 'zh-Hans')}
    if not all(grouped.values()):
        raise NotImplementedError(f'{root}: Fallen requires the English (en) and Simplified Chinese (zh-Hans) Addressables StringTable bundles')
    en, zh, en_addresses = {}, {}, {}
    for lang, target, addresses in [('en', en, en_addresses), ('zh-Hans', zh, {})]:
        for file in grouped[lang]:
            _bundle_tables(file, lang, target, addresses)
    if not any(src.strip() for src in en.values()):
        raise NotImplementedError(f'{root}: no English StringTable source text')
    return [_record(_fallen_position(table, key), src, zh.get((table, key), ''),
                    file=en_addresses[(table, key)].relative_to(root).as_posix(), api_position=[table, str(key)])
            for (table, key), src in sorted(en.items()) if src.strip()], files


def read(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    """Read 'fallen', 'ria', or 'historical-csv' as selected by case['reader']."""
    reader = case.get('reader')
    if reader == 'historical-csv':
        return _read_csv(case)
    if reader == 'fallen':
        return _read_fallen(Path(root))
    if reader == 'ria':
        return _read_ria(Path(root))
    raise NotImplementedError(f'unknown Unity reference reader: {reader!r}')
