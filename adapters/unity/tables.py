"""Read localized CSV, JSON and Unity type trees without flattening language columns."""
import csv
import io
import json
import re
from pathlib import PurePosixPath

from .languages import CHINESE, SOURCES, SURROGATE, bundle_locale, locale, localized_row, split_locale, valid_text
from .structured import component_rows, indexed_rows, naninovel


_METADATA = {'id', 'key', 'code', 'guid', 'path', 'file', 'filename', 'speaker', 'sender', 'defaultlocale',
             'locale', 'language', 'font', 'image', 'audio', 'voice', 'icon', 'delay', 'type', 'version'}


def _identity(obj):
    for field in ('id', 'ID', 'Id', 'key', 'Key', 'm_Id'):
        value = obj.get(field)
        if isinstance(value, (str, int)) and valid_text(str(value)):
            return str(value)
    return None


def _columns(obj):
    if 'english_text' in obj and 'chinese_text' in obj:
        return {'en': obj['english_text'], 'hans': obj['chinese_text'], 'hant': obj.get('cn_text')}
    fields = {}
    for key, value in obj.items():
        lang = locale(key)
        if lang and (value is None or isinstance(value, str)):
            fields[lang] = value
    if fields.keys() & set(CHINESE) and not fields.keys() & set(SOURCES):
        for key in ('text', 'Text', 'line', 'value'):
            if valid_text(obj.get(key)):
                fields['original'] = obj[key]
                break
    return fields


def _kind(path, speaker):
    for key in reversed(path):
        if isinstance(key, str):
            key = key.casefold()
            if key in ('dialogue', 'dialog', 'speech', 'narration', 'choice', 'choices', 'ui', 'button', 'system'):
                return key
            if key in ('chat', 'messages'):
                return 'dialogue'
    return 'text' if speaker else ''


def _csv_rows(text, lang, group, location, tables):
    first = text.partition('\n')[0]
    separator = max((',', '\t', ';'), key=first.count)
    if separator not in first:
        return None
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=separator)
    header = next(reader, [])
    columns = {locale(key): i for i, key in enumerate(header) if locale(key)}
    if '原文' in header and '訳' in header and lang in CHINESE:
        columns[lang] = header.index('訳')
    if columns.keys() & set(CHINESE) and not columns.keys() & set(SOURCES):
        for i, key in enumerate(header):
            if key.casefold() in ('text', 'line', 'value'):
                columns['original'] = i
                break
    if not columns:
        if not lang:
            return None
        keys = [key.strip().casefold() for key in header]
        id_index = next((i for i, key in enumerate(keys) if key in ('id', 'key')), None)
        text_index = next((i for i, key in enumerate(keys) if key in ('text', 'value', 'line', 'translation')), None)
        if id_index is None or text_index is None:
            return None
        for cells in reader:
            if len(cells) <= max(id_index, text_index) or not valid_text(cells[id_index]):
                continue
            tables.store(group, lang, cells[id_index], cells[text_index], dict(location, line=reader.line_num))
        return []
    if set(columns) == {'original'}:
        return None
    speaker = next((i for i, field in enumerate(header) if field.lower() in ('speaker', 'sender')), None)
    rows = []
    for cells in reader:
        values = {lang: cells[i] if i < len(cells) else '' for lang, i in columns.items()}
        name = cells[speaker] if speaker is not None and speaker < len(cells) else None
        row = localized_row(values, line=reader.line_num, key='text' if name else '', speaker=name)
        if row:
            rows.append(row)
    return rows


def _file_locale(rel, name):
    path = PurePosixPath(rel)
    base, lang = split_locale(name)
    if locale(name):
        base, lang = '', locale(name)
    parts = list(path.parent.parts)
    for i, part in enumerate(parts):
        if hint := locale(part):
            parts[i] = '{}'
            lang = lang or hint
    # Bundles may carry localized TextAssets with identical names in different files.
    if path.suffix.lower() in ('.bundle', '.ab', '.unity3d', '.assets'):
        container, hint = bundle_locale(path.stem)
        lang = lang or hint
        parts.append(container if hint else path.name)
    return (*parts, base, path.suffix), lang


