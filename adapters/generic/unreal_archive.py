"""Bounded storage access for plain UE5 PAK v11 and IoStore v5 localization data."""
from pathlib import Path
import struct
import subprocess
import sys

_LIMIT = 32 << 20


class Reader:
    def __init__(self, data, offset=0):
        self.data = data
        self.pos = offset

    def take(self, size):
        end = self.pos + size
        if not 0 <= self.pos <= end <= len(self.data):
            raise ValueError('truncated Unreal field')
        value = self.data[self.pos:end]
        self.pos = end
        return value

    def unpack(self, fmt):
        return struct.unpack('<' + fmt, self.take(struct.calcsize('<' + fmt)))

    def count(self, limit=250_000):
        n, = self.unpack('I')
        if n > limit:
            raise ValueError('Unreal array too large')
        return n

    def text(self):
        length, = self.unpack('i')
        if not length:
            return ''
        if abs(length) > 1 << 20:
            raise ValueError('invalid FString length')
        value = self.take(length).decode() if length > 0 else self.take(-2 * length).decode('utf-16le')
        if not value.endswith('\0') or '\0' in value[:-1]:
            raise ValueError('invalid FString')
        return value[:-1]


def _read(stream, pos, length):
    if not 0 <= length <= _LIMIT or pos < 0:
        raise ValueError('invalid Unreal range')
    stream.seek(pos)
    data = stream.read(length)
    if len(data) != length:
        raise ValueError('truncated Unreal resource')
    return data


