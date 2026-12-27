"""自制标准 XP3 字节夹具，供容器与适配器集成测试共用。"""

import struct
import zlib

from core.library.archive_probes import XP3_MAGIC


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack("<4sQ", tag, len(data)) + data


def archive(
    files: dict[str, bytes], *, compressed=True, split=False, chain=False
) -> bytes:
    """split 混合原样和压缩段；chain 通过空首块串起逐项索引。"""
    result = bytearray(XP3_MAGIC)
    result.extend(bytes(8))
    records = []
    for name, data in files.items():
        middle = len(data) // 2
        segments = (
            [(data[:middle], False), (data[middle:], True)]
            if split
            else [(data, compressed)]
        )
        table = bytearray()
        stored = 0
        for raw, compress in segments:
            payload = zlib.compress(raw) if compress else raw
            table.extend(
                struct.pack("<IQQQ", compress, len(result), len(raw), len(payload))
            )
            result.extend(payload)
            stored += len(payload)
        encoded = name.encode("utf-16-le")
        info = struct.pack("<IQQH", 0, len(data), stored, len(encoded) // 2) + encoded
        adlr = struct.pack("<I", zlib.adler32(data))
        record = _chunk(b"info", info) + _chunk(b"segm", table) + _chunk(b"adlr", adlr)
        records.append(_chunk(b"File", record))
    pointer = len(XP3_MAGIC)
    blocks = [b"", *records] if chain else [b"".join(records)]
    for number, block in enumerate(blocks):
        struct.pack_into("<Q", result, pointer, len(result))
        more = number + 1 < len(blocks)
        flag = 0x80 if more else 0
        if compressed and block:
            packed = zlib.compress(block)
            result.extend(struct.pack("<BQQ", flag | 1, len(packed), len(block)))
            result.extend(packed)
        else:
            result.extend(struct.pack("<BQ", flag, len(block)))
            result.extend(block)
        if more:
            pointer = len(result)
            result.extend(bytes(8))
    return bytes(result)


def xp3(files: dict[str, bytes]) -> bytes:
    return archive(files)


def hxv4_archive() -> bytes:
    """空首段，第二段的非标准顶层块只含零填充，后续普通 File 也应跳过。"""
    raw = archive({"a.ks": b"Ignored[p]"}, chain=True, compressed=False)
    start = raw.index(b"File")
    block = _chunk(b"Hxv4", bytes(14)) + raw[start:]
    packed = zlib.compress(block)
    return raw[: start - 9] + struct.pack("<BQQ", 1, len(packed), len(block)) + packed