class Tables:
    def __init__(self):
        self.tables = {}
        self.rows = []

    def store(self, group, lang, index, text, location):
        table = self.tables.setdefault(group, {})
        entries = table.setdefault(lang, {})
        if index not in entries or not valid_text(entries[index][0]):
            entries[index] = (text, location)

    def finish(self):
        for table in self.tables.values():
            # Iterate the source table, never use a Chinese-only ID to fill a different row.
            source = next((lang for lang in (*SOURCES, *CHINESE) if table.get(lang)), None)
            if not source:
                continue
            for index, (_, location) in table[source].items():
                values = {lang: entries[index][0] for lang, entries in table.items() if index in entries}
                if row := localized_row(values, **location):
                    row['localization_id'] = str(index)
                    self.rows.append(row)
        return self.rows

    def string_table(self, tree, rel):
        data = tree.get('m_TableData')
        if not isinstance(data, list):
            return False
        name = tree.get('m_Name', '')
        if not valid_text(name):
            return False
        collection, suffix = split_locale(name)
        tag = tree.get('m_LocaleId') or tree.get('m_LocaleIdentifier')
        code = tag.get('m_Code') if isinstance(tag, dict) else tag
        path = PurePosixPath(rel)
        lang = locale(code) or suffix or bundle_locale(path.stem)[1] or locale(path.parent.name)
        if not lang:
            return False
        parent = path.parent.parent if locale(path.parent.name) else path.parent
        group = ('StringTable', parent, collection)
        for value in data:
            if not isinstance(value, dict) or 'm_Localized' not in value:
                continue
            index = _identity(value)
            if index is not None:
                location = dict(file=rel, asset=collection, node=[collection, index])
                self.store(group, lang, index, value['m_Localized'], location)
        return True

    def _walk(self, obj, location, group, lang=None, path=(), speaker=None):
        if isinstance(obj, dict):
            speaker = obj.get('speaker') or obj.get('sender') or speaker
            values = _columns(obj)
            # Pixel Crushers serializes dialogue as a list of title/value fields.
            fields = obj.get('fields')
            if isinstance(fields, list):
                labels = {item['title']: item.get('value') for item in fields
                          if isinstance(item, dict) and valid_text(item.get('title'))}
                values.update(_columns(labels))
                if 'Dialogue Text' in labels:
                    values.setdefault('original', labels['Dialogue Text'])
            if len(values) >= 2 or set(values).intersection(CHINESE) or (
                values and values.keys() != {'original'} and location['file'].lower().endswith('.json')
            ):
                row = localized_row(values, node=path, key=_kind(path, speaker), speaker=speaker, **location)
                if row:
                    self.rows.append(row)
                lang = None  # Locale fields already consumed, including an optional text column.
            for key, value in obj.items():
                if not isinstance(key, str) or SURROGATE.search(key) or key.lower() in _METADATA:
                    continue
                if isinstance(value, (list, dict)) and (hint := locale(key)):
                    self._walk(value, location, group, hint, path, speaker)
                elif key.lower() != 'fields' and not locale(key) and (lang or isinstance(value, (list, dict))):
                    self._walk(value, location, group, lang, (*path, key), speaker)
        elif isinstance(obj, list):
            for i, child in enumerate(obj):
                index = _identity(child) if isinstance(child, dict) else None
                self._walk(child, location, group, lang, (*path, index if index is not None else i), speaker)
        elif lang and valid_text(obj):
            self.store(group, lang, path, obj, dict(location, node=path, key=_kind(path, speaker), speaker=speaker))

    def mono(self, tree, rel):
        if not isinstance(tree, dict) or self.string_table(tree, rel):
            return
        name = tree.get('m_Name')
        name = name if valid_text(name) else 'MonoBehaviour'
        rows = component_rows(tree, rel, name)
        if rows is not None:
            self.rows.extend(rows)
            return
        if 'm_Identifier' in tree and 'm_LocaleName' in tree:
            return
        group, lang = _file_locale(rel, name)
        # Only use explicit language fields or named lists, never generic component metadata.
        if lang or name.casefold() in ('scenetexts', 'textlist', 'list'):
            lang = lang or 'original'
            tree = {k: v for k, v in tree.items() if not k.startswith('m_')}
        self._walk(tree, dict(file=rel, asset=name), group, lang)

    def document(self, text, rel, name, *, embedded=False, resource=''):
        """Return False only for unstructured TextAssets handled by the legacy reader."""
        text = text.lstrip('\ufeff')
        location = dict(file=rel, asset=name)
        group, lang = _file_locale(rel, name)
        if embedded and naninovel(text, location, resource, lang, self):
            return True
        if resource.startswith('lang/') and '原文' in text.partition('\n')[0]:
            lang = locale(resource.split('/')[1])
            if lang not in CHINESE:
                return True
        if text.lstrip().startswith(('{', '[')):
            try:
                obj = json.loads(text, strict=not embedded)
            except json.JSONDecodeError:
                if embedded:
                    return False  # e.g. [speaker]「line」
                raise
            indexed = indexed_rows(obj, name, location)
            if indexed is not None:
                self.rows.extend(indexed)
                return True
            before = len(self.rows)
            size = len(self.tables)
            if name.casefold() in ('scenetexts', 'textlist', 'list'):
                lang = lang or 'original'
            self._walk(obj, location, group, lang)
            return bool(lang or len(self.rows) > before or len(self.tables) > size)
        rows = _csv_rows(text, lang, group, location, self)
        if rows is not None:
            self.rows.extend(dict(location, **row) for row in rows)
            return True
        if lang or (embedded and name.casefold() in ('scenetexts', 'textlist', 'list')):
            if embedded and name.casefold().startswith('letter_'):
                if lang == 'en':
                    text = re.sub(r'(?<=[a-z])\r?\n(?=[a-z])', ' ', text)
                for index, line in enumerate(filter(str.strip, text.splitlines())):
                    self.store(group, lang, index, line.strip(), dict(location, node=[index]))
                return True
            for number, line in enumerate(text.splitlines(), 1):
                key, sep, value = line.partition('=')
                self.store(group, lang or 'original', key if sep else number, value if sep else line,
                            dict(location, line=number))
            return True
        return False
