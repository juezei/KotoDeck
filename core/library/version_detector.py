"""底层二进制与引擎配置游戏版本号提取器（零第三方依赖）。

支持从以下编译产物中直接提取开发者写入的真实作品版本号（如 1.1.0 / 1.0.5b）：
1. Unity：未压缩 globalgamemanagers / mainData，以及 UnityFS LZ4 压缩包 data.unity3d 中的 PlayerSettings.bundleVersion；
2. Ren'Py：源码 game/options.rpy 或编译后 game/options.rpyc（zlib AST）中的 config.version；
3. RPG Maker / Tyrano：package.json version 与 System.json gameTitle 内嵌版本号；
4. 通用 Windows EXE：PE 资源表 UTF-16LE ProductVersion（自动过滤 Unity/NW.js/Electron 引擎外壳版本号）。
"""
import json
import os
import re
import struct
import zlib

_BUNDLE_VER_RE = re.compile(r"^[vV]?(\d+\.\d+(?:[.\-_][0-9A-Za-z]+)*[A-Za-z]?)$")
_INLINE_VER_RE = re.compile(r"(?:ver\.?|version|v)\s*(\d+\.\d+(?:\.\d+)?[a-zA-Z]?)", re.I)
_ENGINE_EXE_VER_RE = re.compile(
    r"^(?:(?:20\d\d|6000)\.\d+\.\d+|\d+\.\d+(?:\.\d+)*\.(?:stable|beta|alpha|rc|dev)\.(?:official|mono|custom))",
    re.I,
)
_ENGINE_PRODUCT_NAME_RE = re.compile(r"\b(?:nw\.js|nwjs|electron|godot\s*engine|unity\s*player|chromium)\b", re.I)


def _lz4_decompress_block(src: bytes, uncompressed_size: int) -> bytes:
    """纯 Python 解压标准 LZ4 原始数据块（用于读取 UnityFS data.unity3d 头部元数据块）。"""
    if uncompressed_size <= 0:
        return b""
    out = bytearray()
    i, n = 0, len(src)
    while i < n and len(out) < uncompressed_size:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while i < n:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        out.extend(src[i : i + lit_len])
        i += lit_len
        if i >= n or len(out) >= uncompressed_size:
            break
        if i + 2 > n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset <= 0 or offset > len(out):
            break
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while i < n:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        for j in range(match_len):
            out.append(out[start + j])
    return bytes(out[:uncompressed_size])


def _read_unity_playersettings_chunk(data_dir: str) -> bytes:
    for gname in ("globalgamemanagers", "mainData"):
        gp = os.path.join(data_dir, gname)
        if os.path.isfile(gp):
            try:
                with open(gp, "rb") as f:
                    return f.read(65536)
            except OSError:
                pass

    du = os.path.join(data_dir, "data.unity3d")
    if not os.path.isfile(du):
        return b""
    try:
        with open(du, "rb") as f:
            buf = f.read(262144)
        if not buf.startswith(b"UnityFS\x00"):
            return b""

        def skip_cstr(b: bytes, p: int) -> int:
            return b.index(b"\x00", p) + 1

        pos = 8
        fmt_ver = struct.unpack_from(">I", buf, pos)[0]
        pos += 4
        pos = skip_cstr(buf, pos)
        pos = skip_cstr(buf, pos)
        _, c_info_sz, u_info_sz, flags = struct.unpack_from(">qIII", buf, pos)
        pos += 20
        if fmt_ver >= 7:
            pos = (pos + 15) & ~15
        if flags & 0x80 or pos + c_info_sz > len(buf) or u_info_sz > 1024 * 1024:
            return b""
        c_info = buf[pos : pos + c_info_sz]
        pos += c_info_sz
        if flags & 0x200:
            pos = (pos + 15) & ~15
        comp = flags & 0x3F
        info = _lz4_decompress_block(c_info, u_info_sz) if comp in (2, 3) else c_info
        if len(info) < 30:
            return b""
        blk_cnt = struct.unpack_from(">I", info, 16)[0]
        out = bytearray()
        cur = pos
        for bi in range(min(3, blk_cnt)):
            off = 20 + bi * 10
            if off + 10 > len(info):
                break
            u_sz, c_sz, bf = struct.unpack_from(">IIH", info, off)
            if cur + c_sz > len(buf) or u_sz > 512 * 1024:
                break
            chunk = buf[cur : cur + c_sz]
            cur += c_sz
            bcomp = bf & 0x3F
            out.extend(_lz4_decompress_block(chunk, u_sz) if bcomp in (2, 3) else chunk)
            if len(out) >= 49152:
                break
        return bytes(out)
    except Exception:
        return b""