def _decode(blocks):
    suffix = '.exe' if sys.platform == 'win32' else ''
    if getattr(sys, 'frozen', False):
        folder = Path(sys._MEIPASS)
    else:
        folder = Path(__file__).resolve().parents[2] / 'build' / 'ue-blocks' / 'release'
    tool = folder / ('ue_blocks' + suffix)
    if not tool.is_file():
        raise FileNotFoundError('缺少 Kraken 解压组件，请编译 scripts/ue_blocks 或检查安装包')
    payload = bytearray()
    expected = 0
    for data, size in blocks:
        if not 0 < len(data) <= 131072 or not 0 < size <= 65536:
            raise ValueError('invalid compression block')
        payload.extend(struct.pack('<II', len(data), size))
        payload.extend(data)
        expected += size
    payload.extend(bytes(8))
    result = subprocess.run([str(tool)], input=payload, capture_output=True, timeout=60,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode or len(result.stdout) != expected:
        raise ValueError('Kraken decompression failed')
    return result.stdout


def _resource(stream, index, offset, oodle):
    flags, start, size = Reader(index, offset).unpack('III')
    if flags >> 29 != 7 or flags & (1 << 22) or size > _LIMIT:
        raise ValueError('encrypted or unsupported PAK entry')
    header = _read(stream, start, 53)
    _, packed, actual, method = struct.unpack_from('<QQQI', header)
    if actual != size or method != (flags >> 23) & 63:
        raise ValueError('inconsistent PAK header')
    if not method and size == packed and not header[48]:
        return _read(stream, start + 53, size)
    count, = struct.unpack_from('<I', header, 48)
    if not oodle or method != 1 or count != (size + 65535) // 65536:
        raise ValueError('unsupported PAK compression')
    ranges = _read(stream, start + 52, count * 16 + 5)
    if ranges[-5] or int.from_bytes(ranges[-4:], 'little') != 65536:
        raise ValueError('encrypted or unsupported PAK blocks')
    blocks = []
    previous = 52 + len(ranges)
    for i, (left, right) in enumerate(struct.iter_unpack('<QQ', ranges[:-5])):
        if not previous <= left < right or right - left > 131072:
            raise ValueError('invalid PAK block')
        blocks.append((_read(stream, start + left, right - left), min(65536, size - i * 65536)))
        previous = right
    if sum(len(data) for data, _ in blocks) != packed:
        raise ValueError('incomplete PAK entry')
    return _decode(blocks)


def packed_locales(path):
    with path.open('rb') as stream:
        footer = _read(stream, path.stat().st_size - 205, 205)
        if footer[0]:
            raise ValueError('encrypted PAK index')
        magic, version, pos, length = struct.unpack_from('<IIQQ', footer, 1)
        if (magic, version) != (0x5a6f12e1, 11):
            raise ValueError('unsupported PAK version')
        header = Reader(_read(stream, pos, length))
        header.text()
        header.take(12)
        if header.count(1):
            header.take(36)
        if not header.count(1):
            raise ValueError('missing PAK directory')
        start, size = header.unpack('QQ')
        header.take(20)
        encoded = header.take(header.count(_LIMIT))
        directory = Reader(_read(stream, start, size))
        for _ in range(directory.count()):
            folder = directory.text().lower().strip('/').split('/')
            for _ in range(directory.count()):
                name = directory.text()
                offset, = directory.unpack('i')
                if folder[-4:-1] != ['content', 'localization', 'game'] or name.lower() != 'game.locres':
                    continue
                lang = folder[-1]
                if lang in ('en', 'ja', 'zh-cn', 'zh-hans', 'zh-tw', 'zh-hant'):
                    yield lang, _resource(stream, encoded, offset, footer[45:51] == b'Oodle\0')


class Container:
    def __init__(self, toc):
        self.path = toc.with_suffix('.ucas')
        with toc.open('rb') as stream:
            self.data = _read(stream, 0, toc.stat().st_size)
        header = Reader(self.data)
        if header.take(16) != b'-==--==--==--==-':
            raise ValueError('invalid IoStore magic')
        version, start, count, blocks, width, codecs, stride, block_size, size = header.unpack('9I')
        flags, seeds, _, extra = struct.unpack_from('<IIQI', self.data, 80)
        if (version, flags, width, codecs, block_size) != (5, 9, 12, 1, 65536):
            raise ValueError('encrypted or unsupported IoStore')
        self.chunks = start + count * 12
        self.blocks = self.chunks + count * 10 + (seeds + extra) * 4
        self.limit = blocks
        header.pos = self.blocks + blocks * width
        if not header.take(stride).startswith(b'Oodle\0'):
            raise ValueError('unknown IoStore compression')
        directory = Reader(header.take(size))
        directory.text()
        directory.take(16 * directory.count())
        files = directory.take(12 * directory.count())
        names = [directory.text() for _ in range(directory.count())]
        if directory.pos != size:
            raise ValueError('unparsed IoStore directory')
        self.assets = {}
        for name, _, index in struct.iter_unpack('<III', files):
            if name >= len(names):
                raise ValueError('invalid IoStore filename')
            asset = names[name]
            if index < count and asset.endswith('.uasset') and asset.lower().startswith(('cn_', 'en_', 'dt_')):
                self.assets[asset[:-7]] = None if asset[:-7] in self.assets else index

    def read(self, index):
        if index is None:
            raise ValueError('ambiguous package name')
        meta = Reader(self.data, self.chunks + 10 * index)
        pos = int.from_bytes(meta.take(5), 'big')
        size = int.from_bytes(meta.take(5), 'big')
        if not 0 < size <= _LIMIT or pos + size > self.limit * 65536:
            raise ValueError('invalid IoStore extent')
        compressed, parts = [], []
        with self.path.open('rb') as stream:
            for block in range(pos >> 16, ((pos + size - 1) >> 16) + 1):
                record = Reader(self.data, self.blocks + 12 * block)
                offset = int.from_bytes(record.take(5), 'little')
                packed = int.from_bytes(record.take(3), 'little')
                raw = int.from_bytes(record.take(3), 'little')
                method, = record.unpack('B')
                if method > 1 or not 0 < packed <= 131072 or not 0 < raw <= 65536:
                    raise ValueError('unsupported IoStore block')
                data = _read(stream, offset, packed)
                if method:
                    compressed.append((data, raw))
                    parts.append(raw)
                elif packed == raw:
                    parts.append(data)
                else:
                    raise ValueError('incomplete IoStore block')
        decoded = Reader(_decode(compressed) if compressed else b'')
        data = b''.join(decoded.take(part) if isinstance(part, int) else part for part in parts)
        return Reader(data, pos & 65535).take(size)
