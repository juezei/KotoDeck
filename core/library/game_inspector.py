"""代码级游戏特征探测器：
1. 自动探测游戏是否自带官方中文 / 已内嵌汉化语言包；
2. 从 PE 编译头 (COFF TimeDateStamp)、Unity/Ren'Py/RPGM 内部元数据提取真实构建时间与版本特征，区分同名多版本目录。
"""
import datetime
import json
import os
import re
import struct

from core.library.chinese_detector import (
    detect_bundled_chinese as detect_bundled_chinese,
    extract_local_chinese_title as extract_local_chinese_title,
    is_confirmed_local_chinese_title as is_confirmed_local_chinese_title,
    is_container_or_noise_dir_name as is_container_or_noise_dir_name,
    is_likely_japanese_title as is_likely_japanese_title,
    is_polluted_dir_title as is_polluted_dir_title,
    is_real_chinese_title as is_real_chinese_title,
)
from core.library.name_parser import parse_release_name
from core.library.version_detector import detect_binary_game_version

def read_pe_compile_timestamp(pe_path: str) -> int:
    """读取 Windows PE (.exe / .dll) COFF 头中的真实编译时间戳（不受复制/解压时间影响）。"""
    if not pe_path or not os.path.isfile(pe_path):
        return 0
    try:
        with open(pe_path, "rb") as f:
            hdr = f.read(1024)
        if len(hdr) < 0x80 or hdr[:2] != b"MZ":
            return 0
        pe_off = struct.unpack_from("<I", hdr, 0x3C)[0]
        if pe_off + 12 > len(hdr) or hdr[pe_off:pe_off + 4] != b"PE\x00\x00":
            return 0
        ts = struct.unpack_from("<I", hdr, pe_off + 8)[0]
        # 过滤无效时间戳或确定性构建伪随机时间戳（合理区间：2005-01-01 ~ 当前时间 + 30天）
        min_ts = 1104537600
        max_ts = int(datetime.datetime.now().timestamp()) + 86400 * 30
        if min_ts <= ts <= max_ts:
            return ts
    except OSError:
        pass
    return 0


def _find_main_exe(gdir: str) -> str:
    from core.library.import_hygiene import find_best_game_exe
    return find_best_game_exe(gdir)


_INSTALL_INSPECT_CACHE: dict[tuple[str, str], tuple[tuple, dict]] = {}
_INSTALL_INSPECT_CACHE_MAX = 64


def _stat_sig(path: str) -> tuple[int, int]:
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def _install_cache_sig(norm_dir: str, eng: str, main_exe: str) -> tuple:
    parts: list[tuple[int, int]] = [_stat_sig(norm_dir), _stat_sig(main_exe) if main_exe else (0, 0)]
    if eng == "unity":
        parts.append(_stat_sig(os.path.join(norm_dir, "GameAssembly.dll")))
        try:
            for fn in os.listdir(norm_dir):
                if fn.lower().endswith("_data"):
                    dd = os.path.join(norm_dir, fn)
                    parts.extend([_stat_sig(os.path.join(dd, "globalgamemanagers")), _stat_sig(os.path.join(dd, "data.unity3d"))])
                    break
        except OSError:
            pass
    elif eng == "renpy":
        gdir = os.path.join(norm_dir, "game")
        parts.extend([_stat_sig(gdir), _stat_sig(os.path.join(gdir, "options.rpy")), _stat_sig(os.path.join(gdir, "options.rpyc"))])
    elif eng.startswith("rpgmaker") or eng == "tyrano":
        parts.extend([_stat_sig(os.path.join(norm_dir, "package.json")), _stat_sig(os.path.join(norm_dir, "www", "data", "System.json")), _stat_sig(os.path.join(norm_dir, "data", "System.json"))])
    return tuple(parts)


