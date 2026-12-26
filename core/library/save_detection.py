"""Engine-specific save directory discovery and file counts."""
import json
import os
import re

from core.library.save_engine_probes import (
    ROOT_SAVE_PATTERNS,
    root_save_stats,
    _exe_basenames as _exe_basenames,
    _godot_name_from_pck as _godot_name_from_pck,
    _godot_project_name as _godot_project_name,
    _looks_like_unreal as _looks_like_unreal,
    _parse_godot_config_name as _parse_godot_config_name,
    _renpy_save_directory_name as _renpy_save_directory_name,
    _tyrano_root_sav_stats as _tyrano_root_sav_stats,
    _unity_app_info as _unity_app_info,
    _unreal_subproject_names as _unreal_subproject_names,
)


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


def game_root_engine(proj, path):
    """按实际目标识别当前及历史安装根目录，兼容手选路径和无范围标记的旧快照。"""
    target = os.path.normcase(os.path.realpath(path))
    meta = proj.meta
    for item in [meta, *(meta.get("installations") or [])]:
        if not isinstance(item, dict) or not item.get("game_dir"):
            continue
        root = os.path.normcase(os.path.realpath(item["game_dir"]))
        if target == root:
            return item.get("engine") or meta.get("engine") or "unknown"
        if root.startswith(target.rstrip(os.sep) + os.sep):
            return "unknown"  # 递归操作父目录也会覆盖整个游戏。
    return None


def checked_root_engine(proj, path):
    engine = game_root_engine(proj, path)
    if engine is not None and engine not in ROOT_SAVE_PATTERNS:
        raise ValueError("无法确定游戏根目录的存档范围，请指定独立的存档目录")
    return engine


def detect_save_dirs(proj):
    """自动识别游戏存档目录候选列表，优先返回用户自定义目录；默认按最新修改时间选出主目录。"""
    m = proj.meta
    gdir = m.get("game_dir", "")
    eng = m.get("engine", "unknown")
    custom = (m.get("save_dir") or "").strip()

    seen, cands = set(), []

    def add(path, label, source, override_stats=None):
        if not path:
            return
        norm = os.path.abspath(path)
        key = os.path.normcase(os.path.realpath(norm))
        if key in seen:
            return
        seen.add(key)
        exists = os.path.isdir(norm)
        engine = game_root_engine(proj, norm)
        if engine is not None:
            cnt, sz, mtime = override_stats or root_save_stats(norm, engine)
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
        if engine is not None:
            item["files_only"] = True
            item["root_patterns"] = list(ROOT_SAVE_PATTERNS.get(engine, ()))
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
            pck_names = []
            try:
                pck_names = [os.path.splitext(fn)[0] for fn in sorted(os.listdir(gdir)) if fn.lower().endswith(".pck")]
            except OSError:
                pass
            meta_names = [m.get("original_title"), m.get("name"), *(m.get("aliases") or [])]
            guess_keys = []
            for raw_cand in [pname, *pck_names, *_exe_basenames(gdir), *meta_names, os.path.basename(gdir)]:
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
        rgss_cnt, rgss_sz, rgss_mtime = root_save_stats(gdir, eng)
        if rgss_cnt > 0:
            add(
                gdir,
                f"RGSS 根目录存档文件 ({rgss_cnt} 个 Save*.rvdata2/rvdata/rxdata)",
                "rgss_root_save",
                override_stats=(rgss_cnt, rgss_sz, rgss_mtime),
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
