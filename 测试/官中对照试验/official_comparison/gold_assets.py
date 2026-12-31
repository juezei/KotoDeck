"""Independent reads of CSV, JSON and localized Unity TextAssets."""
from collections import defaultdict
import csv
import json
import re

from gold_events import leaves


def _texts(path):
    import UnityPy
    for obj in UnityPy.load(path.read_bytes()).objects:
        if obj.type.name == 'TextAsset':
            asset = obj.read()
            yield asset.m_Name, asset.m_Script.lstrip('\ufeff')


def _pair(identifier, src, dst, **fields):
    if isinstance(src, str) and src.strip():
        yield dict(position=identifier, src=src, dst=dst or '', **fields)
    elif isinstance(dst, str) and dst.strip():
        yield dict(position=identifier, src=dst, dst=dst, reference_group='target_only')


def _fox(root, files):
    for path in sorted(root.glob('*_Data/StreamingAssets/Loc/*.csv')):
        files.append(path)
        name = path.relative_to(root).as_posix()
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream)
            for record in reader:
                yield from _pair(f'{name}:{reader.line_num}', record['English'], record['Chinese (Simplified)'],
                                 file=name, api_position=reader.line_num)


def _rebirth(root, files):
    directory = root / 'LocalizeData'
    paths = {p.relative_to(folder) for folder in (directory / 'cn', directory / 'en') for p in folder.rglob('*.json')}
    for name in sorted(paths):
        tables = []
        for language in ('en', 'cn'):
            path = directory / language / name
            if path.exists():
                files.append(path)
                tables.append(json.loads(path.read_text(encoding='utf-8-sig'), strict=False))
            else:
                tables.append({})
        en, cn = tables
        for key in sorted(en.keys() | cn.keys()):
            yield from _pair(f'{name}#{key}', en.get(key, {}).get('text'), cn.get(key, {}).get('text'),
                             file=f'LocalizeData/en/{name.as_posix()}', api_position=[key, 'text'])


def _nani(root, files):
    from gold_resources import _named, i2_terms
    tables = defaultdict(dict)
    path, = root.glob('*_Data/resources.assets')
    objects = _named(path, files)
    for obj in objects.values():
        if obj.type.name == 'MonoBehaviour' and obj.peek_name() == 'I2Languages':
            yield from i2_terms(obj.get_raw_data())
            break
    for lang in ('en', 'zh-CN'):
        item = objects.get(f'naninovel/localization/{lang.lower()}/text/game')
        if item:
            for line in item.read().m_Script.splitlines():
                label, sep, value = line.partition(': ')
                if sep and not label.startswith(';'):
                    tables[lang]['game/' + label] = value.strip()
    for path in sorted(root.rglob('*')):
        if not (path.name == 'resources.assets' or path.name.startswith(('nani-en_', 'nani-zh-cn_'))):
            continue
        files.append(path)
        for name, text in _texts(path):
            header, _, body = text.partition('\n')
            match = re.search(r"<(en|zh-CN)> localization document for '(.*)'", header)
            if not match:
                if path.name.startswith('nani-') and name == 'CharacterNames':
                    locale = 'en' if path.name.startswith('nani-en_') else 'zh-CN'
                    for line in text.splitlines():
                        label, sep, value = line.partition(': ')
                        if sep and not label.startswith(';'):
                            tables[locale]['managed/CharacterNames/' + label] = value.strip()
                continue
            lang, title = match.groups()
            if 'managed text' in header:
                for line in body.splitlines():
                    label, sep, value = line.partition(': ')
                    if sep and not label.startswith(';'):
                        tables[lang][f'managed/{title}/{label}'] = value.strip()
                continue
            parts = re.split(r'(?m)^# ([^\r\n]+)\r?$', body)
            for label, block in zip(parts[1::2], parts[2::2]):
                lines = [s for s in block.splitlines() if s.strip() and not s.startswith(';')]
                value = '\n'.join(lines).strip()
                if not value:
                    continue
                position = f'{title}#{label.strip()}'
                if position in tables[lang] and tables[lang][position] != value:
                    raise ValueError(f'{name} conflicting localization key {position}')
                tables[lang][position] = value
    en, cn = tables['en'], tables['zh-CN']
    if not en or not cn:
        raise ValueError('missing Naninovel locale')
    for key in sorted(en.keys() | cn.keys()):
        yield from _pair(key, en.get(key), cn.get(key))


def selected_bundles(root, glob, files):
    catalog, = root.glob('*_Data/StreamingAssets/aa/catalog.json')
    files.append(catalog)
    active = catalog.read_text(encoding='utf-8-sig')
    for path in sorted(root.rglob(glob)):
        if path.name in active:
            files.append(path)
            yield path


def _happy(root, files):
    for path in selected_bundles(root, 'json_assets_all*.bundle', files):
        for name, text in _texts(path):
            if 'chinese_text' in text:
                for i, record in enumerate(json.loads(text, strict=False)):
                    yield from _pair(f'{name}/{i}/{record.get("id", "")}', record.get('english_text'),
                                     record.get('chinese_text'))


def _cp069(root, files):
    for path in selected_bundles(root, 'game-json_assets_*.bundle', files):
        for name, text in _texts(path):
            if name not in ('GameTextTable', 'ScenarioTable'):
                continue
            for key, value in json.loads(text, strict=False).items():
                cells = [value] if name == 'GameTextTable' else [event['_text'] for event in value]
                for index, translations in enumerate(cells):
                    if translations:
                        yield from _pair(f'{name}/{key}/{index}', translations[2], translations[1])


def dusk_rows(root, files):
    texts = defaultdict(dict)
    for path in selected_bundles(root, 'localization-assets-*.bundle', files):
        for name, text in _texts(path):
            label, _, language = name.rpartition('_')
            if language not in ('CN', 'EN'):
                continue
            for key, value in leaves(json.loads(text, strict=False)):
                if '/texts/' in key and key.endswith('/text'):
                    texts[language][f'{label}#{key}'] = value
    en, cn = texts['EN'], texts['CN']
    if not cn or not en:
        raise ValueError('missing Dusk City dialogue assets')
    for key in sorted(en.keys() | cn.keys()):
        yield from _pair(key, en.get(key), cn.get(key))


def read(case, root):
    files = []
    readers = {'fox': _fox, 'rebirth': _rebirth, 'happy': _happy, 'cp069': _cp069,
               'taxi': _nani, 'used-tech': _nani, 'bathhouse': _nani}
    rows = list(readers[case['id']](root, files))
    if not any(r['dst'] for r in rows):
        raise ValueError('no Chinese reference text')
    return rows, files
