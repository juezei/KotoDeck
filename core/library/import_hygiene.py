"""游戏导入卫生守门员：目录回溯命名、主程序智能选择、Generic 引擎特征扫盘、外挂汉化嗅探与封面质检。"""
from __future__ import annotations

import io
import os
import re

STRUCTURAL_DIR_NAMES = {
    "data", "www", "game", "app", "src", "files", "bin", "win64", "win32",
    "pc", "resources", "internal", "内层", "內層", "本体",
}
BUCKET_DIR_NAMES = {
    "games", "mygame", "ending", "playing", "engingupdate",
    "telegram desktop", "downloads", "desktop", "program files", "program files (x86)",
}
_BAD_EXE_PREFIXES = (
    "unins", "unitycrash", "crashpad", "chrome_crashpad", "setupreipatcher", "reipatcher",
    "python", "dxsetup", "vcredist", "vc_redist", "notification_helper", "nwjc",
    "chromedriver", "createdump", "externalgrpchost", "ueprereqsetup",
    "epicwebhelper", "kotodeck", "eztransxp", "common.extprotocol", "squirrel", "elevate",
)
_BAD_EXE_EXACT = {
    "chcp.exe", "mtool.exe", "mtool_config.exe", "bakinlauncher.exe",
    "bakinplayerwrapper.exe", "update.exe",
}
_SYS_JSON_IGNORE = {"package.json", "package-lock.json", "tsconfig.json", "jsconfig.json", "steam_appid.json"}
_EXT_TR_CACHE: dict[tuple[str, int], str] = {}
_EXT_TR_CACHE_MAX = 128

_GENERIC_SIG_LABELS = {
    "rgss": "RPG Maker VX/Ace",
    "kirikiri": "吉里吉里/KAG",
    "nscripter": "NScripter",
    "wolfrpg": "Wolf RPG",
    "godot": "Godot",
    "unreal": "Unreal Engine",
    "rpgmaker_evb": "RPG Maker 封包",
    "electron": "Electron 游戏",
}


def resolve_meaningful_dir_name(game_dir: str) -> str:
    """若当前目录名是 data/www/game 等结构子目录，向上回溯至真正的作品目录名（跳过容器/测试目录）。"""
    from core.library.chinese_detector import is_container_or_noise_dir_name

    cur = os.path.abspath(game_dir).rstrip("\\/")
    base = os.path.basename(cur)
    if base.lower() not in STRUCTURAL_DIR_NAMES:
        return base or "game"
    parent = cur
    for _ in range(3):
        next_p = os.path.dirname(parent)
        if not next_p or next_p == parent:
            break
        parent = next_p
        cand = os.path.basename(parent.rstrip("\\/"))
        low = cand.lower()
        if (
            cand
            and low not in STRUCTURAL_DIR_NAMES
            and low not in BUCKET_DIR_NAMES
            and not is_container_or_noise_dir_name(cand)
            and not re.fullmatch(r"[a-z]:", low)
        ):
            return cand
    return base or "game"


def is_blacklisted_exe(path_or_name: str) -> bool:
    """判断文件名是否为安装器/崩溃上报/翻译工具等非游戏主程序。"""
    fn = os.path.basename(str(path_or_name or "")).lower()
    if not fn.endswith(".exe"):
        return True
    if fn in _BAD_EXE_EXACT:
        return True
    return any(fn.startswith(pref) for pref in _BAD_EXE_PREFIXES)


