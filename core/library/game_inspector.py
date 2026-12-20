"""代码级游戏特征探测器：
1. 自动探测游戏是否自带官方中文 / 已内嵌汉化语言包；
2. 从 PE 编译头 (COFF TimeDateStamp)、Unity/Ren'Py/RPGM 内部元数据提取真实构建时间与版本特征，区分同名多版本目录。
"""
import datetime
import json
import os
import re
import struct

from core.library.name_parser import parse_release_name
from core.library.version_detector import detect_binary_game_version

_ZH_DIR_RE = re.compile(
    r"(?:官中|官方中文|简体|繁体|中文版|汉化|漢化|精翻|巴比伦|冷狐|桃子|schinese|tchinese|zh[-_]?(?:cn|hans|hant|tw)|chinese)",
    re.I,
)
_ZH_ASSET_RE = re.compile(
    r"(?:chinese\s*\((?:simplified|traditional)\)|zh[-_](?:hans|hant|cn|tw)|(?:^|[^a-z])(?:schinese|tchinese)(?:$|[^a-z]))",
    re.I,
)
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
_TITLE_NOISE_TAG_RE = re.compile(
    r"[\[(（【][^\]\)）】]*(?:官中|中文|汉化|漢化|中英|中日|多语|精翻|机翻|步兵|无修|無修|dl|pc|win|steam|ver\.?\s*\d|v\s*\d|rj\d+|vj\d+|bj\d+|巴比伦|冷狐|桃子)[^\]\)）】]*[\])）】]",
    re.I,
)
# 日文汉字中极少高频成串出现、而在中文句子里高频出现的纯中文特征虚词/代词
_ZH_EXCLUSIVE_CHARS = set("的了是在我你他她们这那不吗呢吧着过说看把给让很还就都也要会没被从向跟对")
_SKIP_MEDIA_EXTS = (".bank", ".ogg", ".wav", ".mp3", ".mp4", ".webm", ".acb", ".awb", ".m4a")


def is_real_chinese_title(text: str) -> bool:
    """判断标题是否为真正的中文标题（剔除【中英日韩】/[官中]等标签后仍须包含汉字，且不含日文平假名/片假名）。"""
    s = _TITLE_NOISE_TAG_RE.sub(" ", str(text or "")).strip()
    if not s or _KANA_RE.search(s):
        return False
    return bool(_HANZI_RE.search(s))


def _has_simplified_only_hanzi(text: str) -> bool:
    """检测是否包含日文 Shift-JIS (cp932) 字库无法编码的简体中文专有汉字。"""
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            try:
                ch.encode("cp932")
            except UnicodeEncodeError:
                return True
    return False


