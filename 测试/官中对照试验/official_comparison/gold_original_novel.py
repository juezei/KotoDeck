"""两份英文发行版的静态正文、选项和菜单提示。仅依赖标准库。"""
import csv
import mmap
import re
import struct
import zlib
from pathlib import Path

_XP3 = b'XP3\r\n \n\x1a\x8bg\x01'
_TICK = '`'


def _blocks(data):
    cursor = 0
    while cursor < len(data):
        tag, length = struct.unpack_from('<4sQ', data, cursor)
        cursor += 12
        end = cursor + length
        if end > len(data):
            raise ValueError('truncated XP3 record')
        yield tag, data[cursor:end]
        cursor = end


def _inflate(archive, start, packed, size):
    if max(size, packed) > 16 * 1024 * 1024 or start + packed > len(archive):
        raise ValueError('unexpected XP3 record size')
    stream = zlib.decompressobj()
    result = stream.decompress(archive[start:start + packed], size + 1)
    if len(result) != size or not stream.eof or stream.unused_data:
        raise ValueError('invalid compressed record')
    return result


def _scripts(path):
    # 本版附加包只有一个 zlib 索引，KS 为单段、带 BOM 的 UTF-16。
    with path.open('rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        base = data.find(_XP3)
        if base < 0:
            raise ValueError('missing embedded XP3')
        index = base + struct.unpack_from('<Q', data, base + len(_XP3))[0]
        mode, packed, size = struct.unpack_from('<BQQ', data, index)
        if mode != 1:
            raise ValueError('unexpected XP3 index format')
        for tag, entry in _blocks(_inflate(data, index + 17, packed, size)):
            if tag != b'File':
                raise ValueError('nonstandard XP3 entry')
            fields = dict(_blocks(entry))
            info = fields[b'info']
            flags, original, stored, count = struct.unpack_from('<IQQH', info)
            name = info[22:].decode('utf-16-le')
            if not name.lower().endswith('.ks'):
                continue
            if flags or count * 2 != len(info) - 22:
                raise ValueError('protected or malformed KS entry')
            mode, offset, size, packed = struct.unpack('<IQQQ', fields[b'segm'])
            if mode not in (0, 1) or (size, packed) != (original, stored):
                raise ValueError('unsupported KS segment')
            start = base + offset
            raw = _inflate(data, start, packed, size) if mode else data[start:start + packed]
            if len(raw) != size or not raw.startswith(b'\xff\xfe'):
                raise ValueError('unexpected KS encoding or size')
            yield name, raw[2:].decode('utf-16-le')


def _kag(name, script):
    # 只取排版后的剧情文字和按钮悬停提示。存档标签、版本号不属于消息。
    speaker = ''
    skip_until = ''
    for number, raw in enumerate(script.splitlines(), 1):
        line = raw.strip()
        if skip_until:
            if line == skip_until:
                skip_until = ''
            continue
        if line.startswith(('@iscript', '@macro ')):
            skip_until = '@endscript' if line.startswith('@iscript') else '@endmacro'
            continue
        if line.startswith(('*', '[er]')):
            speaker = ''
        if not line or line.startswith((';', '*', '@')):
            continue
        position = f'{name}:{number}'
        for index, button in enumerate(re.finditer(r'\[button\s+([^\]]*)\]', line)):
            hint = re.search(r'\bhint="([^"&][^"]*)"', button[1])
            if hint:
                yield {'position': f'{position}:hint:{index}', 'src': hint[1], 'dst': '', 'kind': 'ui', 'file': name}
        if '[wrap ' not in line:
            continue
        # wrap 的 text 是测宽用副本。每次等待点击或翻页前为一处正文。
        for index, chunk in enumerate(re.split(r'\[(?:l|p)\]', line)):
            text = re.sub(r'\[[^\]]*\]', '', chunk).removesuffix('\\').strip()
            if not text:
                continue
            if who := re.fullmatch('＜([^＞]+)＞', text):
                speaker = who[1].strip()
                continue
            yield {'position': f'{position}:{index}', 'src': text, 'dst': '', 'file': name,
                   'speaker': speaker, 'kind': 'dialogue' if speaker else 'narration'}
        if '[p]' in line:
            speaker = ''


def _may_sky(data):
    # 日文注释存在损坏字节，本版所有活动脚本均是 ASCII。
    speaker = ''
    after_br = False
    for number, raw in enumerate(data.splitlines(), 1):
        raw = raw.strip()
        if not raw or raw.startswith(b';'):
            continue
        line = raw.decode('ascii')
        position = f'0.txt:{number}'
        command, _, args = line.partition(' ')
        if command in ('select', 'rmenu'):
            fields = next(csv.reader([args], skipinitialspace=True, strict=True))
            if len(fields) % 2:
                raise ValueError(f'incomplete options at {position}')
            for index, caption in enumerate(fields[::2]):
                if caption.startswith(_TICK):
                    yield {'position': f'{position}:{index}', 'src': caption[1:].strip(), 'dst': '',
                           'kind': 'choice' if command == 'select' else 'ui', 'file': '0.txt'}
        # 两处 br 后的续行省略了英文起始符。只认有明确正文形态的续行。
        continuation = after_br and line.startswith(('...', '!w')) and line.endswith('\\')
        after_br = line == 'br'
        if not line.startswith(_TICK) and not continuation:
            if line.startswith('*'):
                speaker = ''
            continue
        text = re.sub(r'!w[0-9]+', '', line.removeprefix(_TICK)).rstrip('\\@/').strip()
        if re.fullmatch(r'(?:\[ [^\]]+\]\s*)+', text):
            speaker = ' & '.join(item.strip() for item in re.findall(r'\[([^\]]+)\]', text))
        elif text:
            yield {'position': position, 'src': text, 'dst': '', 'file': '0.txt', 'speaker': speaker,
                   'kind': 'dialogue' if speaker else 'narration'}
            if line.endswith('\\'):
                speaker = ''


def read(case, root):
    root = Path(root)
    if case['id'] == 'remembrance':
        path = root / 'true.exe'
        rows = [row for name, script in _scripts(path) for row in _kag(name, script)]
    elif case['id'] == 'maysky':
        path = root / '0.txt'
        rows = list(_may_sky(path.read_bytes()))
    else:
        raise ValueError(f"unknown novel: {case['id']}")
    return rows, [path]
