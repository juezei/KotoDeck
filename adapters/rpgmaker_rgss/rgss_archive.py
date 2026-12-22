"""RPG Maker XP/VX/VX Ace 加密归档（Game.rgssad / Game.rgss2a / Game.rgss3a）纯 Python 只读解包器。

严格只读（绝不修改游戏目录任何文件），仅在内存中解密 Data/*.rvdata2|rvdata|rxdata
供 Marshal 解析器提取文本。
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass

_RGSS_MAGIC = b"RGSSAD\x00"
_RGSS_ARCHIVE_NAMES = ("Game.rgss3a", "Game.rgss2a", "Game.rgssad")
_DATA_EXTS = (".rvdata2", ".rvdata", ".rxdata")
_MAX_ENTRIES = 100_000
_MAX_NAME_LEN = 1024


@dataclass(frozen=True)
class RgssEntry:
    path: str
    offset: int
    size: int
    key: int


def find_rgss_archive(game_dir: str) -> str:
    """查找游戏根目录下的 RGSS 加密归档文件（优先 rgss3a > rgss2a > rgssad）。"""
    root = os.path.abspath(game_dir)
    if not os.path.isdir(root):
        return ""
    for fn in _RGSS_ARCHIVE_NAMES:
        cand = os.path.join(root, fn)
        if os.path.isfile(cand):
            return cand
    try:
        entries = os.listdir(root)
    except OSError:
        return ""
    lower_map = {fn.lower(): fn for fn in entries}
    for fn in _RGSS_ARCHIVE_NAMES:
        hit = lower_map.get(fn.lower())
        if hit:
            cand = os.path.join(root, hit)
            if os.path.isfile(cand):
                return cand
    return ""


def _decode_entry_name(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp932", errors="replace")
    return text.replace("\\", "/").lstrip("/")


def _decrypt_payload(raw: bytes, entry_key: int) -> bytes:
    """按 RGSS 规范解密单个条目字节流（v1 与 v3 数据块解密算法一致）。"""
    n = len(raw)
    if n == 0:
        return b""
    out = bytearray(n)
    key = entry_key & 0xFFFFFFFF
    full = n & ~3
    pos = 0
    while pos < full:
        chunk = struct.unpack_from("<I", raw, pos)[0] ^ key
        struct.pack_into("<I", out, pos, chunk)
        key = (key * 7 + 3) & 0xFFFFFFFF
        pos += 4
    if pos < n:
        key_bytes = struct.pack("<I", key)
        for i in range(n - pos):
            out[pos + i] = raw[pos + i] ^ key_bytes[i]
    return bytes(out)


def _index_v1(fp, file_size: int) -> list[RgssEntry]:
    entries: list[RgssEntry] = []
    key = 0xDEADCAFE
    while len(entries) < _MAX_ENTRIES:
        raw_len = fp.read(4)
        if not raw_len:
            break
        if len(raw_len) < 4:
            raise ValueError("truncated RGSSAD v1 entry header")
        name_len = struct.unpack("<I", raw_len)[0] ^ key
        key = (key * 7 + 3) & 0xFFFFFFFF
        if name_len == 0 or name_len > _MAX_NAME_LEN:
            raise ValueError(f"invalid RGSSAD v1 entry name length: {name_len}")
        raw_name = fp.read(name_len)
        if len(raw_name) != name_len:
            raise ValueError("truncated RGSSAD v1 entry name")
        dec_name = bytearray(name_len)
        for i, b in enumerate(raw_name):
            dec_name[i] = b ^ (key & 0xFF)
            key = (key * 7 + 3) & 0xFFFFFFFF
        raw_size = fp.read(4)
        if len(raw_size) != 4:
            raise ValueError("truncated RGSSAD v1 entry size")
        size = struct.unpack("<I", raw_size)[0] ^ key
        key = (key * 7 + 3) & 0xFFFFFFFF
        offset = fp.tell()
        if offset + size > file_size:
            raise ValueError("RGSSAD v1 entry exceeds archive size")
        entries.append(RgssEntry(_decode_entry_name(bytes(dec_name)), offset, size, key))
        fp.seek(offset + size)
    return entries


def _index_v3(fp, file_size: int) -> list[RgssEntry]:
    raw_seed = fp.read(4)
    if len(raw_seed) != 4:
        raise ValueError("truncated RGSS3A header seed")
    seed = struct.unpack("<I", raw_seed)[0]
    key = (seed * 9 + 3) & 0xFFFFFFFF
    key_bytes = struct.pack("<I", key)
    entries: list[RgssEntry] = []
    while len(entries) < _MAX_ENTRIES:
        hdr = fp.read(16)
        if len(hdr) != 16:
            raise ValueError("truncated RGSS3A directory entry")
        off_enc, size_enc, ekey_enc, nlen_enc = struct.unpack("<4I", hdr)
        offset = off_enc ^ key
        if offset == 0:
            break
        size = size_enc ^ key
        entry_key = ekey_enc ^ key
        name_len = nlen_enc ^ key
        if name_len == 0 or name_len > _MAX_NAME_LEN:
            raise ValueError(f"invalid RGSS3A entry name length: {name_len}")
        raw_name = fp.read(name_len)
        if len(raw_name) != name_len:
            raise ValueError("truncated RGSS3A entry name")
        dec_name = bytes(b ^ key_bytes[i & 3] for i, b in enumerate(raw_name))
        if offset + size > file_size:
            raise ValueError("RGSS3A entry exceeds archive size")
        entries.append(RgssEntry(_decode_entry_name(dec_name), offset, size, entry_key))
    return entries


def list_rgss_entries(archive_path: str) -> list[RgssEntry]:
    """读取 RGSS 归档目录索引（支持 v1 RGSSAD/RGSS2A 与 v3 RGSS3A）。"""
    file_size = os.path.getsize(archive_path)
    with open(archive_path, "rb") as fp:
        head = fp.read(8)
        if len(head) != 8 or head[:7] != _RGSS_MAGIC:
            raise ValueError("invalid RGSS archive magic")
        version = head[7]
        if version == 1:
            return _index_v1(fp, file_size)
        if version == 3:
            return _index_v3(fp, file_size)
        raise ValueError(f"unsupported RGSS archive version: {version}")


def read_rgss_data_files(
    archive_path: str,
    *,
    max_file_bytes: int = 32 * 1024 * 1024,
) -> dict[str, bytes]:
    """只读解包归档内 Data/*.rvdata2|rvdata|rxdata 文件（跳过 Scripts.*）。

    返回 `{basename: decrypted_bytes}`，例如 `{"System.rvdata2": b"...", "Map001.rvdata2": b"..."}`。
    """
    entries = list_rgss_entries(archive_path)
    result: dict[str, bytes] = {}
    with open(archive_path, "rb") as fp:
        for ent in entries:
            parts = ent.path.split("/")
            if len(parts) != 2 or parts[0].lower() != "data":
                continue
            base = parts[1]
            low = base.lower()
            if not low.endswith(_DATA_EXTS) or low.startswith("scripts."):
                continue
            if ent.size > max_file_bytes:
                continue
            fp.seek(ent.offset)
            raw = fp.read(ent.size)
            if len(raw) != ent.size:
                continue
            result[base] = _decrypt_payload(raw, ent.key)
    return result