def _list_dir_safe(path: str) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def find_best_game_exe(game_dir: str, engine: str = "") -> str:
    """按引擎规则与评分从游戏目录选出真正的主程序 .exe（排除安装器/MTool/崩溃上报）。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    root = os.path.abspath(game_dir)
    if os.path.basename(root).lower() == "game" and os.path.isdir(os.path.join(os.path.dirname(root), "renpy")):
        root = os.path.dirname(root)
    eng = (engine or "").lower()
    entries = _list_dir_safe(root)

    unity_stems = {
        fn[:-5].lower() for fn in entries
        if fn.lower().endswith("_data") and os.path.isdir(os.path.join(root, fn))
    }
    meaningful_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", "", resolve_meaningful_dir_name(root).lower())

    def _collect_cands(scan_dir: str) -> list[tuple[int, int, str]]:
        out: list[tuple[int, int, str]] = []
        dir_entries = _list_dir_safe(scan_dir)
        non_nw_exists = any(
            fn.lower().endswith(".exe") and fn.lower() not in ("nw.exe", "config.exe") and not is_blacklisted_exe(fn)
            for fn in dir_entries
        )
        for fn in dir_entries:
            if not fn.lower().endswith(".exe") or is_blacklisted_exe(fn):
                continue
            fp = os.path.join(scan_dir, fn)
            if not os.path.isfile(fp):
                continue
            low = fn.lower()
            stem = low[:-4]
            if low == "nw.exe" and non_nw_exists:
                continue
            score = 10
            if unity_stems and stem in unity_stems:
                score = 100
            elif low in ("game.exe", "gamepro.exe"):
                score = 80
            elif low == "config.exe":
                score = -10
            elif low == "nw.exe":
                score = 5
            elif meaningful_norm:
                stem_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", "", stem)
                if stem_norm and (stem_norm == meaningful_norm or stem_norm in meaningful_norm or meaningful_norm in stem_norm):
                    score = 70
            try:
                sz = os.path.getsize(fp)
            except OSError:
                sz = 0
            if eng == "unity" and score < 100 and stem.startswith("setup"):
                score -= 50
            out.append((-score, -sz, fp))
        return out

    cands = _collect_cands(root)
    if os.path.basename(root).lower() in STRUCTURAL_DIR_NAMES:
        parent = os.path.dirname(root)
        if parent and parent != root and os.path.basename(parent).lower() not in BUCKET_DIR_NAMES:
            parent_cands = _collect_cands(parent)
            if parent_cands:
                # 若外层存在同名启动器（如 YARISUTEMESUBUTA.exe），优先于内层 data/YM.exe
                parent_cands.sort()
                if parent_cands[0][0] <= -70:
                    return parent_cands[0][2]
                if not cands:
                    return parent_cands[0][2]

    if cands:
        cands.sort()
        return cands[0][2]

    # Unreal 工程兜底查找 <Sub>/Binaries/Win64/*-Shipping.exe
    for fn in entries:
        sub = os.path.join(root, fn, "Binaries", "Win64")
        if os.path.isdir(sub):
            for bf in _list_dir_safe(sub):
                if bf.lower().endswith("-shipping.exe") and not is_blacklisted_exe(bf):
                    return os.path.join(sub, bf)
    return ""


def unreal_signature_paths(root: str) -> list[str]:
    if not os.path.isdir(os.path.join(root, 'Engine')):
        return []
    markers = []
    for name in sorted(_list_dir_safe(root)):
        if name.lower() == 'engine':
            continue
        paks = os.path.join(root, name, 'Content', 'Paks')
        if os.path.isdir(paks):
            packs = [fn for fn in sorted(_list_dir_safe(paks)) if fn.lower().endswith(('.pak', '.utoc', '.ucas'))]
            markers.extend(f'{name}/Content/Paks/{fn}' for fn in packs[:3] or [''])
        win64 = os.path.join(root, name, 'Binaries', 'Win64')
        markers.extend(f'{name}/Binaries/Win64/{fn}' for fn in sorted(_list_dir_safe(win64))
                       if fn.lower().endswith('-shipping.exe'))
    return ['Engine/', *markers] if markers else []


def detect_generic_game_signature(cur_dir: str) -> str:
    """基于明确的引擎资产文件探测非四引擎单机游戏（严格排除普通软件工具目录）。"""
    if not cur_dir or not os.path.isdir(cur_dir):
        return ""
    entries = _list_dir_safe(cur_dir)
    if not entries:
        return ""
    lower_set = {fn.lower() for fn in entries}
    if not find_best_game_exe(cur_dir, "generic"):
        return ""

    # 1. RPG Maker XP / VX / VX Ace (.rgss*)
    if any(fn.endswith((".rgss3a", ".rgss2a", ".rgssad")) for fn in lower_set):
        return "rgss"
    data_dir = os.path.join(cur_dir, "Data")
    if os.path.isdir(data_dir):
        data_low = {fn.lower() for fn in _list_dir_safe(data_dir)}
        if any(fn in data_low for fn in ("system.rvdata2", "system.rvdata", "system.rxdata")):
            return "rgss"
        if any(fn.endswith(".wolf") for fn in data_low):
            return "wolfrpg"

    # 2. 吉里吉里 / KAG（外置 .xp3、内嵌 XP3 exe 或特征 DLL）与 NScripter（0.txt + arc.nsa / nscript.dat）
    from core.library.archive_probes import probe_kirikiri_dir, probe_nscripter_dir
    if "data.xp3" in lower_set or any(fn.endswith(".xp3") for fn in lower_set) or probe_kirikiri_dir(cur_dir)["detected"]:
        return "kirikiri"
    if probe_nscripter_dir(cur_dir)["detected"]:
        return "nscripter"

    # 3. Wolf RPG (.wolf)
    if any(fn.endswith(".wolf") for fn in lower_set):
        return "wolfrpg"

    # 4. Godot (.pck 或 data_*_x86_64)
    if any(fn.endswith(".pck") for fn in lower_set) or any(
        fn.startswith("data_") and fn.endswith("_x86_64") and os.path.isdir(os.path.join(cur_dir, fn))
        for fn in lower_set
    ):
        return "godot"

    # 5. Unreal Engine 4/5（必须同时含 Engine/ 及任意子目录 Content/Paks 或 Binaries/Win64/*-Shipping.exe）
    if 'engine' in lower_set and unreal_signature_paths(cur_dir):
        return 'unreal'

    # 6. Enigma Virtual Box 封包的 RPG Maker MV/MZ
    if "package.json" in lower_set:
        pkg_path = os.path.join(cur_dir, "package.json")
        try:
            with open(pkg_path, "r", encoding="utf-8", errors="ignore") as f:
                pkg_txt = f.read(4096).lower()
            if any(k in pkg_txt for k in ("rmmz-game", "rmmv-game", "rpg maker")):
                return "rpgmaker_evb"
        except OSError:
            pass
    if "nw.dll" in lower_set and os.path.isdir(os.path.join(cur_dir, "img", "titles1")):
        return "rpgmaker_evb"

    # 7. Electron 游戏（存在 resources/app.asar 且含主 exe）
    if os.path.isfile(os.path.join(cur_dir, "resources", "app.asar")):
        return "electron"
    return ""


def get_generic_signature_label(sig: str) -> str:
    return _GENERIC_SIG_LABELS.get(sig, sig or "通用")


def detect_external_translation_hint(game_dir: str, engine: str = "") -> str:
    """只读嗅探游戏目录（或上一级）是否已携带第三方外挂汉化包，带 mtime 缓存。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    norm = os.path.abspath(game_dir)
    try:
        mtime = os.stat(norm).st_mtime_ns
    except OSError:
        return ""
    key = (os.path.normcase(norm), mtime)
    if key in _EXT_TR_CACHE:
        return _EXT_TR_CACHE[key]

    hint = ""
    dirs_to_check = [norm]
    parent = os.path.dirname(norm)
    if parent and parent != norm and os.path.basename(parent).lower() not in BUCKET_DIR_NAMES:
        dirs_to_check.append(parent)

    for d in dirs_to_check:
        mt = os.path.join(d, "ManualTransFile.json")
        if os.path.isfile(mt):
            try:
                if os.path.getsize(mt) > 64:
                    hint = "ManualTransFile.json"
                    break
            except OSError:
                pass
        for tr_root in (os.path.join(d, "BepInEx", "Translation"), os.path.join(d, "AutoTranslator", "Translation")):
            if not os.path.isdir(tr_root):
                continue
            for lang_dir in ("zh", "zh-CN", "zh-Hans", "chs"):
                tp = os.path.join(tr_root, lang_dir, "Text")
                if not os.path.isdir(tp):
                    continue
                for fn in _list_dir_safe(tp):
                    if fn.lower().endswith(".txt") and fn.lower() != "nexttrans.txt":
                        try:
                            if os.path.getsize(os.path.join(tp, fn)) > 256:
                                hint = "AutoTranslator 中文词库"
                                break
                        except OSError:
                            pass
                if hint:
                    break
            if hint:
                break
        if hint:
            break
        entries_low = {x.lower(): x for x in _list_dir_safe(d)}
        if "mtool" in entries_low or "injectpath" in entries_low:
            for low_fn, orig_fn in entries_low.items():
                if low_fn.endswith(".json") and low_fn not in _SYS_JSON_IGNORE:
                    try:
                        if os.path.getsize(os.path.join(d, orig_fn)) > 1024:
                            hint = "MTool 译文 JSON"
                            break
                    except OSError:
                        pass
            if hint:
                break

    if len(_EXT_TR_CACHE) >= _EXT_TR_CACHE_MAX:
        _EXT_TR_CACHE.pop(next(iter(_EXT_TR_CACHE)), None)
    _EXT_TR_CACHE[key] = hint
    return hint


