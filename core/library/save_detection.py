"""Engine-specific save directory discovery and file counts."""
import json
import os
import re
import zlib


def _dir_stats_with_mtime(path):
    """Return (file_count, total_bytes, latest_mtime) for a directory tree."""
    if not path or not os.path.isdir(path):
        return 0, 0, 0.0
    cnt, total, latest = 0, 0, 0.0
    for root, _, files in os.walk(path):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                st = os.stat(fp)
                total += st.st_size
                if st.st_mtime > latest:
                    latest = st.st_mtime
                cnt += 1
            except OSError:
                pass
    return cnt, total, latest


def _dir_stats(path):
    cnt, total, _ = _dir_stats_with_mtime(path)
    return cnt, total


def _clean_game_key(raw_name):
    if not raw_name:
        return ""
    cleaned = re.sub(
        r"(?i)(?:[-_.\s]*(?:pc|win|win64|mac|linux|standard|final|market|public|patreon|v?\d+(?:\.\d+)+))+$",
        "",
        raw_name.strip(),
    )
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (cleaned or raw_name).lower())


def _renpy_save_directory_name(game_dir):
    opt = os.path.join(game_dir, "game", "options.rpy")
    if os.path.isfile(opt):
        try:
            txt = open(opt, "r", encoding="utf-8", errors="ignore").read()
            m = re.search(r'config\.save_directory\s*=\s*["\']([^"\']+)["\']', txt)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    # 无明文 options.rpy 时，直接从编译后的 options.rpyc 字节码提取 <Name>-<timestamp>
    optc = os.path.join(game_dir, "game", "options.rpyc")
    if os.path.isfile(optc):
        try:
            raw = open(optc, "rb").read()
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
                    lines = [x.strip() for x in open(info, "r", encoding="utf-8", errors="ignore").read().splitlines() if x.strip()]
                    if len(lines) >= 2:
                        return lines[0], lines[1]
    except OSError:
        pass
    return "", ""


def _godot_project_name(game_dir):
    proj_file = os.path.join(game_dir, "project.godot")
    if os.path.isfile(proj_file):
        try:
            txt = open(proj_file, "r", encoding="utf-8", errors="ignore").read()
            m = re.search(r'^\s*config/name\s*=\s*"([^"]+)"', txt, re.MULTILINE)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    return ""


def _tyrano_root_sav_stats(game_dir):
    """Detect top-level *.sav files in packed TyranoScript game root."""
    if not game_dir or not os.path.isdir(game_dir):
        return 0, 0, 0.0
    cnt, total, latest = 0, 0, 0.0
    try:
        for fn in os.listdir(game_dir):
            if fn.lower().endswith(".sav"):
                fp = os.path.join(game_dir, fn)
                if os.path.isfile(fp):
                    st = os.stat(fp)
                    total += st.st_size
                    if st.st_mtime > latest:
                        latest = st.st_mtime
                    cnt += 1
    except OSError:
        pass
    return cnt, total, latest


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


_SOURCE_PRIORITY = {
    "custom": 100,
    "renpy_appdata": 90,
    "unity_locallow": 90,
    "godot_appdata": 90,
    "unreal_local_savegames": 90,
    "renpy_appdata_guess": 85,
    "godot_appdata_guess": 85,
    "unity_mygames": 72,
    "unity_roaming": 70,
    "unreal_local_saved": 68,
    "rpgm_nwjs": 65,
    "rpgm_nwjs_root": 60,
    "tyrano_electron": 68,
    "tyrano_root_sav": 66,
    "rgss_root_save": 65,
    "rpgm_mz": 55,
    "rpgm_mv": 55,
    "tyrano_local": 52,
    "unity_local": 50,
    "unity_data_save": 50,
    "renpy_local": 40,
    "generic_local": 40,
}

# 已知发动机生效存档层级：只要该层存在且有文件，无条件优先于本地镜像/父目录（mtime 仅在同级比较）
_EFFECTIVE_TIER_SOURCES = {
    "custom",
    "renpy_appdata",
    "renpy_appdata_guess",
    "unity_locallow",
    "godot_appdata",
    "godot_appdata_guess",
    "unreal_local_savegames",
}