def extract_local_chinese_title(game_dir: str, engine: str = "") -> str:
    """从游戏内部配置（System.json / options.rpy）或目录名提取现成的中文游戏标题。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    # 1. RPG Maker MV/MZ System.json gameTitle
    if eng.startswith("rpgmaker") or not eng:
        for sys_rel in (
            os.path.join("www", "data", "System.json"),
            os.path.join("data", "System.json"),
            os.path.join("resources", "app", "src", "data", "System.json"),
            os.path.join("resources", "app", "www", "data", "System.json"),
        ):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        raw_sys = f.read(65536)
                    gt = str((json.loads(raw_sys) or {}).get("gameTitle") or "").strip()
                    gt_clean = str(parse_release_name(gt).get("canonical_name") or gt).strip()
                    if is_real_chinese_title(gt_clean):
                        is_zh_sys = (
                            _has_simplified_only_hanzi(gt_clean)
                            or _looks_like_chinese_text(raw_sys, min_zh_markers=2)
                            or not _KANA_RE.search(raw_sys)
                        )
                        if is_zh_sys:
                            return gt_clean
                except Exception:
                    pass

    # 2. Ren'Py tl/schinese 或 options.rpy 中的 config.name
    if eng == "renpy" or not eng:
        cands = [
            os.path.join(norm_dir, "game", "tl", "schinese", "options.rpy"),
            os.path.join(norm_dir, "game", "tl", "chinese", "options.rpy"),
            os.path.join(norm_dir, "game", "options.rpy"),
        ]
        for op in cands:
            if os.path.isfile(op):
                try:
                    with open(op, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read(16384)
                    for m in re.finditer(r'(?:config\.name\s*=\s*(?:_\()?|new\s+)["\']([^"\']{2,60})["\']', txt):
                        val = m.group(1).strip()
                        val_clean = str(parse_release_name(val).get("canonical_name") or val).strip()
                        if is_real_chinese_title(val_clean) and ("tl" in op or _has_simplified_only_hanzi(val_clean) or _looks_like_chinese_text(txt, 2)):
                            return val_clean
                except OSError:
                    pass

    # 3. 当前目录或父目录名本身已是干净的中文译名（无日文假名，且含简体特征或明确中文标识）
    for folder in (os.path.basename(norm_dir), os.path.basename(os.path.dirname(norm_dir))):
        if not folder or folder.lower() in ("games", "mygame", "game", "desktop", "downloads", "ending"):
            continue
        has_zh_tag = bool(_ZH_DIR_RE.search(folder))
        cleaned = _TITLE_NOISE_TAG_RE.sub(" ", folder)
        parsed = parse_release_name(cleaned).get("canonical_name") or cleaned
        parsed = re.sub(r"\s+", " ", parsed).strip(" -_/")
        if is_real_chinese_title(parsed) and (has_zh_tag or _has_simplified_only_hanzi(parsed) or _looks_like_chinese_text(parsed, 1)):
            return parsed

    return ""


def _looks_like_chinese_text(text: str, min_zh_markers: int = 4) -> bool:
    if not text:
        return False
    kana_cnt = len(_KANA_RE.findall(text))
    zh_marker_cnt = sum(1 for ch in text if ch in _ZH_EXCLUSIVE_CHARS)
    if kana_cnt > max(2, zh_marker_cnt // 2):
        return False
    return zh_marker_cnt >= min_zh_markers


def detect_bundled_chinese(game_dir: str, engine: str = "") -> dict:
    """静态检测游戏目录是否自带官方中文或已内嵌中文语言包（只读零写入）。"""
    if not game_dir or not os.path.isdir(game_dir):
        return {"has_chinese": False, "reason": ""}
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    # 1. 检查当前目录及向上 1 层父目录名中的明确中文版标识
    cur_name = os.path.basename(norm_dir)
    parent_name = os.path.basename(os.path.dirname(norm_dir))
    for folder_name in (cur_name, parent_name):
        m = _ZH_DIR_RE.search(folder_name or "")
        if m:
            return {"has_chinese": True, "reason": f"目录名称含中文标识（{m.group(0)}）"}

    # 2. 检查常见 Steam 模拟器语言配置
    for ini_rel in (
        "steam_emu.ini",
        os.path.join("steam_settings", "force_language.txt"),
        os.path.join("Engine", "Binaries", "ThirdParty", "Steamworks", "Steamv153", "Win64", "steam_emu.ini"),
    ):
        p = os.path.join(norm_dir, ini_rel)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read(4096)
                if re.search(r"(?:Language\s*=\s*|(?:^|\s))(?:schinese|tchinese|chinese)\b", txt, re.I):
                    return {"has_chinese": True, "reason": "游戏启动配置默认启用中文（schinese）"}
            except OSError:
                pass

    # 3. 按引擎深度探测内部语言包与代码
    if eng == "unity" or not eng:
        try:
            for fn in os.listdir(norm_dir):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(norm_dir, fn)):
                    sa = os.path.join(norm_dir, fn, "StreamingAssets")
                    if os.path.isdir(sa):
                        checked = 0
                        for root, dirs, files in os.walk(sa):
                            for entry in (*dirs, *files):
                                checked += 1
                                if str(entry).lower().endswith(_SKIP_MEDIA_EXTS):
                                    continue
                                if _ZH_ASSET_RE.search(entry):
                                    return {"has_chinese": True, "reason": f"内置官方中文语言包（{entry}）"}
                                if checked > 600:
                                    break
                            if checked > 600:
                                break
        except OSError:
            pass
        # 检查非 KotoDeck 生成的现成 BepInEx/AutoTranslator 中文翻译库：
        # 这类文件（尤其是 _AutoGeneratedTranslations.txt）属于第三方机翻或民间外挂补丁，
        # 不是官方中文，不能把项目切进 official_zh 极简模式而锁死翻译/校对工作台。
        for tr_root in (
            os.path.join(norm_dir, "BepInEx", "Translation"),
            os.path.join(norm_dir, "AutoTranslator", "Translation"),
        ):
            if os.path.isdir(tr_root):
                for lang_dir in ("zh", "zh-CN", "zh-Hans", "chs"):
                    tp = os.path.join(tr_root, lang_dir, "Text")
                    if os.path.isdir(tp):
                        try:
                            other_txts = [
                                x for x in os.listdir(tp)
                                if x.lower().endswith(".txt") and x.lower() != "nexttrans.txt"
                                and os.path.getsize(os.path.join(tp, x)) > 256
                            ]
                            if other_txts:
                                return {
                                    "has_chinese": False,
                                    "third_party_patch": True,
                                    "kind": "third_party",
                                    "reason": f"检测到第三方机翻/汉化词库（{other_txts[0]}），保留完整工作台",
                                }
                        except OSError:
                            pass

    if eng == "renpy":
        tl_root = os.path.join(norm_dir, "game", "tl")
        if os.path.isdir(tl_root):
            for sub in ("chinese", "schinese", "tchinese", "zh", "chs"):
                sp = os.path.join(tl_root, sub)
                if os.path.isdir(sp):
                    for root, _, files in os.walk(sp):
                        real_tl = [
                            f for f in files
                            if f.lower().endswith((".rpy", ".rpyc")) and not f.lower().startswith("00_nexttrans")
                        ]
                        if real_tl:
                            return {"has_chinese": True, "reason": f"内置 Ren'Py 中文语言目录（tl/{sub}）"}
        gdir = os.path.join(norm_dir, "game")
        if os.path.isdir(gdir):
            try:
                for fn in sorted(os.listdir(gdir)):
                    if fn.lower().endswith(".rpy") and not fn.lower().startswith("00_nexttrans"):
                        with open(os.path.join(gdir, fn), "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return {"has_chinese": True, "reason": f"脚本正文已为中文（{fn}）"}
                        break
            except OSError:
                pass

    if eng.startswith("rpgmaker"):
        for sys_rel in (os.path.join("www", "data", "System.json"), os.path.join("data", "System.json")):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        data = json.load(f)
                    blob = json.dumps(
                        {"t": data.get("gameTitle", ""), "m": (data.get("terms") or {}).get("messages", {})},
                        ensure_ascii=False,
                    )
                    if _looks_like_chinese_text(blob, min_zh_markers=4):
                        return {"has_chinese": True, "reason": "System.json 界面与系统消息已为中文"}
                except Exception:
                    pass

    if eng == "tyrano":
        sc_dir = os.path.join(norm_dir, "data", "scenario")
        if os.path.isdir(sc_dir):
            try:
                for fn in ("first.ks", "scene1.ks", *sorted(os.listdir(sc_dir))[:3]):
                    fp = os.path.join(sc_dir, fn)
                    if os.path.isfile(fp) and fn.lower().endswith(".ks"):
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return {"has_chinese": True, "reason": f"剧本文件已为中文（{fn}）"}
            except OSError:
                pass

    return {"has_chinese": False, "reason": ""}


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
