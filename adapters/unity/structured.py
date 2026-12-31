"""Named language fields, indexed cells, and Naninovel localization documents."""
import re

from .languages import SURROGATE, locale, localized_row, valid_text


def component_rows(tree, rel, name):
    nodes = tree.get('Nodes')
    if isinstance(nodes, list) and any(isinstance(node, dict) and 'TextEng' in node for node in nodes):
        rows = []
        for index, node in enumerate(nodes):
            if not isinstance(node, dict):
                continue
            for choice, part in enumerate([node, *(node.get('Choices') or [])]):
                if not isinstance(part, dict):
                    continue
                values = dict(en=part.get('TextEng'), hans=part.get('TextChina'), hant=part.get('TextChinaTrad'))
                path = ['Nodes', index, 'Choices', choice - 1] if choice else ['Nodes', index]
                speaker = None if choice else part.get('Name')
                row = localized_row(values, file=rel, asset=name, node=path, speaker=speaker,
                                    key='choice' if choice else 'dialogue')
                if row:
                    rows.append(row)
        return rows
    if not all(k in tree for k in ('m_languageKeys', 'm_languageValues', 'm_fieldKeys', 'm_fieldValues')):
        return None
    # The numeric language IDs are local to this object. Fields may omit or reorder cells.
    languages = dict(zip(tree['m_languageValues'], map(locale, tree['m_languageKeys']), strict=True))
    rows = []
    for key, record in zip(tree['m_fieldKeys'], tree['m_fieldValues'], strict=True):
        values = {languages[i]: value for i, value in zip(record['m_keys'], record['m_values'], strict=True)
                  if languages.get(i)}
        if row := localized_row(values, key='ui', file=rel, asset=name, node=[key]):
            rows.append(row)
    return rows


def indexed_rows(obj, name, location):
    if name not in ('GameTextTable', 'ScenarioTable') or not isinstance(obj, dict):
        return None
    rows = []
    for label, data in obj.items():
        if not isinstance(data, list) or SURROGATE.search(label):
            return None
        for index, event in enumerate([data] if name == 'GameTextTable' else data):
            if name == 'ScenarioTable':
                if not isinstance(event, dict) or '_command' not in event:
                    return None
                cells = event.get('_text')
            else:
                cells = event
            if not cells:
                continue
            if not isinstance(cells, list) or len(cells) not in (4, 5) or not all(isinstance(s, str) for s in cells):
                return None
            values = dict(en=cells[2], hans=cells[1], hant=cells[0])
            kind = 'dialogue' if name == 'ScenarioTable' else 'ui'
            if row := localized_row(values, key=kind, node=[label, index], **location):
                rows.append(row)
    return rows


def naninovel(text, location, resource, lang, tables):
    header, _, body = text.partition('\n')
    match = re.search(r"<([\w-]+)> localization document for '(.+)'", header)
    path = re.fullmatch(r'naninovel/localization/([^/]+)/text/(.+)', resource, re.I)
    if match:
        lang, name = locale(match[1]), match[2]
        script = 'managed text' not in header
    elif path:
        lang, name = locale(path[1]), path[2]
        script = name.startswith('scripts/')
        body = text
    elif lang and location['asset'].lower() == 'characternames' and 'nani-' in location['file'].lower():
        name, script, body = 'CharacterNames', False, text
    else:
        return False
    if not lang or not valid_text(name):
        return True
    group = ('naninovel', script, name.casefold())
    if script:
        parts = re.split(r'(?m)^# ([^\r\n]+)\r?$', body)
        for label, block in zip(parts[1::2], parts[2::2]):
            value = '\n'.join(s for s in block.splitlines() if s.strip() and not s.startswith(';')).strip()
            if valid_text(label) and valid_text(value):
                tables.store(group, lang, label.strip(), value, dict(location, node=[label.strip()], key='dialogue'))
    else:
        for number, line in enumerate(body.splitlines(), 2 if match else 1):
            label, sep, value = line.partition(': ')
            if sep and not label.startswith(';') and valid_text(label):
                tables.store(group, lang, label, value.strip(), dict(location, line=number, key='ui'))
    return True
