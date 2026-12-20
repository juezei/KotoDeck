"""Electron app.asar 只读头解析与 TyranoScript 封包探测/提取工具（纯标准库，零写入）。"""
from __future__ import annotations

import json
import os
import struct

_MAX_ASAR_HEADER_BYTES = 16 * 1024 * 1024
_MAX_FILE_READ_BYTES = 10 * 1024 * 1024
_ASAR_CACHE_MAX = 32
_ASAR_HEADER_CACHE: dict[tuple[str, int, int], tuple[dict, int]] = {}
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_COVER_KEYWORDS = ("title", "cover", "top", "menu", "logo")


def _find_asar_path(game_dir: str) -> str:
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    p = os.path.join(os.path.abspath(game_dir), "resources", "app.asar")
    return p if os.path.isfile(p) else ""


def load_asar_header(asar_path: str) -> tuple[dict, int] | None:
    """只读解析 app.asar 前 16 字节头部与 JSON 文件树，返回 (tree, data_base)。"""
    if not asar_path or not os.path.isfile(asar_path):
        return None
    try:
        st = os.stat(asar_path)
    except OSError:
        return None
    key = (os.path.normcase(os.path.abspath(asar_path)), st.st_mtime_ns, st.st_size)
    cached = _ASAR_HEADER_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        with open(asar_path, "rb") as f:
            raw16 = f.read(16)
            if len(raw16) < 16:
                return None
            u0, u1, _u2, u3 = struct.unpack("<IIII", raw16)
            if u0 != 4 or u3 < 2 or u3 > _MAX_ASAR_HEADER_BYTES:
                return None
            hdr_raw = f.read(u3)
            if len(hdr_raw) < u3:
                return None
        tree = json.loads(hdr_raw.decode("utf-8"))
        if not isinstance(tree, dict) or not isinstance(tree.get("files"), dict):
            return None
        data_base = 8 + u1
    except Exception:
        return None
    if len(_ASAR_HEADER_CACHE) >= _ASAR_CACHE_MAX:
        _ASAR_HEADER_CACHE.pop(next(iter(_ASAR_HEADER_CACHE)), None)
    _ASAR_HEADER_CACHE[key] = (tree, data_base)
    return tree, data_base


def _get_node(tree: dict, rel_parts: tuple[str, ...]) -> dict | None:
    cur = tree
    for part in rel_parts:
        files = cur.get("files") if isinstance(cur, dict) else None
        if not isinstance(files, dict) or part not in files:
            return None
        cur = files[part]
    return cur if isinstance(cur, dict) else None


def asar_is_tyrano(game_dir: str) -> bool:
    """判断 <game_dir>/resources/app.asar 内是否封装了 TyranoScript 工程。"""
    asar_path = _find_asar_path(game_dir)
    if not asar_path:
        return False
    loaded = load_asar_header(asar_path)
    if not loaded:
        return False
    tree, _ = loaded
    has_tyrano = _get_node(tree, ("tyrano",)) is not None
    has_scenario = _get_node(tree, ("data", "scenario")) is not None
    return has_tyrano and has_scenario


def read_asar_file_bytes(
    asar_path: str,
    rel_parts: tuple[str, ...],
    max_bytes: int = _MAX_FILE_READ_BYTES,
) -> bytes | None:
    """从 app.asar 或 app.asar.unpacked 中只读提取单个文件字节。"""
    loaded = load_asar_header(asar_path)
    if not loaded:
        return None
    tree, data_base = loaded
    node = _get_node(tree, rel_parts)
    if not node or "files" in node:
        return None
    size = int(node.get("size") or 0)
    if size < 0 or size > max_bytes:
        return None
    if node.get("unpacked"):
        unpacked_path = os.path.join(asar_path + ".unpacked", *rel_parts)
        if not os.path.isfile(unpacked_path):
            return None
        try:
            with open(unpacked_path, "rb") as f:
                return f.read(max_bytes)
        except OSError:
            return None
    if "offset" not in node:
        return None
    try:
        offset = int(node["offset"])
        if offset < 0:
            return None
        with open(asar_path, "rb") as f:
            f.seek(data_base + offset)
            data = f.read(size)
        return data if len(data) == size else None
    except (OSError, ValueError, TypeError):
        return None


def iter_asar_tyrano_ks(game_dir: str, max_files: int = 5000) -> list[tuple[str, str]]:
    """递归遍历 app.asar 内 data/scenario 下的所有 .ks 剧本文件并返回 (rel_posix, text)。"""
    asar_path = _find_asar_path(game_dir)
    if not asar_path:
        return []
    loaded = load_asar_header(asar_path)
    if not loaded:
        return []
    tree, _ = loaded
    scen_node = _get_node(tree, ("data", "scenario"))
    if not scen_node or not isinstance(scen_node.get("files"), dict):
        return []

    found_paths: list[tuple[str, ...]] = []

    def _collect(node: dict, prefix: tuple[str, ...]):
        files = node.get("files")
        if not isinstance(files, dict):
            return
        for name in sorted(files):
            if len(found_paths) >= max_files:
                return
            child = files[name]
            if not isinstance(child, dict):
                continue
            if "files" in child:
                _collect(child, (*prefix, name))
            elif name.lower().endswith(".ks"):
                found_paths.append((*prefix, name))

    _collect(scen_node, ("data", "scenario"))
    out: list[tuple[str, str]] = []
    for parts in found_paths:
        raw = read_asar_file_bytes(asar_path, parts, max_bytes=4 * 1024 * 1024)
        if raw is None:
            continue
        rel = "/".join(parts[2:])
        out.append((rel, raw.decode("utf-8-sig", errors="replace")))
    return out


def read_asar_tyrano_config(game_dir: str) -> str:
    """读取 app.asar 中 data/system/Config.tjs 文本（供硬指纹计算）。"""
    asar_path = _find_asar_path(game_dir)
    if not asar_path:
        return ""
    raw = read_asar_file_bytes(asar_path, ("data", "system", "Config.tjs"), max_bytes=512 * 1024)
    return raw.decode("utf-8-sig", errors="ignore") if raw else ""


def extract_asar_tyrano_cover(game_dir: str) -> tuple[bytes, str] | None:
    """从 app.asar 的 data/bgimage 或 data/image 中提取最合适的标题图/封面图字节。"""
    asar_path = _find_asar_path(game_dir)
    if not asar_path:
        return None
    loaded = load_asar_header(asar_path)
    if not loaded:
        return None
    tree, _ = loaded
    cands: list[tuple[int, int, tuple[str, ...], str]] = []
    for sub, base_prio in (("bgimage", 1), ("image", 2)):
        node = _get_node(tree, ("data", sub))
        files = node.get("files") if isinstance(node, dict) else None
        if not isinstance(files, dict):
            continue
        for name, child in files.items():
            if not isinstance(child, dict) or "files" in child:
                continue
            low = name.lower()
            ext = os.path.splitext(low)[1]
            if ext not in _IMG_EXTS:
                continue
            sz = int(child.get("size") or 0)
            if sz < 4096 or sz > _MAX_FILE_READ_BYTES:
                continue
            is_kw = any(k in low for k in _COVER_KEYWORDS)
            if is_kw:
                cands.append((base_prio, -sz, ("data", sub, name), ext))
            elif sub == "bgimage":
                cands.append((3, -sz, ("data", sub, name), ext))
    if not cands:
        return None
    cands.sort()
    for _prio, _nsz, parts, ext in cands[:8]:
        raw = read_asar_file_bytes(asar_path, parts, max_bytes=_MAX_FILE_READ_BYTES)
        if raw and len(raw) >= 4096:
            return raw, ext
    return None
