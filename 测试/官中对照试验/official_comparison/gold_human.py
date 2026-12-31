"""Read paired Wolf files and localized VX Ace events at their resource addresses."""
import re
import sys

from gold_assets import _pair
from gold_events import _native
from run_comparison import REPO


def _wolf(root):
    tables, files = [], []
    for locale, fallback in [('Japanese', 'cp932'), ('Chinese', 'gb18030')]:
        directory = root / 'Data' / locale
        table = {}
        for path in sorted(directory.rglob('*.txt')):
            files.append(path)
            try:
                text = path.read_text(encoding='utf-8-sig')
            except UnicodeDecodeError:
                text = path.read_text(encoding=fallback)
            key = path.relative_to(directory).as_posix().casefold()
            table[key] = text.strip()
        if not table:
            raise ValueError(f'missing {locale} texts')
        tables.append(table)
    jp, cn = tables
    rows = []
    for key in sorted(jp.keys() | cn.keys()):
        rows.extend(_pair(key, jp.get(key), cn.get(key)))
    return rows, files


def _events(commands, location):
    lines = []
    start = 0
    for index, cmd in enumerate([*commands, None]):
        code = cmd.get('@code') if cmd else None
        params = cmd.get('@parameters') if cmd else []
        if code in (401, 405):
            if not lines:
                start = index
            lines.append(params[0])
            continue
        if lines:
            yield f'{location}/{start}', '\n'.join(s for s in lines if s)
            lines.clear()
        if code == 102:
            for n, value in enumerate(params[0]):
                yield f'{location}/{index}/choice/{n}', value
        elif code in (320, 324, 325):
            yield f'{location}/{index}', params[1]


def _records(name, value):
    if name == 'CommonEvents':
        for i, event in enumerate(value):
            if event:
                yield from _events(event.get('@list'), str(i))
    elif name == 'Troops' or re.fullmatch('Map[0-9]+', name):
        if name != 'Troops':
            yield 'display_name', value.get('@display_name')
        events = enumerate(value) if name == 'Troops' else value.get('@events').items()
        for i, event in events:
            if event:
                for n, page in enumerate(event.get('@pages')):
                    yield from _events(page.get('@list'), f'{i}/{n}')
    elif name in ('Actors', 'Armors', 'Classes', 'Enemies', 'Items', 'Skills', 'States', 'Weapons'):
        for i, obj in enumerate(value):
            if obj:
                for field in ('name', 'nickname', 'description', 'message1', 'message2', 'message3', 'message4'):
                    yield f'{i}/{field}', obj.get('@' + field)
    elif name == 'System':
        yield 'title', value.get('@game_title')
        yield 'currency', value.get('@currency_unit')
        for prefix, obj, names in [('', value, ('elements', 'skill_types', 'weapon_types', 'armor_types')),
                                   ('terms/', value.get('@terms'), ('basic', 'params', 'etypes', 'commands'))]:
            for field in names:
                for i, item in enumerate(obj.get('@' + field) or []):
                    yield f'{prefix}{field}/{i}', item


def read(case, root):
    if case['id'] == 'sister':
        return _wolf(root)
    # Reuse only the low-level archive and Ruby codecs. No adapter extraction or project data.
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from adapters.rpgmaker_rgss.marshal_reader import load_ruby_marshal
    from adapters.rpgmaker_rgss.rgss_archive import read_rgss_data_files
    archive = root / 'Game.rgss3a'
    rows = []
    for name, data in sorted(read_rgss_data_files(str(archive)).items()):
        for pos, text in _records(name.split('.')[0], load_ruby_marshal(data)):
            if isinstance(text, str) and text.strip() and not re.search(r'[縺繧].*[ｦ-ﾟ]', text):
                rows.append(dict(position=f'{name}/{pos}', src=text, dst=_native(text)))
    return rows, [archive]