def inspect_installation_details(game_dir: str, engine: str = "") -> dict:
    """从代码/二进制与上级目录提取版本标识、真实编译日期与技术指纹。"""
    res = {"detected_version": "", "build_ts": 0, "build_date": "", "tech_badge": ""}
    if not game_dir or not os.path.isdir(game_dir):
        return res
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()
    main_exe = _find_main_exe(norm_dir)
    cache_key = (os.path.normcase(norm_dir), eng)
    sig = _install_cache_sig(norm_dir, eng, main_exe)
    cached = _INSTALL_INSPECT_CACHE.get(cache_key)
    if cached and cached[0] == sig:
        return dict(cached[1])

    # 1. 从自身与向上 2 层父目录名提取版本号（解决内层目录统一叫 GameName 的问题）
    cur = norm_dir
    for _ in range(3):
        bname = os.path.basename(cur.rstrip("\\/"))
        if not bname:
            break
        parsed = parse_release_name(bname)
        if parsed.get("version"):
            res["detected_version"] = str(parsed["version"])
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent

    badges: list[str] = []
    bin_ver = detect_binary_game_version(norm_dir, eng, main_exe=main_exe)
    if bin_ver:
        res["detected_version"] = bin_ver

    # 2. 按引擎读取代码编译时间戳与体积指纹
    if eng == "unity":
        ga = os.path.join(norm_dir, "GameAssembly.dll")
        if os.path.isfile(ga):
            ts = read_pe_compile_timestamp(ga)
            if ts:
                res["build_ts"] = ts
            mb = os.path.getsize(ga) / (1024 * 1024)
            badges.append(f"IL2CPP {mb:.1f}MB")
        try:
            for fn in os.listdir(norm_dir):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(norm_dir, fn)):
                    ddir = os.path.join(norm_dir, fn)
                    managed_dll = os.path.join(ddir, "Managed", "Assembly-CSharp.dll")
                    if not res["build_ts"] and os.path.isfile(managed_dll):
                        res["build_ts"] = read_pe_compile_timestamp(managed_dll)
                    for ufile in ("globalgamemanagers", "data.unity3d"):
                        up = os.path.join(ddir, ufile)
                        if os.path.isfile(up):
                            with open(up, "rb") as f:
                                raw = f.read(512)
                            m = re.search(rb"((?:20\d\d|6000)\.\d+\.\d+[a-z]\d+)", raw)
                            if m:
                                badges.insert(0, f"Unity {m.group(1).decode('ascii')}")
                                break
                    break
        except OSError:
            pass
        if os.path.isdir(os.path.join(norm_dir, "BepInEx")):
            badges.append("含BepInEx")

    elif eng == "renpy":
        gdir = os.path.join(norm_dir, "game")
        if os.path.isdir(gdir):
            rpa_size = 0
            latest_mtime = 0
            try:
                for fn in os.listdir(gdir):
                    fp = os.path.join(gdir, fn)
                    if os.path.isfile(fp) and fn.lower().endswith((".rpa", ".rpyc", ".rpy")):
                        if fn.lower().startswith("00_nexttrans"):
                            continue
                        latest_mtime = max(latest_mtime, int(os.path.getmtime(fp)))
                        if fn.lower().endswith(".rpa"):
                            rpa_size += os.path.getsize(fp)
            except OSError:
                pass
            if latest_mtime:
                res["build_ts"] = latest_mtime
            if rpa_size > 0:
                badges.append(f"RPA {rpa_size / (1024 * 1024):.0f}MB")

    elif eng.startswith("rpgmaker"):
        for sys_rel in (os.path.join("www", "data", "System.json"), os.path.join("data", "System.json")):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    res["build_ts"] = int(os.path.getmtime(sp))
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        data = json.load(f)
                    vid = data.get("versionId")
                    if vid is not None:
                        badges.append(f"versionId:{vid}")
                except Exception:
                    pass
                break

    # 3. 通用兜底：读取主 .exe 编译时间戳或修改时间
    if not res["build_ts"] and main_exe:
        res["build_ts"] = read_pe_compile_timestamp(main_exe) or int(os.path.getmtime(main_exe))

    if res["build_ts"] > 0:
        res["build_date"] = datetime.datetime.fromtimestamp(res["build_ts"]).strftime("%Y-%m-%d")
    res["tech_badge"] = " · ".join(badges)
    if len(_INSTALL_INSPECT_CACHE) >= _INSTALL_INSPECT_CACHE_MAX:
        _INSTALL_INSPECT_CACHE.pop(next(iter(_INSTALL_INSPECT_CACHE)), None)
    _INSTALL_INSPECT_CACHE[cache_key] = (sig, dict(res))
    return res


def disambiguate_installations(installations: list[dict], default_engine: str = "") -> list[dict]:
    """为同一作品的多个安装目录补充代码级版本差异、编译日期、上级来源目录提示与最新构建标记。"""
    if not installations:
        return []
    enriched = [dict(x) for x in installations]
    split_paths: list[list[str]] = []

    for item in enriched:
        gdir = item.get("game_dir") or ""
        eng = item.get("engine") or default_engine
        if gdir and os.path.isdir(gdir):
            info = inspect_installation_details(gdir, eng)
            if not item.get("version") and info["detected_version"]:
                item["version"] = info["detected_version"]
            item["build_ts"] = info["build_ts"]
            item["build_date"] = info["build_date"]
            item["tech_badge"] = info["tech_badge"]
            item["dir_exists"] = True
        else:
            item.setdefault("build_ts", 0)
            item.setdefault("build_date", "")
            item.setdefault("tech_badge", "")
            item["dir_exists"] = False

        norm = os.path.abspath(gdir) if gdir else ""
        parts = [p for p in re.split(r"[\\/]+", norm) if p and not p.endswith(":")]
        split_paths.append(parts)

    # 当存在多个目录时，自动找出能区分它们的上级文件夹名称（例如 Telegram Desktop vs Mygame/ending）
    if len(enriched) > 1:
        for idx, parts in enumerate(split_paths):
            other_sets = [set(p.lower() for p in sp) for j, sp in enumerate(split_paths) if j != idx]
            unique_segs = [
                seg for seg in parts[:-1]
                if not all(seg.lower() in oset for oset in other_sets)
            ]
            if not unique_segs and len(parts) >= 2:
                unique_segs = [parts[-2]]
            item = enriched[idx]
            item["source_hint"] = "/".join(unique_segs[:2]) if unique_segs else ""
    else:
        enriched[0]["source_hint"] = ""

    # 标记真实编译时间最新的构建（至少有两个不同 build_ts 时才有意义）
    valid_ts = [int(x.get("build_ts") or 0) for x in enriched if int(x.get("build_ts") or 0) > 0]
    max_ts = max(valid_ts) if len(set(valid_ts)) >= 2 else 0
    for item in enriched:
        item["is_newest_build"] = bool(max_ts and int(item.get("build_ts") or 0) == max_ts)

    return enriched
