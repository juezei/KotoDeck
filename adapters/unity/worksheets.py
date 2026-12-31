"""Read bounded Unity player objects with a known localization layout and a stripped type tree."""
import struct

from .languages import locale, localized_row, split_locale
from .raw_string_table import _MAX_OBJECT, _MAX_STRING, _Reader


def _i2(reader, location):
    reader.take(12)
    terms = []
    for index in range(reader.count(100_000, 16)):
        key = reader.string(4096)
        kind, = reader.read('i')
        cells = [reader.string(_MAX_STRING) for _ in range(reader.count(64, 4))]
        reader.take((reader.count(64, 1) + 3) & ~3)
        if reader.read('i') != (0,):
            raise ValueError('unsupported I2 specialization')
        if kind == 0:  # other term types reference fonts, textures, audio etc.
            terms.append((index, key, cells))
    reader.take(12)
    languages = []
    for _ in range(reader.count(64, 12)):
        display = reader.string(256)
        languages.append(locale(reader.string(64)) or locale(display))
        reader.take(4)
    rows = []
    for index, key, cells in terms:
        if len(cells) > len(languages):
            raise ValueError('I2 term exceeds language count')
        values = {lang: cell for lang, cell in zip(languages, cells) if lang}
        if row := localized_row(values, node=[key, index], **location):
            rows.append(row)
    return rows


def _book(reader, location):
    reader.take(4)
    rows = []
    for sheet in range(reader.count(128, 28)):
        header = []
        for index in range(reader.count(100_000, 16)):
            line, = reader.read('I')
            count = reader.count(256, 4)
            reader.take(4)
            cells = [reader.string(_MAX_STRING) for _ in range(count)]
            reader.take(4)
            if index == 0:
                header = cells
                if 'Command' not in header or 'Japanese' not in header:
                    raise ValueError('unsupported scenario book header')
                continue
            fields = dict(zip(header, cells))
            values = {'ja': fields.get('Japanese'), 'hans': fields.get('ChineseSimplified'),
                      'hant': fields.get('ChineseTraditional')}
            speaker = fields.get('Arg1') if not fields.get('Command') else None
            row = localized_row(values, node=[sheet, line], key='dialogue' if not fields.get('Command') else '',
                                speaker=speaker, **location)
            if row:
                rows.append(row)
        reader.string(4096)
        reader.take(20)
    if reader.remaining:
        raise ValueError('trailing scenario book data')
    return rows


def _scenes(reader):
    # Only these commands display their main string. The other parameters contain asset IDs.
    kinds = {1: 'ui', 2: 'dialogue', 7: 'choice', 16: 'dialogue'}
    entries = []
    for _ in range(reader.count(32, 8)):
        sheet = reader.string(4096)
        for event in range(reader.count(100_000, 8)):
            label = reader.string(4096)
            for index in range(reader.count(200_000, 60)):
                line, code, _ = reader.read('III')
                text = reader.string(_MAX_STRING)
                reader.take(4)
                for _ in range(10):
                    reader.string(_MAX_STRING)
                if code in kinds and text.strip():
                    entries.append(((sheet, event, label, index, line, code), kinds[code], text))
    if reader.remaining:
        raise ValueError('trailing scene commands')
    return entries


def _field(name):
    return b'\x27\x01' + struct.pack('<I', len(name)) + name.encode('utf-16le')


def _value(raw):
    width, count = struct.unpack_from('<BI', raw)
    if width != 1 or count * 2 > min(_MAX_STRING, len(raw) - 5):
        raise ValueError('invalid serialized string')
    return raw[5:5 + count * 2].decode('utf-16le')


def _ui_table(reader, nested):
    if reader.read('I') != (0,):
        raise ValueError('unsupported UI serialization')
    data = reader.take(reader.count(_MAX_OBJECT, 1))
    if not data.startswith(b'\x01\x01\x04\0\0\0l\0i\0s\0t\0') or any(reader.take(reader.remaining)):
        raise ValueError('invalid UI list')
    entries, keys = [], set()
    marker = _field('text' if nested else '$v')
    for record in data.split(_field('$k'))[1:]:
        key = _value(record)
        if key in keys or '\0' in key:
            raise ValueError('duplicate or invalid UI key')
        keys.add(key)
        for index, value in enumerate(record.split(marker)[1:]):
            entries.append(((key, index), 'ui', _value(value)))
    if not entries:
        raise ValueError('empty serialized UI list')
    return entries


def read_worksheet(obj, rel, resource, tables):
    if not 32 <= obj.byte_size <= _MAX_OBJECT or obj.assets_file.header.endian != '<':
        return False
    name = obj.peek_name() or ''
    base, lang = split_locale(resource)
    named = base in ('scenarios/scenetexts', 'datas/textlist', 'datas/uitext/list')
    if not named and name != 'I2Languages' and not name.lower().endswith('.book'):
        return False
    reader = _Reader(obj.get_raw_data(), '<')
    if reader.read('iq') != (0, 0) or reader.read('I')[0] not in (0, 1):
        return False
    if not reader.read('iq')[1] or reader.string(512) != name:
        return False
    location = dict(file=rel, asset=name)
    if name == 'I2Languages':
        tables.rows.extend(_i2(reader, location))
    elif name.lower().endswith('.book'):
        tables.rows.extend(_book(reader, location))
    else:
        if base == 'scenarios/scenetexts':
            entries = _scenes(reader)
        else:
            entries = _ui_table(reader, base == 'datas/textlist')
        for key, kind, value in entries:
            tables.store((rel, base), lang or 'original', key, value, dict(location, key=kind, node=key))
    return True
