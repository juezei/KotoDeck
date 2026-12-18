"""Engine-specific save directory discovery and file counts."""
import json
import os
import re
import zlib


def _dir_stats(path):
    if not path or not os.path.isdir(path):
        return 0, 0
    cnt, total = 0, 0
    for root, _, files in os.walk(path):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                total += os.path.getsize(fp)
                cnt += 1
            except OSError:
                pass
    return cnt, total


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


def detect_save_dirs(proj):
    """自动识别游戏存档目录候选列表，优先返回用户自定义目录。"""
    m = proj.meta
    gdir = m.get("game_dir", "")
    eng = m.get("engine", "unknown")
    custom = (m.get("save_dir") or "").strip()

    seen, cands = set(), []

    def add(path, label, source):
        if not path:
            return
        norm = os.path.abspath(path)
        key = norm.lower()
        if key in seen:
            return
        seen.add(key)
        exists = os.path.isdir(norm)
        cnt, sz = _dir_stats(norm) if exists else (0, 0)
        cands.append({
            "path": norm,
            "label": label,
            "source": source,
            "exists": exists,
            "file_count": cnt,
            "size": sz,
        })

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
            raw_name = os.path.basename(gdir)
            cleaned = re.sub(r"(?i)(?:[-_.\s]*(?:pc|win|win64|mac|linux|standard|final|market|public|patreon|v?\d+(?:\.\d+)+))+$", "", raw_name)
            gbase = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (cleaned or raw_name).lower())
            if os.path.isdir(rp_root) and len(gbase) >= 3:
                for fn in sorted(os.listdir(rp_root)):
                    full = os.path.join(rp_root, fn)
                    fcore = re.sub(r"-\d{6,}$", "", fn)
                    fbase = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", fcore.lower())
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
    elif gdir:
        for sub in ("save", "saves", "Save", "Saves", "SaveData", "userdata", "UserData"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"游戏目录存档 ({sub})", "generic_local")

    # 选出最佳默认目录：优先自定义 > 存在且有文件的 > 第一个候选
    primary = ""
    if custom:
        primary = os.path.abspath(custom)
    else:
        for c in cands:
            if c["exists"] and c["file_count"] > 0:
                primary = c["path"]
                break
        if not primary and cands:
            primary = cands[0]["path"]
    return {"primary": primary, "candidates": cands}
