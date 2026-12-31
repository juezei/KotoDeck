"""Extract one source column and align Chinese cells in Godot locale CSVs."""
import csv
import io
from pathlib import PurePosixPath
import re

from core.common import CJK_RE, HANGUL_RE, KANA_RE, validate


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
        if not any(char.isalpha() for char in src):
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
