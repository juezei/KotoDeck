"""标准 XP3 的只读索引和按需分段读取，所有偏移均相对于归档起点。"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from typing import BinaryIO

from core.library.archive_probes import XP3_MAGIC, find_pe_overlay_offset

_HEADER = len(XP3_MAGIC) + 8
_INFO = struct.Struct("<IQQH")
_SEGMENT = struct.Struct("<IQQQ")
_MAX_LINKS = 64
_MAX_SEGMENTS = 4096
_MAX_ENTRIES = 200_000
_MAX_INDEX = 64 << 20
_MAX_SCRIPT = 16 << 20
_MAX_TOTAL = 128 << 20


class FormatError(ValueError):
    """可以直接向用户展示的格式错误。"""


@dataclass
class Budget:
    """整次提取共享，失败的解压尝试也计入限额。"""

    index_bytes: int = 0
    script_bytes: int = 0
    entries: int = 0

    def charge_script(self, size: int, packed: int) -> None:
        if size > _MAX_SCRIPT or packed > _MAX_SCRIPT * 2:
            raise FormatError("单个脚本长度超限")
        cost = max(size, packed)
        if self.script_bytes + cost > _MAX_TOTAL:
            raise FormatError("脚本累计读取或解压量超限")
        self.script_bytes += cost


def embedded_offset(stream: BinaryIO) -> int | None:
    """PE 节尾与 XP3 之间可有填充；块间保留跨界标识。"""
    stream.seek(find_pe_overlay_offset(stream.name))
    tail = b""
    while block := stream.read(1 << 20):
        data = tail + block
        start = data.find(XP3_MAGIC)
        if start >= 0:
            return stream.tell() - len(data) + start
        tail = data[1 - len(XP3_MAGIC) :]
    return None


def _read(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise FormatError("XP3 数据截断")
    return data


def _inflate(data: bytes, expected: int) -> bytes:
    decoder = zlib.decompressobj()
    try:
        result = decoder.decompress(data, expected + 1)
    except zlib.error as exc:
        raise FormatError("zlib 数据损坏，解压失败") from exc
    if len(result) != expected or not decoder.eof or decoder.unused_data:
        raise FormatError("zlib 解压长度不符、流截断或含多余数据")
    return result


def _chunks(data: memoryview) -> Iterator[tuple[bytes, memoryview]]:
    pos = 0
    while pos < len(data):
        if pos + 12 > len(data):
            raise FormatError("XP3 索引块头截断")
        tag, size = struct.unpack_from("<4sQ", data, pos)
        pos += 12
        if pos + size > len(data):
            raise FormatError("XP3 索引块长度越界")
        yield tag, data[pos : pos + size]
        pos += size


def file_info(entry: memoryview) -> tuple[str, dict[bytes, memoryview]]:
    parts = {}
    for tag, value in _chunks(entry):
        if tag in parts:
            raise FormatError("File 中存在重复子块")
        if tag not in (b"info", b"segm", b"adlr"):
            raise FormatError("File 含未知子块，暂不支持自定义格式")
        parts[tag] = value
    info = parts.get(b"info")
    if info is None or len(info) < _INFO.size:
        raise FormatError("缺少 info 或文件信息截断")
    units = _INFO.unpack_from(info)[3]
    if not 0 < units <= 4096 or len(info) != _INFO.size + 2 * units:
        raise FormatError("XP3 文件名长度异常")
    try:
        name = bytes(info[_INFO.size :]).decode("utf-16-le").replace("\\", "/")
    except UnicodeDecodeError as exc:
        raise FormatError("XP3 文件名不是有效的 UTF-16LE") from exc
    if (
        ":" in name
        or "\0" in name
        or any(p in ("", ".", "..") for p in name.split("/"))
    ):
        raise FormatError("XP3 逻辑路径无效")
    return name, parts


class Archive:
    def __init__(self, stream: BinaryIO, base: int, budget: Budget):
        self.stream = stream
        self.base = base
        self.budget = budget
        self.size = stream.seek(0, 2) - base
        self.reserved = [(0, _HEADER)]

    def _index_blocks(self) -> Iterator[memoryview]:
        stream = self.stream
        stream.seek(self.base)
        if _read(stream, len(XP3_MAGIC)) != XP3_MAGIC:
            raise FormatError("非标准 XP3 标识或版本，暂不支持")
        for _ in range(_MAX_LINKS):
            # 续块指针紧随上一块的存储数据；新版归档可先放一个空续块。
            offset = int.from_bytes(_read(stream, 8), "little")
            if not _HEADER <= offset < self.size:
                raise FormatError("XP3 索引偏移越界")
            if any(start <= offset < end for start, end in self.reserved):
                raise FormatError("XP3 索引链循环或重叠")
            stream.seek(self.base + offset)
            flag, packed = struct.unpack("<BQ", _read(stream, 9))
            if flag & ~0x81:
                raise FormatError("未知 XP3 索引压缩方式或版本")
            size = int.from_bytes(_read(stream, 8), "little") if flag & 1 else packed
            cost = max(size, packed)
            if self.budget.index_bytes + cost > _MAX_INDEX:
                raise FormatError("XP3 索引累计读取或解压量超限")
            end = stream.tell() - self.base + packed + (8 if flag & 0x80 else 0)
            if end > self.size:
                raise FormatError("XP3 索引长度越界或续块指针截断")
            if any(offset < start < end for start, _ in self.reserved):
                raise FormatError("XP3 索引块重叠")
            self.reserved.append((offset, end))
            self.budget.index_bytes += cost
            data = _read(stream, packed)
            yield memoryview(_inflate(data, size) if flag & 1 else data)
            if not flag & 0x80:
                return
        raise FormatError("XP3 索引链过长")

    def entries(self) -> list[memoryview]:
        # 先验证完整索引链，防止后续读取脚本改变续块指针位置。
        entries = []
        for index_no, block in enumerate(self._index_blocks(), 1):
            for chunk_no, (tag, entry) in enumerate(_chunks(block), 1):
                if tag != b"File":
                    # 未知顶层块可能影响整包，不能跳过它再按普通 File 读取。
                    label = tag.decode("ascii") if tag.isalnum() else f"0x{tag.hex()}"
                    reason = (
                        "非标准索引，可能受保护" if tag == b"Hxv4" else "非标准索引布局"
                    )
                    raise FormatError(
                        f"XP3 第 {index_no} 段索引的第 {chunk_no} 个顶层块为 "
                        f"{label}（{len(entry)} 字节），{reason}，已跳过整包，可使用局内 OCR"
                    )
                if self.budget.entries >= _MAX_ENTRIES:
                    raise FormatError("XP3 索引总项数超限")
                self.budget.entries += 1
                entries.append(entry)
        if not entries:
            raise FormatError("XP3 索引未找到标准 File 项")
        return entries

    def read_script(self, parts: dict[bytes, memoryview]) -> bytes:
        flags, size, packed, _ = _INFO.unpack_from(parts[b"info"])
        if flags & 0x80000000:
            raise FormatError("脚本带有保护标记，已跳过，可使用局内 OCR")
        if flags:
            raise FormatError("未知文件标志或自定义过滤器，已跳过，可使用局内 OCR")
        table = parts.get(b"segm")
        if not table or len(table) % _SEGMENT.size:
            raise FormatError("缺少 segm 或分段表长度异常")
        if len(table) > _MAX_SEGMENTS * _SEGMENT.size:
            raise FormatError("脚本分段数量超限")
        checksum = parts.get(b"adlr")
        if checksum is None or len(checksum) != 4:
            raise FormatError("缺少 adlr 或校验值长度异常")
        segments = list(_SEGMENT.iter_unpack(table))
        if sum(s[2] for s in segments) != size or sum(s[3] for s in segments) != packed:
            raise FormatError("分段长度合计与 info 不符")
        for flag, offset, raw_size, stored in segments:
            if flag not in (0, 1):
                raise FormatError("未知分段压缩方式或过滤器，已跳过，可使用局内 OCR")
            if not flag and raw_size != stored:
                raise FormatError("未压缩分段长度不符")
            end = offset + stored
            if offset < _HEADER or end > self.size:
                raise FormatError("脚本分段偏移或长度越界")
            if any(offset < right and end > left for left, right in self.reserved):
                raise FormatError("脚本分段与索引重叠")
        self.budget.charge_script(size, packed)
        chunks = []
        for flag, offset, raw_size, stored in segments:
            self.stream.seek(self.base + offset)
            data = _read(self.stream, stored)
            chunks.append(_inflate(data, raw_size) if flag else data)
        result = b"".join(chunks)
        if zlib.adler32(result) != int.from_bytes(checksum, "little"):
            raise FormatError("脚本 Adler-32 完整性校验失败，已跳过，可使用局内 OCR")
        return result
