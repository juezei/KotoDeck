"""Engine-specific save directory probes (Ren'Py / Unity / Godot / Tyrano / Unreal)."""
import os
import re
import struct
import zlib
from fnmatch import fnmatchcase


def _renpy_save_directory_name(game_dir):
    opt = os.path.join(game_dir, "game", "options.rpy")
    if os.path.isfile(opt):
        try:
            with open(opt, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
            m = re.search(r'config\.save_directory\s*=\s*["\']([^"\']+)["\']', txt)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    # 无明文 options.rpy 时，直接从编译后的 options.rpyc 字节码提取 <Name>-<timestamp>
    optc = os.path.join(game_dir, "game", "options.rpyc")
    if os.path.isfile(optc):
        try:
            with open(optc, "rb") as f:
                raw = f.read()
            chunks = [raw]
            for sig in (b"\x78\x9c", b"\x78\xda", b"\x78\x01"):
                idx = raw.find(sig)
                while idx != -1:
                    try:
                        chunks.append(zlib.decompress(raw[idx:]))
                    except Exception:
                        pass
                    idx = raw.find(sig, idx + 2)
            for blob in chunks:
                m = re.search(rb"([A-Za-z][A-Za-z0-9_ .-]{1,48}-\d{8,12})", blob)
                if m:
                    return m.group(1).decode("utf-8", "ignore").strip()
        except OSError:
            pass
    return ""


def _unity_app_info(game_dir):
    try:
        for fn in os.listdir(game_dir):
            if fn.endswith("_Data") and os.path.isdir(os.path.join(game_dir, fn)):
                info = os.path.join(game_dir, fn, "app.info")
                if os.path.isfile(info):
                    with open(info, "r", encoding="utf-8", errors="ignore") as f:
                        lines = [x.strip() for x in f.read().splitlines() if x.strip()]
                    if len(lines) >= 2:
                        return lines[0], lines[1]
    except OSError:
        pass
    return "", ""


def _parse_godot_config_name(raw, is_binary=False):
    if not is_binary:
        m = re.search(r'^\s*config/name\s*=\s*"([^"]+)"', raw.decode("utf-8", errors="ignore"), re.MULTILINE)
        return m.group(1).strip() if m else ""
    if len(raw) < 8 or raw[:4] != b"ECFG":
        return ""
    count = struct.unpack_from("<I", raw, 4)[0]
    pos = 8
    for _ in range(min(count, 2048)):
        if pos + 4 > len(raw):
            break
        klen = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        if pos + klen + 4 > len(raw):
            break
        key = raw[pos:pos + klen].decode("utf-8", errors="ignore")
        pos += klen
        vlen = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        if pos + vlen > len(raw):
            break
        if key == "application/config/name" and vlen >= 8:
            vtype, slen = struct.unpack_from("<II", raw, pos)
            if vtype == 4 and 8 + slen <= vlen:
                return raw[pos + 8:pos + 8 + slen].decode("utf-8", errors="ignore").strip()
        pos += vlen
    return ""


def _godot_name_from_pck(path):
    try:
        with open(path, "rb") as f:
            if f.read(4) == b"GDPC":
                pck_start = 0
            else:
                f.seek(0, os.SEEK_END)
                total = f.tell()
                if total < 16:
                    return ""
                f.seek(total - 12)
                tail_size, tail_magic = struct.unpack("<Q4s", f.read(12))
                if tail_magic != b"GDPC" or tail_size < 16 or tail_size + 12 > total:
                    return ""
                pck_start = total - tail_size - 12
                f.seek(pck_start)
                if f.read(4) != b"GDPC":
                    return ""
            f.seek(pck_start + 4)
            ver = struct.unpack("<I", f.read(4))[0]
            f.seek(12, os.SEEK_CUR)
            if ver >= 2:
                flags, fbase = struct.unpack("<IQ", f.read(12))
                if flags & 1:
                    return ""
                if ver >= 3:
                    dir_off = struct.unpack("<Q", f.read(8))[0]
                    fbase += pck_start
                    f.seek(pck_start + dir_off)
                else:
                    if flags & 2:
                        fbase += pck_start
                    f.seek(64, os.SEEK_CUR)
            else:
                fbase = 0
                f.seek(64, os.SEEK_CUR)
            fcnt = struct.unpack("<I", f.read(4))[0]
            for _ in range(min(fcnt, 50000)):
                plen = struct.unpack("<I", f.read(4))[0]
                rel = f.read(plen).rstrip(b"\x00").decode("utf-8", errors="ignore").lower()
                off, sz = struct.unpack("<QQ", f.read(16))
                f.seek(16, os.SEEK_CUR)
                eflags = struct.unpack("<I", f.read(4))[0] if ver >= 2 else 0
                if (rel.endswith("/project.binary") or rel in ("project.binary", "res://project.binary")
                        or rel.endswith("/project.godot") or rel in ("project.godot", "res://project.godot")):
                    if (eflags & 1) or sz > 512 * 1024:
                        continue
                    f.seek(fbase + off)
                    got = _parse_godot_config_name(f.read(sz), is_binary=rel.endswith(".binary"))
                    if got:
                        return got
    except Exception:
        pass
    return ""


def _godot_project_name(game_dir):
    proj_file = os.path.join(game_dir, "project.godot")
    if os.path.isfile(proj_file):
        try:
            with open(proj_file, "rb") as f:
                got = _parse_godot_config_name(f.read(), is_binary=False)
            if got:
                return got
        except OSError:
            pass
    try:
        entries = sorted(os.listdir(game_dir))
    except OSError:
        return ""
    for ext in (".pck", ".exe"):
        for fn in entries:
            if fn.lower().endswith(ext):
                fp = os.path.join(game_dir, fn)
                if os.path.isfile(fp):
                    got = _godot_name_from_pck(fp)
                    if got:
                        return got
    return ""


ROOT_SAVE_PATTERNS = {
    "tyrano": ("*.sav",),
    "rpgmaker_rgss": ("Save*.rvdata2", "Save*.rvdata", "Save*.rxdata"),
}


def is_root_save(name, engine):
    if "/" in name or "\\" in name or ":" in name:
        return False
    return any(fnmatchcase(name.lower(), pattern.lower()) for pattern in ROOT_SAVE_PATTERNS.get(engine, ()))


def root_save_files(path, engine):
    """Only regular top-level slots belong to a game-root snapshot."""
    with os.scandir(path) as entries:
        return {
            entry.name: entry.path for entry in entries
            if is_root_save(entry.name, engine) and entry.is_file(follow_symlinks=False)
        }


def root_save_stats(path, engine):
    if not path or not os.path.isdir(path):
        return 0, 0, 0.0
    try:
        stats = [os.stat(p) for p in root_save_files(path, engine).values()]
    except OSError:
        return 0, 0, 0.0
    return len(stats), sum(st.st_size for st in stats), max((st.st_mtime for st in stats), default=0.0)


def _tyrano_root_sav_stats(game_dir):
    return root_save_stats(game_dir, "tyrano")


def _looks_like_unreal(game_dir):
    if not game_dir or not os.path.isdir(game_dir):
        return False
    if os.path.isdir(os.path.join(game_dir, "Engine")):
        return True
    try:
        for fn in os.listdir(game_dir):
            sub = os.path.join(game_dir, fn)
            if os.path.isdir(sub) and (
                os.path.isdir(os.path.join(sub, "Content", "Paks"))
                or os.path.isdir(os.path.join(sub, "Binaries", "Win64"))
            ):
                return True
    except OSError:
        pass
    return False


def _unreal_subproject_names(game_dir):
    """提取 Unreal 子项目目录名（如 <Proj>/Content/Paks 或 <Proj>/Binaries/Win64 的 Proj）。"""
    names = []
    skip = {"engine", "binaries", "content", "saved", "plugins", "config", "_commonredist"}
    try:
        for fn in sorted(os.listdir(game_dir)):
            if fn.lower() in skip:
                continue
            sub = os.path.join(game_dir, fn)
            if os.path.isdir(sub) and (
                os.path.isdir(os.path.join(sub, "Content", "Paks"))
                or os.path.isdir(os.path.join(sub, "Binaries", "Win64"))
                or os.path.isdir(os.path.join(sub, "Binaries", "Win32"))
            ):
                names.append(fn)
    except OSError:
        pass
    return names


def _exe_basenames(game_dir):
    """提取游戏根目录下的主程序 .exe 基名，用于 Godot/Unreal 中文目录名兜底匹配。"""
    skip_prefix = ("unitycrashhandler", "unins", "crashreport", "ue4prereq", "dxsetup", "vc_redist")
    names = []
    try:
        for fn in sorted(os.listdir(game_dir)):
            low = fn.lower()
            if not low.endswith(".exe") or low.startswith(skip_prefix):
                continue
            if os.path.isfile(os.path.join(game_dir, fn)):
                names.append(os.path.splitext(fn)[0])
    except OSError:
        pass
    return names