def inspect_cover_quality(source: str | bytes) -> dict:
    """检查候选封面质量，拦截窄条 Logo、全黑图与半透明 UI 暗角遮罩，识别低清图标。"""
    default = {"usable": True, "is_icon": False, "width": 0, "height": 0, "reason": ""}
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return default
    try:
        stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
        with Image.open(stream) as im:
            im.load()
            w, h = im.size
            if w <= 0 or h <= 0:
                return {**default, "usable": False, "reason": "invalid_size"}
            ratio = w / h
            if w < 96 or h < 96 or ratio > 2.5 or ratio < 0.4:
                return {"usable": False, "is_icon": False, "width": w, "height": h, "reason": "bad_aspect_or_tiny"}
            rgba = im.convert("RGBA")
            if max(w, h) > 256:
                rgba.thumbnail((256, 256))
            stat = ImageStat.Stat(rgba)
            rgb_mean = sum(stat.mean[:3]) / 3.0
            rgb_std = sum(stat.stddev[:3]) / 3.0
            alpha_mean = stat.mean[3]
            if alpha_mean < 25:
                return {"usable": False, "is_icon": False, "width": w, "height": h, "reason": "near_transparent"}
            if (max(w, h) >= 400 and rgb_std < 8.0) or (rgb_mean < 12 and rgb_std < 15):
                return {"usable": False, "is_icon": False, "width": w, "height": h, "reason": "solid_color"}
            if max(w, h) >= 500 and alpha_mean < 145 and rgb_mean < 95:
                return {"usable": False, "is_icon": False, "width": w, "height": h, "reason": "dark_overlay"}
            is_icon = (
                max(w, h) <= 320
                or min(w, h) <= 200
                or (0.85 <= ratio <= 1.18 and max(w, h) <= 512 and alpha_mean < 245)
            )
            return {"usable": True, "is_icon": is_icon, "width": w, "height": h, "reason": ""}
    except Exception:
        return {**default, "usable": False, "reason": "decode_error"}


