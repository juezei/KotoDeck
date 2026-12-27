"""吉里吉里（Kirikiri/KAG，含 PE 内嵌 XP3）与 NScripter / ONScripter 轻量只读特征探测器。"""
from __future__ import annotations

import os
import re
import struct

XP3_MAGIC = b"XP3\r\n \n\x1a\x8b\x67\x01"
_KRKR_DLL_MARKERS = {"krmovie.dll", "krflash.dll", "krdevui.dll", "tvpwin32.dll"}
_KRKR_PLUGIN_DLLS = {"wuvorbis.dll", "wumsadp.dll", "extrans.dll", "fftgraph.dll", "layerexdraw.dll"}

_NS_STRONG_FILES = {"nscript.dat", "nscr_sec.dat", "pscript.dat"}
_NS_SCRIPT_TXTS = {"0.txt", "00.txt", "01.txt"}
_NS_ENGINE_EXES = {"nscr.exe", "onscripter.exe", "onscripter-en.exe", "ponscr.exe", "nscripter.exe"}
_NS_SCRIPT_DEFINE_RE = re.compile(rb"(?i)(?:^|[\r\n])\s*\*define\b")
_NS_SCRIPT_START_RE = re.compile(rb"(?i)(?:^|[\r\n])\s*(?:\*start\b|game\b)")


def find_pe_overlay_offset(exe_path: str) -> int:
    """解析 Windows PE 节表，返回最后一个有效节的原始结束偏移（overlay 起点）；非 PE 返回 0。"""
    try:
        with open(exe_path, "rb") as f:
            dos = f.read(64)
            if len(dos) < 64 or dos[:2] != b"MZ":
                return 0
            pe_off = struct.unpack_from("<I", dos, 0x3C)[0]
            if pe_off < 64 or pe_off > 1024 * 1024:
                return 0
            f.seek(pe_off)
            pe_hdr = f.read(24)
            if len(pe_hdr) < 24 or pe_hdr[:4] != b"PE\x00\x00":
                return 0
            num_sections = struct.unpack_from("<H", pe_hdr, 6)[0]
            opt_size = struct.unpack_from("<H", pe_hdr, 20)[0]
            if num_sections <= 0 or num_sections > 128 or opt_size > 8192:
                return 0
            f.seek(pe_off + 24 + opt_size)
            sec_table = f.read(num_sections * 40)
            if len(sec_table) < num_sections * 40:
                return 0
            max_end = 0
            for i in range(num_sections):
                raw_size, raw_ptr = struct.unpack_from("<II", sec_table, i * 40 + 16)
                if raw_size and raw_ptr:
                    end = raw_ptr + raw_size
                    if end > max_end:
                        max_end = end
            return max_end
    except OSError:
        return 0


def has_embedded_xp3(exe_path: str) -> bool:
    """快速只读探测 .exe 是否在 PE overlay 或文件主体尾部内嵌了吉里吉里 XP3 归档。"""
    if not exe_path or not os.path.isfile(exe_path):
        return False
    try:
        fsize = os.path.getsize(exe_path)
    except OSError:
        return False
    if fsize < len(XP3_MAGIC):
        return False

    pe_end = find_pe_overlay_offset(exe_path)
    try:
        with open(exe_path, "rb") as f:
            # 1. 标准 PE overlay 起点（True Remembrance 等内嵌 XP3 的常见布局）
            if pe_end > 0 and pe_end < fsize:
                f.seek(max(0, pe_end - 64))
                if XP3_MAGIC in f.read(65536):
                    return True
            # 2. 小文件（<= 2MB）直接扫描全文件，兼顾精简样本与非对齐封装
            if fsize <= 2 * 1024 * 1024:
                f.seek(0)
                if XP3_MAGIC in f.read():
                    return True
                return False
            # 3. 大文件补充检查前 1.5MB（小 EXE 外壳）与尾部 64KB 兜底
            f.seek(0)
            if XP3_MAGIC in f.read(1536 * 1024):
                return True
            f.seek(max(0, fsize - 65536))
            if XP3_MAGIC in f.read(65536):
                return True
    except OSError:
        return False
    return False


