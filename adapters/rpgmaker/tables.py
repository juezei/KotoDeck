"""Named language tables, locale directories and custom RPG Maker UI records."""
from collections import defaultdict
import re

from adapters.base import is_resource_path
from .events import _meaningful, visible_message
from .localization import CHINESE, ORIGINAL, chinese, clear_chinese

_REFERENCE = re.compile(
    r'\bMessageText\s*\(\s*(?P<table>h_)?languageText\s*\.\s*(?P<key>\w+)\s*\[\s*(?P<index>\d+)\s*\]'
    r'|\bshowMapEventDialogue\s*\(\s*(?P<number>\d+(?:\.\d+)?)\s*\)')
_DIALOGUE = re.compile(r'talk|^member_|prologue|epilogue|anotherEnd|normalEnd|deathScene', re.I)
_MAP_TABLE = re.compile(r'MapEventDialogue(\d+)$', re.I)
_UI_FILES = ('Quests', 'QuestContent', 'Text', 'Dialog', 'TipsText', 'Location', 'GlobalMapInfo',
             'Group', 'Effect', 'CharacterLabel', 'DairyShed', 'PlaceGroup', 'DairyLivestock', 'Calendar', 'Toilet')
_LOCALIZED = ('N_YariMan', 'N_Yarimon_DB', 'N_Localize')
_SKIP = {'id', 'icon', 'image', 'filename', 'file', 'path', 'sound', 'bgm', 'se', 'script', 'condition',
         'switch', 'variable', 'key', 'type', 'note', 'code', 'symbol'}


def _leaves(node, path=()):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _leaves(item, (*path, str(i)))
    elif isinstance(node, dict):
        for key, item in node.items():
            yield from _leaves(item, (*path, key))


def _language(record, languages):
    lookup = {key.lower(): value for key, value in record.items()}
    return next((lookup[tag] for tag in languages if tag in lookup), None)


def _variants(records):
    values = {}
    for item in records:
        if isinstance(item, dict):
            language = item.get('locName', item.get('name'))
            if isinstance(language, str):
                values.setdefault(language, item.get('value', item.get('str')))
    return _language(values, CHINESE)


def _embedded(node, characters, path=(), actor=None):
    """Read only language fields, skipping IDs, scripts and the other locale columns."""
    if isinstance(node, list):
        for i, value in enumerate(node):
            yield from _embedded(value, characters, (*path, str(i)), actor)
    if not isinstance(node, dict):
        return
    actor = node.get('id', node.get('ID', node.get('Id', actor)))
    if isinstance(node.get('trnDatas'), list) and 'jp' in node:
        yield from _paired(node['jp'], _variants(node['trnDatas']), (*path, 'trnDatas'))
        return
    original, target = _language(node, ORIGINAL), _language(node, CHINESE)
    if target is not None or original is not None:
        if path and path[-1].lower() in ('name_locs', 'name') and str(actor).isdigit():
            name = target or original
            if characters is not None and isinstance(name, str):
                characters[int(actor)] = name
        yield from _paired(original, target, path)
        return
    for key, value in node.items():
        if key.endswith('_Locs') and isinstance(value, list):
            source = node.get(key[:-5])
            translated = _variants(value)
            if characters is not None and key == 'name_Locs' and str(actor).isdigit():
                name = translated or source
                if isinstance(name, str) and name.strip():
                    characters[int(actor)] = name
            yield from _paired(source, translated, (*path, key))
            continue
        yield from _embedded(value, characters, (*path, key), key if key.isdecimal() else actor)


def _paired(source, translated, prefix=()):
    original = dict(_leaves(source, prefix))
    target = dict(_leaves(translated, prefix))
    for path in dict.fromkeys((*original, *target)):
        dst = target.get(path, '')
        src = original.get(path, '')
        if not src.strip():
            src = dst
        elif src == dst and not clear_chinese(src):
            # An unchanged Japanese/English string in a Chinese column can be a fallback.
            dst = ''
        if (_meaningful(src) or (dst.strip() and visible_message(src))) and not is_resource_path(src):
            yield path, src, dst