_COVER_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "GIF": ".gif"}


def normalize_cover_bytes(raw: bytes, ext: str = ".jpg", *, max_edge: int = 1200, max_bytes: int = 512 * 1024) -> tuple[bytes, str]:
    """验证并完整解码封面，按实际格式确定扩展名，必要时等比缩放压缩。"""
    try:
        from PIL import Image, ImageSequence
    except ImportError as exc:
        raise ValueError("缺少 Pillow，无法验证封面图片") from exc
    try:
        formats = tuple(_COVER_EXTENSIONS)
        with Image.open(io.BytesIO(raw), formats=formats) as im:
            im.verify()
        with Image.open(io.BytesIO(raw), formats=formats) as im:
            image_ext = _COVER_EXTENSIONS[im.format]
            if im.format == "JPEG" and ext == ".jpeg":
                image_ext = ext
            pixels = 0
            for frame in ImageSequence.Iterator(im):
                pixels += frame.width * frame.height
                if Image.MAX_IMAGE_PIXELS and pixels > Image.MAX_IMAGE_PIXELS:
                    raise ValueError("封面图片解码后的总像素数过大")
                frame.load()
            im.seek(0)
            if max(im.size) <= max_edge and len(raw) <= max_bytes:
                return raw, image_ext
            if max(im.size) > max_edge:
                im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            if has_alpha:
                im.convert("RGBA").save(out, format="WEBP", quality=85, method=4)
                return out.getvalue(), ".webp"
            im.convert("RGB").save(out, format="JPEG", quality=85, optimize=True)
            return out.getvalue(), ".jpg"
    except Exception as exc:
        raise ValueError("封面图片无法完整解码或格式不受支持") from exc