def _safe_listdir(path: str) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def probe_kirikiri_dir(game_dir: str) -> dict:
    """只读探测目录是否为吉里吉里（Kirikiri / KAG）游戏（支持外置 .xp3、内嵌 XP3 exe 与 DLL 特征）。"""
    empty = {"detected": False, "xp3_files": [], "embedded_xp3_exes": [], "dll_markers": []}
    if not game_dir or not os.path.isdir(game_dir):
        return empty
    root = os.path.abspath(game_dir)
    entries = _safe_listdir(root)
    if not entries:
        return empty

    xp3_files: list[str] = []
    embedded_exes: list[str] = []
    dll_markers: list[str] = []
    exe_files: list[str] = []

    for fn in entries:
        fp = os.path.join(root, fn)
        if not os.path.isfile(fp):
            continue
        low = fn.lower()
        if low.endswith(".xp3"):
            xp3_files.append(fn)
        elif low in _KRKR_DLL_MARKERS:
            dll_markers.append(fn)
        elif low.endswith(".exe") and not low.startswith(("unins", "setup", "vcredist", "dxsetup")):
            exe_files.append(fn)

    plugin_dir = os.path.join(root, "plugin")
    if os.path.isdir(plugin_dir):
        for fn in _safe_listdir(plugin_dir):
            if fn.lower() in _KRKR_PLUGIN_DLLS:
                dll_markers.append(f"plugin/{fn}")

    # 仅在未发现外置 .xp3 时检查主 exe 是否内嵌 XP3，最多探测前 6 个 exe 保证扫盘性能
    if not xp3_files and exe_files:
        for fn in exe_files[:6]:
            if has_embedded_xp3(os.path.join(root, fn)):
                embedded_exes.append(fn)

    # KAG3 散件工程必须同时有启动脚本和场景目录，单独的 .ks 也可能属于 Tyrano。
    loose = any(
        os.path.isfile(os.path.join(base, "startup.tjs"))
        and os.path.isdir(os.path.join(base, "scenario"))
        for base in (os.path.join(root, "data"), root)
    )
    detected = bool(xp3_files or embedded_exes or (dll_markers and exe_files) or loose)
    return {
        "detected": detected,
        "xp3_files": xp3_files,
        "embedded_xp3_exes": embedded_exes,
        "dll_markers": dll_markers,
    }


def _looks_like_nscripter_txt(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError:
        return False
    return bool(_NS_SCRIPT_DEFINE_RE.search(head) and _NS_SCRIPT_START_RE.search(head))


def probe_nscripter_dir(game_dir: str) -> dict:
    """只读探测目录是否为 NScripter / ONScripter 游戏（nscript.dat、0.txt + arc.nsa/.sar 等）。"""
    empty = {"detected": False, "scripts": [], "archives": [], "exes": []}
    if not game_dir or not os.path.isdir(game_dir):
        return empty
    root = os.path.abspath(game_dir)
    entries = _safe_listdir(root)
    if not entries:
        return empty

    strong_scripts: list[str] = []
    txt_scripts: list[str] = []
    archives: list[str] = []
    ns_exes: list[str] = []
    any_exes: list[str] = []

    for fn in entries:
        fp = os.path.join(root, fn)
        if not os.path.isfile(fp):
            continue
        low = fn.lower()
        if low in _NS_STRONG_FILES:
            strong_scripts.append(fn)
        elif low in _NS_SCRIPT_TXTS:
            txt_scripts.append(fn)
        elif low.endswith((".nsa", ".sar")):
            archives.append(fn)
        elif low in _NS_ENGINE_EXES:
            ns_exes.append(fn)
            any_exes.append(fn)
        elif low.endswith(".exe") and not low.startswith(("unins", "setup", "vcredist", "dxsetup")):
            any_exes.append(fn)

    detected = False
    if strong_scripts:
        detected = True
    elif archives and (txt_scripts or any_exes):
        detected = True
    elif txt_scripts and ns_exes:
        detected = True
    elif txt_scripts and any_exes:
        for fn in txt_scripts:
            if _looks_like_nscripter_txt(os.path.join(root, fn)):
                detected = True
                break

    return {
        "detected": detected,
        "scripts": strong_scripts + txt_scripts,
        "archives": archives,
        "exes": ns_exes or any_exes[:2],
    }
