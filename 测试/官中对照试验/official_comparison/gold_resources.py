"""Local Unity resources with language-specific formats outside StringTable."""
import csv
import io
import re
import struct

from gold_assets import _pair
from gold_unity import _Cursor


def _objects(path):
    import UnityPy
    return UnityPy.load(path.read_bytes()).objects


def _named(path, files):
    manager = path.with_name('globalgamemanagers')
    files.append(manager)
    index, = [obj.read() for obj in _objects(manager) if obj.type.name == 'ResourceManager']
    named = {o.path_id: o for o in _objects(path) if o.type.name in ('TextAsset', 'MonoBehaviour')}
    return {name: named[p.path_id] for name, p in index.m_Container if p.path_id in named}


def _hypno(resources):
    for table in ('lines', 'story', 'ui'):
        name = f'lang/zh-hans/{table}'
        source = resources[name].read().m_Script
        reader = csv.DictReader(io.StringIO(source))
        for row in reader:
            yield from _pair(f'{name}:{reader.line_num}', row['原文'], row['訳'])


def _lifeguard(resources):
    tables = []
    for locale in ('ja', 'zh-cn'):
        table = {}
        prefix = f'naninovel/localization/{locale}/text/'
        for path, obj in resources.items():
            if not path.startswith(prefix):
                continue
            name = path[len(prefix):]
            text = obj.read().m_Script
            if name.startswith('scripts/'):
                parts = re.split(r'(?m)^# ([^\r\n]+)\r?$', text)
                pairs = zip(parts[1::2], parts[2::2])
            else:
                pairs = (line.split(': ', 1) for line in text.splitlines() if ': ' in line)
            for key, value in pairs:
                address = f'{name}#{key.strip()}'
                if address in table:
                    raise ValueError(f'duplicate localization key {address}')
                table[address] = value.strip()
        tables.append(table)
    ja, zh = tables
    for name in sorted(ja.keys() | zh.keys()):
        yield from _pair(name, ja.get(name), zh.get(name))


def i2_terms(raw):
    cursor = _Cursor(raw, '<')
    cursor.offset = 56
    terms = []
    for i in range(cursor.count(100_000, 16)):
        name = cursor.string()
        kind = cursor.number('I')
        cells = [cursor.string() for _ in range(cursor.count(64, 4))]
        cursor.take((cursor.count(64, 1) + 3) & ~3)
        if cursor.number('I'):
            raise ValueError('unexpected specialized I2 translations')
        if kind == 0:
            terms.append((f'{name}#{i}', cells))
    cursor.take(12)
    languages = []
    for _ in range(cursor.count(64, 8)):
        cursor.string()
        languages.append(cursor.string())
        cursor.take(4)
    for name, cells in terms:
        yield from _pair('I2/' + name, cells[languages.index('en')], cells[languages.index('zh-CN')])


def _utage(raw):
    cursor = _Cursor(raw, '<')
    cursor.offset = 48
    for sheet in range(cursor.count(128, 16)):
        for j in range(cursor.count(100_000, 12)):
            line = cursor.number('I')
            count = cursor.count(256, 4)
            cursor.take(4)
            cells = [cursor.string() for _ in range(count)]
            cursor.take(4)
            if j == 0:
                jp, cn = cells.index('Japanese'), cells.index('ChineseSimplified')
            elif count > jp:
                yield from _pair(f'Sample.book/{sheet}/{line}', cells[jp], cells[cn] if count > cn else '')
        cursor.string()
        cursor.take(20)
    if cursor.offset != len(raw):
        raise ValueError('unparsed Utage worksheets')


def _scenes(raw):
    cursor = _Cursor(raw, '<')
    cursor.offset = 28
    cursor.string()
    for _ in range(cursor.count(16, 8)):
        sheet = cursor.string()
        for event in range(cursor.count(100_000, 8)):
            name = cursor.string()
            for index in range(cursor.count(200_000, 60)):
                line, code, _ = struct.unpack('<3I', cursor.take(12))
                text = cursor.string()
                cursor.take(4)
                params = [cursor.string() for _ in range(10)]
                yield (sheet, event, name, index, line, code), [text, *params]
    if len(raw) != cursor.offset:
        raise ValueError('unparsed scene data')


