"""Positional 05-list reference for the Chinese-native rpgmv-3dcube sample."""

import json
from pathlib import Path

_SYSTEM_FIELDS = ('gameTitle', 'currencyUnit', 'elements', 'armorTypes', 'weaponTypes',
                  'skillTypes', 'equipTypes', 'terms')
_DATABASE_TABLES = ('Actors', 'Classes', 'Skills', 'Items', 'Weapons', 'Armors', 'Enemies', 'States')
_DATABASE_FIELDS = ('name', 'description', 'message1', 'message2', 'message3', 'message4', 'nickname', 'profile')


def _visible(value, position):
    if isinstance(value, str) and value.strip():
        yield {'position': position, 'src': value, 'dst': value, 'kind': 'ui'}
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _visible(item, f'{position}/{index}')
    elif isinstance(value, dict):
        for key, item in value.items():
            key = key.replace('~', '~0').replace('/', '~1')
            yield from _visible(item, f'{position}/{key}')


def read(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    """Read original MV database fields. Positions use root-relative paths and JSON Pointers."""
    data = root / 'www' / 'data'
    consumed = []

    def load(name):
        path = data / (name + '.json')
        document = json.loads(path.read_text(encoding='utf-8-sig'))
        consumed.append(path)
        return document, path.relative_to(root).as_posix()

    system, system_path = load('System')
    if system['locale'].replace('-', '_').casefold() != 'zh_cn':
        raise ValueError('expected the zh_CN original rpgmv-3dcube data')
    rows = []
    for field in _SYSTEM_FIELDS:
        for row in _visible(system[field], f'{system_path}#/{field}'):
            path = row['position'].split('#/', 1)[1].split('/')
            if path[0] == 'terms':
                path = path[1:]
                if path[0] == 'messages':
                    path[0] = 'msg'
            row.update(file='System.json', api_position=':'.join(('System.json', *path)))
            rows.append(row)
    for table in _DATABASE_TABLES:
        items, path = load(table)
        for index, item in enumerate(items):
            if item is not None:
                for field in _DATABASE_FIELDS:
                    for row in _visible(item.get(field), f'{path}#/{index}/{field}'):
                        file = f'{table}.json'
                        row.update(file=file, api_position=f'{file}:{item["id"]}:{field}')
                        rows.append(row)
    return rows, consumed
