"""Independent MV/MZ database, event command and localized plugin table references."""
import json
import re

from gold_rpgmaker import _DATABASE_FIELDS, _DATABASE_TABLES, _SYSTEM_FIELDS


CUSTOM = {'Text', 'QuestContent', 'Dialog', 'Effect', 'TipsText', 'Location', 'GlobalMapInfo',
          'CharacterLabel', 'DairyLivestock', 'Calendar', 'Group', 'PlaceGroup', 'DairyShed', 'Toilet', 'Quests'}


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def leaves(value, prefix=''):
    if isinstance(value, str):
        if value.strip():
            yield prefix, value
    elif isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for key, item in items:
            token = str(key).replace('~', '~0').replace('/', '~1')
            yield from leaves(item, f'{prefix}/{token}')


def _commands(commands, prefix):
    for index, command in enumerate(commands):
        code = command['code']
        params = command['parameters']
        address = f'{prefix}/{index}'
        if code in (101, 105):
            lines = []
            for j in range(index + 1, len(commands)):
                if commands[j]['code'] != code + 300:
                    break
                lines.append(commands[j]['parameters'][0])
            speaker = params[4] if code == 101 and len(params) >= 5 else None
            block = '\n'.join(lines)
            if block.strip():
                yield address, block, 'dialogue' if speaker else None, speaker
        elif code == 102:
            for n, choice in enumerate(params[0]):
                if choice.strip():
                    yield f'{address}/choice/{n}', choice, 'choice', None
        elif code in (108, 408):
            for n, message in enumerate(re.findall(r'<ActiveMessage:\s*(.*?)>', params[0], re.I)):
                yield f'{address}/bubble/{n}', message, None, None
        elif code in (320, 324, 325) and params[1].strip():
            yield address, params[1], 'ui', None


def _fields(name, document):
    if name == 'System':
        for field in _SYSTEM_FIELDS:
            for pointer, text in leaves(document.get(field), field):
                yield pointer, text, 'ui', None
    elif name in _DATABASE_TABLES:
        for index, item in enumerate(document):
            if not item:
                continue
            for field in _DATABASE_FIELDS:
                text = item.get(field)
                if isinstance(text, str) and text.strip():
                    yield f'{index}/{field}', text, 'ui', None
            if name == 'Items':
                for seq, text in enumerate(re.findall(r'<(?:SG説明|br):([^>]+)>', item.get('note', ''), re.S)):
                    yield f'{index}/note/{seq}', text, 'ui', None
    elif name == 'CommonEvents':
        for index, event in enumerate(document):
            if event:
                yield from _commands(event['list'], str(index))
    elif name == 'Troops' or re.fullmatch('Map[0-9]+', name):
        groups = document
        if name != 'Troops':
            if document.get('displayName', '').strip():
                yield 'displayName', document['displayName'], 'ui', None
            groups = document['events']
        for index, event in enumerate(groups):
            if event:
                for page, group in enumerate(event['pages']):
                    yield from _commands(group['list'], f'{index}/{page}')
    elif name in CUSTOM:
        for pointer, text in leaves(document):
            parts = pointer.split('/')
            if parts[-1] in ('name', 'text', 'desc', 'value', 'title', 'description', 'yes', 'no') or (
                    name == 'Quests' and ('steps' in parts or parts[1] == '0')):
                yield pointer, text, 'ui', None


def _native(text):
    if re.search('[ぁ-ゖァ-ヺА-Яа-я가-힣]', text):
        return ''
    return text if re.search('[一-龥]', text) else ''


def _standard(data, parallel):
    for path in sorted(data.glob('*.json')):
        if path.stem not in {*_DATABASE_TABLES, 'System', 'CommonEvents', 'Troops', *CUSTOM} and not re.fullmatch(
                'Map[0-9]+', path.stem):
            continue
        translated = {}
        if parallel and (parallel / path.name).exists():
            translated = {k: value for k, value, *_ in _fields(path.stem, load(parallel / path.name))}
        for pointer, src, kind, speaker in _fields(path.stem, load(path)):
            dst = translated.pop(pointer, '') if parallel else _native(src)
            if src.strip():
                yield dict(position=f'{path.name}#/{pointer}', file=path.name, src=src, dst=dst,
                           kind=kind, speaker=speaker, reference_group='events' if kind != 'ui' else 'database')
        for pointer, dst in translated.items():
            if dst.strip():
                yield dict(position=f'data_cn/{path.name}#/{pointer}', src=dst, dst=dst, reference_group='target_only')


def pair_tables(source, chinese, name):
    left, right = dict(leaves(source)), dict(leaves(chinese))
    for pointer in sorted(left.keys() | right.keys()):
        dst = right.get(pointer, '')
        yield dict(position=f'{name}#{pointer}', file=name, src=left.get(pointer, dst), dst=dst,
                   reference_group='table' if pointer in left else 'target_only')


def _yari(obj, path):
    if isinstance(obj, list):
        for index, child in enumerate(obj):
            yield from _yari(child, f'{path}/{index}')
    if not isinstance(obj, dict):
        return
    for field, child in obj.items():
        location = f'{path}/{field}'
        if isinstance(child, list) and (field.endswith('_Locs') or field == 'trnDatas'):
            source = obj.get('jp' if field == 'trnDatas' else field[:-5], '')
            localized = {x.get('locName', x.get('name')): x.get('value', x.get('str')) for x in child if x}
            yield from pair_tables(source, localized.get('cn'), location)
        else:
            yield from _yari(child, location)


def read(case, root):
    data = next(folder for folder in (root / 'data', root / 'www/data', root / 'resources/app/src/data')
                if (folder / 'System.json').is_file())
    key = case['id']
    parallel = data.parent / 'data_cn' if key == 'yari' else None
    if parallel and not (parallel / 'System.json').is_file():
        raise ValueError('缺少 data_cn')
    rows = list(_standard(data, parallel))
    files = list(data.glob('*.json'))
    if key == 'shimmering':
        for prefix in ('', 'h_'):
            source = data / (prefix + 'english.json')
            chinese = data / (prefix + 'chineseS.json')
            rows.extend(pair_tables(load(source), load(chinese), source.name))
    if key == 'presence':
        chinese = {p.name.replace('CN', '$'): p for p in (data / 'CN').glob('*.json')}
        original = {p.name.replace('JP', '$'): p for p in (data / 'JP').glob('*.json')}
        if not chinese or not original:
            raise ValueError('缺少 CN 或 JP 语言目录')
        files.extend([*chinese.values(), *original.values()])
        for name in sorted(chinese.keys() | original.keys()):
            left = load(original[name]) if name in original else None
            right = load(chinese[name]) if name in chinese else None
            rows.extend(pair_tables(left, right, 'JP/' + name.replace('$', 'JP')))
    if parallel:
        files.extend(parallel.glob('*.json'))
        for name in ('N_YariMan.json', 'N_Yarimon_DB.json', 'N_Localize.json'):
            rows.extend(_yari(load(parallel / name), name))
    if not any(row['dst'] for row in rows):
        raise ValueError('没有中文参考记录')
    return rows, files