def _dice_table(raw, nested):
    def field(name):
        return b'\x27\x01' + struct.pack('<I', len(name)) + name.encode('utf-16le')

    def value(data):
        width, length = struct.unpack_from('<BI', data)
        if width != 1 or length * 2 > len(data) - 5:
            raise ValueError('invalid UTF-16 string')
        return data[5:5+2*length].decode('utf-16le')

    table = {}
    for item in raw.split(field('$k'))[1:]:
        key = value(item)
        values = item.split(field('text' if nested else '$v'))[1:]
        for i, data in enumerate(values):
            table[f'{key}/{i}'] = value(data)
    if not table:
        raise ValueError('empty Dice UI table')
    return table


def _dice(resources):
    def raw(key):
        return resources[key].get_raw_data()
    jp = _scenes(raw('scenarios/scenetexts'))
    cn = _scenes(raw('scenarios/scenetexts_sc'))
    for (addr, left), (other, right) in zip(jp, cn, strict=True):
        if addr != other:
            raise ValueError(f'scene addresses differ {addr} / {other}')
        for i, (src, dst) in enumerate(zip(left, right)):
            if src != dst or (i == 0 and addr[-1] in (2, 16)):
                yield from _pair(f'SceneTexts/{addr}/{i}', src, dst)
    for name, suffix in [('datas/textlist', ''), ('datas/uitext/list', '_jp')]:
        left = _dice_table(raw(name + suffix), not suffix)
        right = _dice_table(raw(name + '_sc'), not suffix)
        for key in sorted(left.keys() | right.keys()):
            yield from _pair(f'{name}/{key}', left.get(key), right.get(key))


def _graphs(folder, files):
    for path in sorted(folder.rglob('*graph.asset.bundle')):
        files.append(path)
        for obj in _objects(path):
            if obj.type.name != 'MonoBehaviour':
                continue
            tree = obj.read_typetree()
            for i, node in enumerate(tree.get('Nodes', [])):
                for j, element in enumerate([node, *node.get('Choices', [])]):
                    name = f'{path.name}/{obj.path_id}/{i}/{j}'
                    yield from _pair(name, element['TextEng'], element['TextChina'])


def _soccer(path):
    for obj in _objects(path):
        if obj.type.name != 'MonoBehaviour' or 'Localization' not in (obj.peek_name() or ''):
            continue
        tree = obj.read_typetree()
        if 'm_languageKeys' not in tree:
            continue
        languages = dict(zip(tree['m_languageKeys'], tree['m_languageValues'], strict=True))
        for key, record in zip(tree['m_fieldKeys'], tree['m_fieldValues'], strict=True):
            table = dict(zip(record['m_keys'], record['m_values'], strict=True))
            yield from _pair(f'{obj.path_id}/{key}', table.get(languages['ja']), table.get(languages['zh']))


def read(case, root):
    key = case['id']
    data, = root.glob('*_Data')
    files = []
    if key == 'love-life':
        rows = list(_graphs(data, files))
    elif key == 'soccer':
        path, = data.rglob('s.event*.bundle')
        files.append(path)
        rows = list(_soccer(path))
    else:
        path = data / ('sharedassets0.assets' if key == 'onsen' else 'resources.assets')
        files.append(path)
        if key in ('censor', 'onsen'):
            name, read_table = ('I2Languages', i2_terms) if key == 'censor' else ('Sample.book', _utage)
            obj, = [o for o in _objects(path) if o.type.name == 'MonoBehaviour' and o.peek_name() == name]
            rows = list(read_table(obj.get_raw_data()))
        else:
            reader = {'hypno': _hypno, 'lifeguard': _lifeguard, 'dice': _dice}[key]
            rows = list(reader(_named(path, files)))
    if not any(r['dst'] for r in rows):
        raise ValueError('missing language pair')
    return rows, files
