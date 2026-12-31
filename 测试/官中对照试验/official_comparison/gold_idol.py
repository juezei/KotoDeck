"""NTR Idol's English and both Chinese columns live in cooked DataTables."""
from collections import defaultdict
import re
import struct

from gold_assets import _pair
from gold_ue import Cursor

# Expected localized field counts for this edition. Some rows have multiple UI fields.
COUNTS = {
    'DT_AN_Hint': 727, 'DT_BaseAction_Hint': 203, 'DT_CallEri': 28,
    'DT_ChatRoom': 49, 'DT_Confirm_Widget_Pu': 99, 'DT_Drama': 1882,
    'DT_Fword': 135, 'DT_Loading': 123, 'DT_MainUI': 45, 'DT_Memery': 34,
    'DT_SQ': 132, 'DT_Shop': 118, 'DT_Talk_Touch': 107, 'DT_Task2': 130,
    'DT_Tutorial': 58, 'DT_UI2_Setting': 80, 'DT_main_hint': 76,
    'DT_talktosome': 906, 'dt_settle': 50,
}


def _fields(table, raw):
    start, = struct.unpack_from('<I', raw, 4)
    marker = struct.pack('<I', len(table)+1) + table.encode('ascii') + b'\0'
    count = 0
    for match in re.finditer(re.escape(marker), raw[start:]):
        cursor = Cursor(raw, start+match.end())
        address = cursor.text()
        value = cursor.text()
        count += 1
        if table in ('DT_Fword', 'DT_MainUI', 'DT_UI2_Setting', 'dt_settle'):
            part = re.search(r'(^|_)(zh-TW|zh-CN|en|jp|kr)(?=[_-])', address)
            if not part:
                raise ValueError(f'unrecognized language key {address}')
            yield address[:part.start(2)] + address[part.end(2):], part[2], value
        elif table == 'DT_talktosome' and address == '573_zh-TW-Title':
            # This entry only contains the Traditional, Japanese and Korean cells.
            yield address, 'zh-TW', value
        else:
            yield address, 'zh-TW', value
            yield address, 'zh-CN', cursor.text()
            if table == 'DT_Drama':
                cursor.text()  # Japanese precedes English in the dialogue table
            yield address, 'en', cursor.text()
    if count != COUNTS[table]:
        raise ValueError(f'{table} has {count} localization fields, expected {COUNTS[table]}')


def _camera(raw):
    start, = struct.unpack_from('<I', raw, 4)
    cursor = Cursor(raw, start+14)
    for tag in ['en', 'zh-TW', 'zh-CN']:
        cursor.pos += 11
        for i in range(4):
            yield str(i), tag, cursor.text()


def dialogue(store):
    wanted = set(COUNTS) | {'DT_CameraUI_language'}
    for name, index in sorted(store.entries):
        table = name.removesuffix('.uasset')
        if table not in wanted:
            continue
        wanted.remove(table)
        raw = store.read(index)
        rows = defaultdict(dict)
        fields = _camera(raw) if table == 'DT_CameraUI_language' else _fields(table, raw)
        for key, tag, value in fields:
            if tag in rows[key]:
                raise ValueError(f'duplicate {table} {key} {tag}')
            rows[key][tag] = value
        for key, cells in rows.items():
            src = cells.get('en', '')
            simplified = cells.get('zh-CN', '')
            traditional = cells.get('zh-TW', '')
            variants = [traditional] if traditional and traditional != simplified else []
            yield from _pair(f'{table}/{key}', src, simplified or traditional, dst_variants=variants)
    if wanted:
        raise ValueError(f'missing DataTables {sorted(wanted)}')
