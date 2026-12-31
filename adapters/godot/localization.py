"""Extract one source column and align Chinese cells in Godot locale CSVs."""
import csv
from collections import defaultdict
import io
import json
from pathlib import PurePosixPath
import re

from core.common import CJK_RE, HANGUL_RE, KANA_RE, validate
from core.library.text_evidence import classify_text


_ORIGINAL_COLUMN = ('source', 'src', 'original', '原文')
_SOURCE_COLUMNS = (
    ('en', 'enus', 'engb', 'english', '英文', '英語', '英语'),
    ('ja', 'jp', 'jajp', 'japanese', '日本語', '日文', '日语'),
    ('ko', 'kr', 'kokr', 'korean', '한국어', '韓文', '韩文'),
    ('fr', 'french'), ('de', 'german'), ('es', 'spanish'), ('ru', 'russian'),
)
_CHINESE_COLUMNS = (
    ('zhcn', 'zhhans', 'zhhanscn', 'cn', 'chs', 'schinese', 'simplifiedchinese', 'chinesesimplified',
     '简体中文', '簡體中文', '简中', '簡中'),
    ('zh', 'chinese', '中文'),
    ('zhtw', 'zhhk', 'zhhant', 'zhhanttw', 'zhhanthk', 'tw', 'cht', 'tchinese', 'traditionalchinese',
     'chinesetraditional', '繁体中文', '繁體中文', '繁中'),
)
_FORMAT_CONTROLS = re.compile(r'%%|%[-+0 #]*\d*(?:\.\d+)?[scdoxXfv]|\\[nrt\\]')


def _reader(content):
    return csv.reader(io.StringIO(content))


def csv_rows(content):
    """Legacy CSVs have one header row and no language information."""
    rows = _reader(content)
    next(rows, None)
    return rows


def _language_indices(header, groups):
    return [index for aliases in groups for index, key in enumerate(header) if key in aliases]


def _cell(cells, index):
    if index >= len(cells):
        return ''
    value = cells[index].strip().replace('\r\n', '\n').replace('\r', '\n')
    return '' if '\x00' in value or '\ufffd' in value else value


def _chinese_pair(src, dst):
    return (CJK_RE.search(dst) and not KANA_RE.search(dst) and not HANGUL_RE.search(dst)
            and _FORMAT_CONTROLS.findall(src) == _FORMAT_CONTROLS.findall(dst)
            and not validate(src, dst, engine='godot'))


def localized_csv(rel, content):
    """Return None for an ordinary CSV, or one entry per populated source row."""
    rows = _reader(content)
    header = [re.sub(r'[\s_.()-]+', '', cell.lstrip('\ufeff').casefold()) for cell in next(rows, [])]
    sources = _language_indices(header, _SOURCE_COLUMNS)
    chinese = _language_indices(header, _CHINESE_COLUMNS)
    if not (sources or chinese):
        return None
    originals = _language_indices(header, (_ORIGINAL_COLUMN,))
    source_columns = originals or sources
    if not source_columns:
        return []
    # Choose once per file; an empty source cell must not create a mixed-language entry.
    source = source_columns[0]
    kind = 'dialogue' if PurePosixPath(rel).stem.casefold().startswith('story_') else 'ui'
    entries = []
    for cells in rows:
        src = _cell(cells, source)
        if not src:
            continue
        dst = next((value for index in chinese if _chinese_pair(src, value := _cell(cells, index))), '')
        line = rows.line_num
        row = dict(id=f'{rel}:{line}', file=rel, line=line, type='godot_csv', kind=kind, text=src, dst=dst)
        if dst:
            row['translation_source'] = 'builtin'
        if kind == 'dialogue':
            row.update(speaker=None, speaker_known=False)
        entries.append(row)
    return entries


def dialogue_resource(rel, content):
    """Dialogue Manager serializes lines in lexicographic ID order, with a duplicate raw script."""
    body = content.partition('\nraw_text =')[0].partition('\nlines = {')[2]
    blocks = re.split(r'(?m)^"([0-9]{1,12})": \{\s*$', body)
    groups = defaultdict(list)
    title = ''
    decoder = json.JSONDecoder(strict=False)
    for line, block in sorted(zip(blocks[1::2], blocks[2::2]), key=lambda pair: int(pair[0])):
        tag = re.search(r'(?m)^"type": &"(title|dialogue|response)"', block)
        if not tag:
            continue
        value, _ = decoder.raw_decode(block.partition('"text": ')[2])
        if not isinstance(value, str) or re.search(r'[\0\ud800-\udfff]', value):
            raise ValueError('invalid DialogueResource text')
        if tag[1] == 'title':
            title = value
        elif value.strip():
            speaker = re.search(r'(?m)^"character": "([^"\\]{1,32})"', block)
            kind = 'choice' if tag[1] == 'response' else 'dialogue'
            groups[title].append((int(line), kind, value, speaker[1] if speaker else None))
    entries = []
    for title, rows in groups.items():
        target = []
        if title.endswith(('Jap', 'Chi', 'Eng')):
            prefix = title[:-3]
            source = next(k for k in ('Jap', 'Eng', 'Chi') if prefix + k in groups)
            if title != prefix + source:
                continue
            if source != 'Chi':
                target = groups.get(prefix + 'Chi', [])
                if [r[1] for r in target] != [r[1] for r in rows]:
                    target = []
        for i, (line, kind, src, speaker) in enumerate(rows):
            dst = target[i][2] if target and _chinese_pair(src, target[i][2]) else ''
            row = dict(id=f'{rel}:{line}', file=rel, line=line, type=kind, text=src, dst=dst,
                       **classify_text(src, kind=kind, speaker=speaker))
            if dst:
                row['translation_source'] = 'builtin'
            entries.append(row)
    return entries