def is_low_info_local_cover(path: str) -> bool:
    """判断本地提取的封面是否信息量异常偏低（如大尺寸纯底图/极小体积压缩图），供高置信度 Bing 兜底升级判断。"""
    if not path or not os.path.isfile(path):
        return False
    try:
        sz = os.path.getsize(path)
    except OSError:
        return False
    if sz <= 0:
        return True
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return False
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w <= 0 or h <= 0:
                return True
            if w * h >= 400_000 and sz < 35_000:
                return True
            rgba = im.convert("RGBA")
            if max(w, h) > 256:
                rgba.thumbnail((256, 256))
            st = ImageStat.Stat(rgba)
            rgb_std = sum(st.stddev[:3]) / 3.0
            if rgb_std < 18.0:
                return True
    except Exception:
        return False
    return False


def purge_deleted_project(proj, *, projects_dir: str | None = None) -> dict:
    """移出项目时删除目录并同步清理对应的无外部 ID 本地名称库记录；若库已空则清空残留空目录。"""
    import shutil
    import core.common as _common
    from core.library.catalog import GameCatalog

    meta = dict(proj.meta or {})
    root = projects_dir or _common.PROJECTS_DIR
    shutil.rmtree(proj.dir, ignore_errors=True)
    has_valid = False
    if root and os.path.isdir(root):
        for name in os.listdir(root):
            if name.startswith("_"):
                continue
            pdir = os.path.join(root, name)
            if os.path.isdir(pdir) and os.path.isfile(os.path.join(pdir, "meta.json")):
                has_valid = True
                break
        if not has_valid:
            for name in os.listdir(root):
                if name.startswith("_"):
                    continue
                pdir = os.path.join(root, name)
                if os.path.isdir(pdir) and set(os.listdir(pdir)).issubset({"cache.db", "cache.db-wal", "cache.db-shm"}):
                    shutil.rmtree(pdir, ignore_errors=True)
    cat_removed = 0
    try:
        from core.storage_paths import get_catalog_db_path
        cat_path = get_catalog_db_path(root)
        if os.path.isfile(cat_path):
            cat_removed = GameCatalog(cat_path).remove_local_project_work(meta, clear_all_local=not has_valid)
    except Exception:
        pass
    return {"deleted": proj.id, "catalog_removed": cat_removed, "library_empty": not has_valid}


def unwrap_single_game_dir(game_dir: str, max_depth: int = 3) -> str:
    """若用户选中的是外层套娃解压目录（如 Game/Game/Game.exe），自动向下解包至实际游戏根目录。"""
    from adapters import detect_adapter

    cur = os.path.abspath(game_dir)
    if not os.path.isdir(cur):
        return cur
    if detect_adapter(cur) is not None or detect_generic_game_signature(cur) or find_best_game_exe(cur):
        return cur
    skip_names = {"__macosx", ".git", ".vscode", "logs", "save", "saves"}
    for _ in range(max_depth):
        subdirs = [
            os.path.join(cur, fn)
            for fn in _list_dir_safe(cur)
            if not fn.startswith(".")
            and fn.lower() not in skip_names
            and os.path.isdir(os.path.join(cur, fn))
        ]
        if len(subdirs) != 1:
            break
        cur = subdirs[0]
        if detect_adapter(cur) is not None or detect_generic_game_signature(cur) or find_best_game_exe(cur):
            return cur
    return os.path.abspath(game_dir)