def extract_unity_bundle_version(data_dir: str) -> str:
    """从 Unity *_Data 目录提取 PlayerSettings.bundleVersion（即 Application.version，如 '1.1.0' 或 '1.0.5b'）。"""
    raw = _read_unity_playersettings_chunk(data_dir)
    if not raw:
        return ""
    idx = raw.find(b"public.app-category.")
    if idx == -1:
        return ""
    window = raw[idx : idx + 440]
    best_group: list[str] = []
    pos = 0
    limit = len(window) - 8
    while pos <= limit:
        slen = struct.unpack_from("<I", window, pos)[0]
        if 2 <= slen <= 24 and pos + 4 + slen <= len(window):
            sb = window[pos + 4 : pos + 4 + slen]
            if all(32 <= b <= 126 for b in sb):
                m = _BUNDLE_VER_RE.match(sb.decode("ascii"))
                if m:
                    grp = [m.group(1)]
                    cur = pos + 4 + ((slen + 3) & ~3)
                    while cur <= limit:
                        nlen = struct.unpack_from("<I", window, cur)[0]
                        if 1 <= nlen <= 24 and cur + 4 + nlen <= len(window):
                            nb = window[cur + 4 : cur + 4 + nlen]
                            if all(32 <= b <= 126 for b in nb):
                                nm = _BUNDLE_VER_RE.match(nb.decode("ascii"))
                                if nm:
                                    grp.append(nm.group(1))
                                    cur = cur + 4 + ((nlen + 3) & ~3)
                                    continue
                        break
                    if len(grp) >= len(best_group):
                        best_group = grp
                    pos = cur
                    continue
        pos += 1
    return best_group[-1] if best_group else ""


def _extract_renpy_rpyc_version(rpyc_path: str) -> str:
    try:
        with open(rpyc_path, "rb") as f:
            raw = f.read(131072)
        z_idx = raw.find(b"\x78\x9c")
        if z_idx == -1:
            z_idx = raw.find(b"\x78\xda")
        if z_idx == -1:
            return ""
        dec = zlib.decompress(raw[z_idx:])
        m = re.search(rb"config\.version.{1,80}?(\d+\.\d+(?:[.\-_][0-9A-Za-z]+)*)", dec, re.S)
        return m.group(1).decode("ascii", "ignore") if m else ""
    except Exception:
        return ""


def _extract_pe_product_version(exe_path: str) -> str:
    if not exe_path or not os.path.isfile(exe_path):
        return ""
    try:
        with open(exe_path, "rb") as f:
            # VS_VERSION_INFO 位于 PE 尾部 .rsrc 节，只读末尾 512KB 即可极速定位
            sz = os.path.getsize(exe_path)
            if sz > 524288:
                f.seek(sz - 524288)
            buf = f.read(524288)
        pat = "ProductVersion".encode("utf-16le") + b"\x00\x00"
        idx = buf.find(pat)
        if idx == -1:
            return ""
        # 检查同一 VS_VERSION_INFO 块内的 ProductName / FileDescription，拦截 NW.js / Electron / Godot / Unity 外壳版本号
        ctx_start = max(0, idx - 512)
        ctx_end = min(len(buf), idx + 512)
        ctx_txt = buf[ctx_start:ctx_end].decode("utf-16le", "ignore")
        if _ENGINE_PRODUCT_NAME_RE.search(ctx_txt):
            return ""
        chunk = buf[idx : idx + 140].decode("utf-16le", "ignore")
        parts = [p.strip() for p in chunk.split("\x00") if p.strip()]
        if len(parts) < 2:
            return ""
        cand = parts[1].split()[0].strip()
        if _ENGINE_EXE_VER_RE.match(cand) or cand in ("0.0.0.0", "1.0.0.0", "1.0.0", "0.1.0.0"):
            return ""
        m = _BUNDLE_VER_RE.match(cand)
        return m.group(1) if m else ""
    except OSError:
        return ""


def detect_binary_game_version(game_dir: str, engine: str = "", main_exe: str = "") -> str:
    """从游戏编译产物或引擎配置中提取真实作品版本号（不含前导 v）。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    if eng == "unity":
        _unity_placeholders = frozenset({"0.0", "0.0.0", "0.0.1", "0.1", "0.1.0", "1.0", "1.0.0"})
        try:
            for fn in os.listdir(norm_dir):
                if fn.lower().endswith("_data"):
                    ddir = os.path.join(norm_dir, fn)
                    if os.path.isdir(ddir):
                        ver = extract_unity_bundle_version(ddir)
                        if ver and ver.strip().lstrip("vV") not in _unity_placeholders:
                            return ver
        except OSError:
            pass

    elif eng == "renpy":
        gdir = os.path.join(norm_dir, "game")
        opt_rpy = os.path.join(gdir, "options.rpy")
        if os.path.isfile(opt_rpy):
            try:
                with open(opt_rpy, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read(24576)
                m = re.search(r'config\.version\s*=\s*["\']([^"\']+)["\']', txt)
                if m:
                    return m.group(1).strip().lstrip("vV")
            except OSError:
                pass
        opt_rpyc = os.path.join(gdir, "options.rpyc")
        if os.path.isfile(opt_rpyc):
            v = _extract_renpy_rpyc_version(opt_rpyc)
            if v:
                return v

    elif eng.startswith("rpgmaker") or eng == "tyrano":
        for pj in (os.path.join(norm_dir, "package.json"), os.path.join(norm_dir, "www", "package.json")):
            if os.path.isfile(pj):
                try:
                    with open(pj, "r", encoding="utf-8-sig", errors="ignore") as f:
                        v = str((json.load(f) or {}).get("version") or "").strip().lstrip("vV")
                    if v and v not in ("0.0.0", "1.0.0"):
                        return v
                except Exception:
                    pass
                break
        for sys_rel in (os.path.join("www", "data", "System.json"), os.path.join("data", "System.json")):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        gt = str((json.load(f) or {}).get("gameTitle") or "")
                    m = _INLINE_VER_RE.search(gt)
                    if m:
                        return m.group(1)
                except Exception:
                    pass
                break

    if main_exe:
        return _extract_pe_product_version(main_exe)
    return ""