def detect_save_dirs(proj):
    """自动识别游戏存档目录候选列表，优先返回用户自定义目录；默认按最新修改时间选出主目录。"""
    m = proj.meta
    gdir = m.get("game_dir", "")
    eng = m.get("engine", "unknown")
    custom = (m.get("save_dir") or "").strip()

    seen, cands = set(), []

    def add(path, label, source, override_stats=None, files_only=False):
        if not path:
            return
        norm = os.path.abspath(path)
        key = (norm.lower(), source if files_only else "")
        if key in seen:
            return
        seen.add(key)
        exists = os.path.isdir(norm)
        if override_stats is not None:
            cnt, sz, mtime = override_stats
        else:
            cnt, sz, mtime = _dir_stats_with_mtime(norm) if exists else (0, 0, 0.0)
        item = {
            "path": norm,
            "label": label,
            "source": source,
            "exists": exists,
            "file_count": cnt,
            "size": sz,
            "latest_mtime": mtime,
        }
        if files_only:
            item["files_only"] = True
        cands.append(item)

    if custom:
        add(custom, "手动指定存档目录", "custom")

    if eng == "renpy" and gdir:
        sdir_name = _renpy_save_directory_name(gdir)
        appdata = os.getenv("APPDATA", "")
        if sdir_name and appdata:
            add(os.path.join(appdata, "RenPy", sdir_name), f"Ren'Py 主存档 [推荐] ({sdir_name})", "renpy_appdata")
        # 若未精确解析到，按剥离 -pc/版本号后的核心名匹配 %APPDATA%\RenPy\（优先排在 game/saves 之前）
        if not sdir_name and appdata:
            rp_root = os.path.join(appdata, "RenPy")
            gbase = _clean_game_key(os.path.basename(gdir))
            if os.path.isdir(rp_root) and len(gbase) >= 3:
                for fn in sorted(os.listdir(rp_root)):
                    full = os.path.join(rp_root, fn)
                    fcore = re.sub(r"-\d{6,}$", "", fn)
                    fbase = _clean_game_key(fcore)
                    if os.path.isdir(full) and fbase and (gbase in fbase or fbase in gbase):
                        add(full, f"Ren'Py 主存档 [推荐] ({fn})", "renpy_appdata_guess")
        add(os.path.join(gdir, "game", "saves"), "游戏内本地镜像 (game/saves)", "renpy_local")
    elif eng == "rpgmaker" and gdir:
        if os.path.isdir(os.path.join(gdir, "www")):
            add(os.path.join(gdir, "www", "save"), "RPG Maker MV 存档 (www/save)", "rpgm_mv")
        add(os.path.join(gdir, "save"), "RPG Maker MZ 存档 (save)", "rpgm_mz")
        # 少数网页壳 / NW.js / Electron 打包的 MV/MZ 将存档写在 LocalAppData
        local_app = os.getenv("LOCALAPPDATA", "")
        if local_app:
            for pj in (os.path.join(gdir, "package.json"), os.path.join(gdir, "www", "package.json")):
                if os.path.isfile(pj):
                    try:
                        pkg = json.loads(open(pj, "r", encoding="utf-8-sig", errors="ignore").read())
                        pname = (pkg.get("name") or "").strip()
                        if pname:
                            udef = os.path.join(local_app, pname, "User Data", "Default")
                            for sub in ("Local Storage", "IndexedDB"):
                                sp = os.path.join(udef, sub)
                                if os.path.isdir(sp):
                                    add(sp, f"NW.js 浏览器存档 ({pname}/{sub})", "rpgm_nwjs")
                            if os.path.isdir(udef):
                                add(udef, f"NW.js 用户目录 ({pname})", "rpgm_nwjs_root")
                    except Exception:
                        pass
                    break
    elif eng == "unity" and gdir:
        comp, prod = _unity_app_info(gdir)
        home = os.path.expanduser("~")
        appdata = os.getenv("APPDATA", "")
        if comp and prod:
            add(os.path.join(home, "AppData", "LocalLow", comp, prod), f"Unity LocalLow 主存档 ({comp}/{prod})", "unity_locallow")
        if prod:
            mg = os.path.join(home, "Documents", "My Games", prod)
            if os.path.isdir(mg):
                add(mg, f"我的文档 My Games ({prod})", "unity_mygames")
            if appdata:
                for rp in (os.path.join(appdata, prod), os.path.join(appdata, comp, prod) if comp else ""):
                    if rp and os.path.isdir(rp):
                        add(rp, f"AppData Roaming ({prod})", "unity_roaming")
        for sub in ("Save", "Saves", "SaveData", "save", "UserData"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"游戏内存档 ({sub})", "unity_local")
        try:
            for fn in os.listdir(gdir):
                if fn.endswith("_Data") and os.path.isdir(os.path.join(gdir, fn)):
                    for sub in ("Save", "Saves", "SaveData"):
                        sp = os.path.join(gdir, fn, sub)
                        if os.path.isdir(sp):
                            add(sp, f"游戏内存档 ({fn}/{sub})", "unity_data_save")
        except OSError:
            pass
    elif eng == "tyrano" and gdir:
        for sub in ("save", "saves", "userdata"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"Tyrano 本地存档 ({sub})", "tyrano_local")
        sav_cnt, sav_sz, sav_mtime = _tyrano_root_sav_stats(gdir)
        if sav_cnt > 0:
            add(
                gdir,
                f"Tyrano 根目录存档文件 ({sav_cnt} 个 .sav)",
                "tyrano_root_sav",
                override_stats=(sav_cnt, sav_sz, sav_mtime),
                files_only=True,
            )
        appdata = os.getenv("APPDATA", "")
        pj = os.path.join(gdir, "package.json")
        if appdata and os.path.isfile(pj):
            try:
                pkg = json.loads(open(pj, "r", encoding="utf-8-sig", errors="ignore").read())
                pname = (pkg.get("name") or "").strip()
                if pname:
                    for sub in ("Local Storage", "IndexedDB", ""):
                        sp = os.path.join(appdata, pname, sub) if sub else os.path.join(appdata, pname)
                        if os.path.isdir(sp):
                            add(sp, f"Tyrano Electron 存档 ({pname})", "tyrano_electron")
                            break
            except Exception:
                pass
    elif eng == "godot" and gdir:
        appdata = os.getenv("APPDATA", "")
        gd_root = os.path.join(appdata, "Godot", "app_userdata") if appdata else ""
        pname = _godot_project_name(gdir)
        if gd_root and pname:
            add(os.path.join(gd_root, pname), f"Godot 主存档 [推荐] ({pname})", "godot_appdata")
        if gd_root and os.path.isdir(gd_root):
            guess_keys = []
            for raw_cand in [pname, *_exe_basenames(gdir), os.path.basename(gdir)]:
                ck = _clean_game_key(raw_cand)
                if len(ck) >= 3 and ck not in guess_keys:
                    guess_keys.append(ck)
            if guess_keys:
                for fn in sorted(os.listdir(gd_root)):
                    full = os.path.join(gd_root, fn)
                    fbase = _clean_game_key(fn)
                    if os.path.isdir(full) and fbase and any(gk in fbase or fbase in gk for gk in guess_keys):
                        add(full, f"Godot 主存档 [推荐] ({fn})", "godot_appdata_guess")
        for sub in ("save", "saves", "userdata"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"Godot 本地存档 ({sub})", "generic_local")
    elif eng == "rpgmaker_rgss" and gdir:
        rgss_cnt, rgss_sz, rgss_mtime = 0, 0, 0.0
        try:
            for fn in os.listdir(gdir):
                low = fn.lower()
                if low.startswith("save") and low.endswith((".rvdata2", ".rvdata", ".rxdata")):
                    fp = os.path.join(gdir, fn)
                    if os.path.isfile(fp):
                        st = os.stat(fp)
                        rgss_cnt += 1
                        rgss_sz += st.st_size
                        if st.st_mtime > rgss_mtime:
                            rgss_mtime = st.st_mtime
        except OSError:
            pass
        if rgss_cnt > 0:
            add(
                gdir,
                f"RGSS 根目录存档文件 ({rgss_cnt} 个 Save*.rvdata2/rxdata)",
                "rgss_root_save",
                override_stats=(rgss_cnt, rgss_sz, rgss_mtime),
                files_only=True,
            )
        for sub in ("save", "saves", "Save", "Saves"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"RGSS 本地存档目录 ({sub})", "generic_local")
    elif gdir:
        # Unreal Engine：%LOCALAPPDATA%\<名>\Saved（优先子项目目录名 <Proj>/Content/Paks，SaveGames 存在时不让 Saved 父目录竞争）
        local_app = os.getenv("LOCALAPPDATA", "")
        if local_app and (eng == "unreal" or _looks_like_unreal(gdir)):
            ue_keys = []
            for raw_cand in [*_unreal_subproject_names(gdir), *_exe_basenames(gdir), os.path.basename(gdir)]:
                ck = _clean_game_key(raw_cand)
                if len(ck) >= 3 and ck not in ue_keys:
                    ue_keys.append(ck)
            if os.path.isdir(local_app) and ue_keys:
                for fn in sorted(os.listdir(local_app)):
                    fbase = _clean_game_key(fn)
                    if not fbase or not any(gk in fbase or fbase in gk for gk in ue_keys):
                        continue
                    saved_dir = os.path.join(local_app, fn, "Saved")
                    if os.path.isdir(saved_dir):
                        sg = os.path.join(saved_dir, "SaveGames")
                        if os.path.isdir(sg):
                            add(sg, f"Unreal 主存档 [推荐] ({fn}/Saved/SaveGames)", "unreal_local_savegames")
                        else:
                            add(saved_dir, f"Unreal Saved 目录 ({fn}/Saved)", "unreal_local_saved")
        for sub in ("save", "saves", "Save", "Saves", "SaveData", "userdata", "UserData"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"游戏目录存档 ({sub})", "generic_local")

    # 选出最佳默认目录：自定义 > 已知生效层级无条件优先（mtime 仅在同级比较）> 其他存在且有文件的候选 > 第一个候选
    primary = ""
    if custom:
        primary = os.path.abspath(custom)
    else:
        populated = [c for c in cands if c["exists"] and c["file_count"] > 0]
        if populated:
            effective = [c for c in populated if c["source"] in _EFFECTIVE_TIER_SOURCES]
            pool = effective if effective else populated
            best = max(
                pool,
                key=lambda c: (_SOURCE_PRIORITY.get(c["source"], 0), float(c.get("latest_mtime") or 0.0)),
            )
            primary = best["path"]
        elif cands:
            primary = cands[0]["path"]
    return {"primary": primary, "candidates": cands}