def _localized_files(directories):
    """MapEventDialogueJP001 and MapEventDialogueCN001 share one logical file."""
    groups = defaultdict(dict)
    for tag, directory in directories.items():
        for path in sorted(directory.glob('*.json')):
            stem = re.sub(rf'[_-]?{re.escape(tag)}(?=\d*$)', '', path.stem, flags=re.I)
            if stem == path.stem and stem in _UI_FILES:
                groups[stem][tag] = path
                continue
            if stem == path.stem and not re.search(r'Dialogue|Locale|Text|Description|Achievement', stem, re.I):
                continue
            groups[stem][tag] = path
    return groups


def _row(file, path, src, dst, kind):
    key = '/'.join(path)
    return dict(id=f'{file}:{key}', file=file, table_key=key, type=kind, text=src, dst=dst)


class TextTables:
    def __init__(self, data):
        self.characters = {}
        self.names = {}
        self.terms = {}
        self.menu_ids = set()
        self.ui = []
        self.groups = defaultdict(list)
        self.used = set()
        self.data = data
        for prefix in ('', 'h_'):
            self._language_text(prefix)
        files_by_stem = _localized_files(data.locales)
        for stem, files in files_by_stem.items():
            if stem not in _UI_FILES:
                self._locale(stem, files)
        self._custom_files(files_by_stem)

    def _language_text(self, prefix):
        data = self.data
        files = {p.stem[len(prefix):].lower(): p for p in data.data.glob(prefix + '*.json')}
        original = _language(files, ('english', 'japanese', 'en', 'jp'))
        target = _language(files, CHINESE)
        if not target and not original:
            return
        src, dst = data.read(original), data.read(target)
        file = (original or target).name
        names = self.names
        if isinstance(src, dict) and isinstance(dst, dict):
            for name_path, name, translated in _paired(src.get('characterName'), dst.get('characterName')):
                names[name.strip().lower()] = translated or name
                if name_path and not name_path[0].isdecimal():
                    names[name_path[0].lower()] = translated or name
        for path, text, translation in _paired(src, dst):
            key = path[0]
            if _DIALOGUE.search(key):
                kind = 'dialogue'
            elif re.search(r'select|YesOrNo', key, re.I):
                kind = 'choice'
            else:
                kind = 'ui_language'
            name = re.split(r'normal|drink|select|talk', key.lower(), maxsplit=1)[0]
            row = _row(file, path, text, translation, kind)
            if kind == 'dialogue':
                row['speaker'] = names.get(name)
            self.groups[(prefix, key, *path[1:2])].append(row)

    def _locale(self, stem, files):
        data = self.data
        original, target = _language(files, ORIGINAL), _language(files, CHINESE)
        source, translated = data.read(original), data.read(target)
        file = (original or target).relative_to(data.data).as_posix()
        match = _MAP_TABLE.fullmatch(stem)
        event_table = match or stem.lower() == 'mapcommoneventdialogue'
        if stem.lower().startswith(('systemfeaturetext', 'gametermstext')):
            english = files.get('en') or files.get('english')
            base_terms = data.read(english) if english and english != original else source
            for path, src, dst in _paired(base_terms, translated):
                if not chinese(dst):
                    continue
                self.terms[src] = dst if self.terms.get(src, dst) == dst else None
                if len(path) == 1:
                    self.terms.setdefault(path[0], dst)
                if len(path) >= 2 and path[-2] in ('basic', 'commands', 'params', 'messages'):
                    section = 'msg' if path[-2] == 'messages' else path[-2]
                    self.terms[f'System.json:{section}:{path[-1]}'] = dst
        for path, src, dst in _paired(source, translated):
            if any(k.lower() in _SKIP for k in path) or ('sentouryoku' in path and not _meaningful(src)):
                continue
            if event_table and len(path) >= 2 and re.fullmatch(r'\d+(?:\.\d+)?', path[1]):
                event, number = path[:2]
                name = None
                for table in (translated, source):
                    obj = table.get(event) if isinstance(table, dict) else None
                    if isinstance(obj, dict) and isinstance(obj.get('objectName'), str):
                        name = re.sub(r'\\C\[\d+\]', '', obj['objectName'], flags=re.I).strip()
                        if name:
                            break
                kind = 'choice' if any('choice' in k.lower() for k in path[2:]) else 'dialogue'
                row = _row(file, path, src, dst, kind)
                if kind == 'dialogue':
                    row['speaker'] = name
                map_id = int(match[1]) if match else 'common'
                self.groups[(map_id, event, number)].append(row)
            else:
                self.ui.append(_row(file, path, src, dst, 'ui_locale'))

    def _custom_files(self, files_by_stem):
        data = self.data
        for stem in _LOCALIZED + _UI_FILES:
            file = stem + '.json'
            source = data.data / file
            target = data.parallel / file if data.parallel else None
            if stem in _LOCALIZED:
                # These files contain the same multilingual records in every pack.
                path = target if target and target.is_file() else source
                characters = self.characters if stem == 'N_YariMan' else None
                location = path.relative_to(data.data.parent).as_posix().removeprefix('data/')
                for key, src, dst in _embedded(data.read(path), characters):
                    self.ui.append(_row(location, key, src, dst, 'ui_localized'))
                continue
            files = files_by_stem.get(stem, {})
            source = _language(files, ORIGINAL) or source
            target = _language(files, CHINESE) or target
            original = data.read(source)
            translated = data.read(target)
            if not original and not translated:
                continue
            file = (source if original else target).relative_to(data.data.parent).as_posix().removeprefix('data/')
            for key, src, dst in _paired(original, translated):
                if any(k.lower() in _SKIP for k in key) or re.fullmatch(r'\w+_\w+', src, re.ASCII):
                    continue
                if stem == 'Quests' and not {'name', 'categories', 'desc', 'description', 'steps'}.intersection(
                        k.lower() for k in key):
                    continue
                row = _row(file, key, src, dst, 'ui_quest' if stem.startswith('Quest') else 'ui_custom')
                if not translated and source.parent == data.data:
                    row['_inline'] = True
                self.ui.append(row)

    def resolve(self, script, sid, node, entries, speakers):
        for i, ref in enumerate(_REFERENCE.finditer(script)):
            if ref['number']:
                match = re.match(r'Map(\d+)\.json::ev(\d+)_', sid)
                if not match:
                    continue
                key = (int(match[1]), match[2], ref['number'])
            else:
                key = (ref['table'] or '', ref['key'], ref['index'])
            for line, record in enumerate(self.groups.get(key, [])):
                self.used.add(key)
                row = dict(record, id=f'{sid}:{node}#ref{i}_{line}', node=node, table_file=record['file'])
                row.pop('file')
                if row['type'] != 'choice':
                    row['type'] = 'dialogue'
                    speakers.annotate(row, row.get('speaker'), False)
                entries.append(row)

    def finish(self, scenes, ui_items, speakers):
        """Keep unreferenced and dynamically indexed strings without duplicating resolved calls."""
        ui_items.extend(self.ui)
        remaining = defaultdict(list)
        for key, records in self.groups.items():
            if key in self.used:
                continue
            for row in records:
                if row['type'].startswith('ui_'):
                    ui_items.append(row)
                    continue
                if row['type'] == 'dialogue':
                    speakers.annotate(row, row.get('speaker'), False)
                remaining[row['file'], key[1]].append(row)
        for (file, label), entries in remaining.items():
            scenes.append(dict(scene_id=f'{file}::{label}', file=file, label=label, entries=entries, count=len(entries)))
