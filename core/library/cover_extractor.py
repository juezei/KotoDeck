"""本地游戏封面自动提取器（裸图扫描 + Ren'Py .rpa 只读提取 + RPG Maker 加密标题图解密）。"""
import hashlib
import os
import pickle
import shutil
import zlib

from core.library.import_hygiene import inspect_cover_quality, normalize_cover_bytes

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
PNG_FIXED_HEADER_16 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
RPGM_ENC_MAGIC = b"RPGMV\x00\x00\x00"
MAX_EMBEDDED_COVER_BYTES = 10 * 1024 * 1024
# RPG Maker MV/MZ 引擎模板默认图标 SHA-256 前缀（骑士图标 / 蓝底长剑图标）
RPGM_DEFAULT_ICON_SHA256_PREFIXES = ("e1875cdc887d", "ac4d25acfcba")
# RPG Maker MV/MZ 新建工程自带的默认标题背景素材名（不得当作游戏真实封面）
_RPGM_STOCK_TITLES1 = frozenset(
    {
        "book",
        "castle",
        "crossedswords",
        "crystal",
        "demoncastle",
        "fountain",
        "gates",
        "hexmagic",
        "medieval",
        "night",
        "plain",
        "ruins",
        "sf_night",
        "sf_space",
        "ship",
        "sky",
        "clouds",
        "floatingisland",
        "ocean",
        "tower1",
        "tower2",
        "universe",
        "worldmap",
    }
)


def _is_rpgm_stock_title(filename: str) -> bool:
    stem = os.path.splitext(os.path.basename(str(filename or "")))[0].strip().lower()
    return stem in _RPGM_STOCK_TITLES1


def _read_rpgm_title1_name(gdir: str) -> str:
    """从 RPG Maker System.json 读取游戏实际配置的非默认标题图名称。"""
    import json

    for rel in (
        os.path.join("www", "data", "System.json"),
        os.path.join("data", "System.json"),
        os.path.join("resources", "app", "src", "data", "System.json"),
        os.path.join("resources", "app", "www", "data", "System.json"),
    ):
        p = os.path.join(gdir, rel)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                data = json.load(f)
            name = str(data.get("title1Name") or "").strip() if isinstance(data, dict) else ""
            if name and not _is_rpgm_stock_title(name):
                return name.lower()
        except Exception:
            continue
    return ""


def is_icon_like_path(path: str) -> bool:
    """判断本地提取路径是否为低分辨率图标文件（非正式标题图/封面图）。"""
    low = str(path or "").replace("\\", "/").lower()
    base = os.path.basename(low)
    return (
        base in ("icon.png", "window_icon.png", "app_icon.png")
        or "/icon/" in low
        or "icon" in os.path.splitext(base)[0]
    )


def is_rpgmaker_default_icon(path: str) -> bool:
    """检测封面文件是否为 RPG Maker MV/MZ 模板默认骑士/长剑图标。"""
    if not path or not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) > 256 * 1024:
            return False
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return digest.startswith(RPGM_DEFAULT_ICON_SHA256_PREFIXES)
    except OSError:
        return False


def find_plain_cover_image(gdir: str, engine: str, *, include_icons: bool = True) -> str:
    """从游戏目录寻找未加密的标题图/封面图（优先高清标题图，可选是否回退到图标）。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    cands: list[tuple[int, int, str]] = []

    def add(p: str, prio: int):
        if p and os.path.isfile(p) and p.lower().endswith(IMG_EXTS):
            if not include_icons and is_icon_like_path(p):
                return
            try:
                sz = os.path.getsize(p)
                if 1024 <= sz <= MAX_EMBEDDED_COVER_BYTES:
                    cands.append((prio, -sz, p))
            except OSError:
                pass

    eng = (engine or "").lower()
    if eng == "renpy":
        for rel in (
            os.path.join("game", "gui", "main_menu.png"),
            os.path.join("game", "gui", "main_menu.jpg"),
            os.path.join("game", "gui", "main_menu.webp"),
        ):
            add(os.path.join(gdir, rel), 1)
        if include_icons:
            add(os.path.join(gdir, "game", "gui", "window_icon.png"), 4)
        img_dir = os.path.join(gdir, "game", "images")
        if os.path.isdir(img_dir):
            for fn in os.listdir(img_dir):
                low = fn.lower()
                if any(k in low for k in ("title", "cover", "menu", "logo", "banner")):
                    add(os.path.join(img_dir, fn), 2)
    elif eng.startswith("rpgmaker") or eng == "generic":
        sys_title1 = _read_rpgm_title1_name(gdir)
        for sub in ("titles1", "titles2"):
            for tdir in (
                os.path.join(gdir, "www", "img", sub),
                os.path.join(gdir, "img", sub),
                os.path.join(gdir, "resources", "app", "src", "img", sub),
                os.path.join(gdir, "resources", "app", "www", "img", sub),
            ):
                if os.path.isdir(tdir):
                    for fn in sorted(os.listdir(tdir)):
                        if _is_rpgm_stock_title(fn):
                            continue
                        stem = os.path.splitext(fn)[0].strip().lower()
                        prio = 0 if (sub == "titles1" and sys_title1 and stem == sys_title1) else (1 if sub == "titles1" else 2)
                        add(os.path.join(tdir, fn), prio)
        for rgss_dir in (
            os.path.join(gdir, "Graphics", "Titles1"),
            os.path.join(gdir, "Graphics", "Titles"),
        ):
            if os.path.isdir(rgss_dir):
                for fn in sorted(os.listdir(rgss_dir)):
                    if not _is_rpgm_stock_title(fn):
                        add(os.path.join(rgss_dir, fn), 1)
        if include_icons:
            for rel in (
                os.path.join("www", "icon", "icon.png"),
                os.path.join("icon", "icon.png"),
                os.path.join("resources", "app", "src", "icon", "icon.png"),
            ):
                add(os.path.join(gdir, rel), 4)
    elif eng == "tyrano":
        for sub, prio in (("bgimage", 1), ("image", 2)):
            tdir = os.path.join(gdir, "data", sub)
            if os.path.isdir(tdir):
                for fn in sorted(os.listdir(tdir)):
                    low = fn.lower()
                    if any(k in low for k in ("title", "cover", "top", "menu", "logo")):
                        add(os.path.join(tdir, fn), prio)
                    elif sub == "bgimage":
                        add(os.path.join(tdir, fn), 3)
    elif eng == "unity":
        try:
            for fn in os.listdir(gdir):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(gdir, fn)):
                    res_dir = os.path.join(gdir, fn, "Resources")
                    if os.path.isdir(res_dir):
                        for rfn in os.listdir(res_dir):
                            low = rfn.lower()
                            if any(k in low for k in ("title", "cover", "logo", "splash", "icon")):
                                add(os.path.join(res_dir, rfn), 4 if "icon" in low else 2)
        except OSError:
            pass

    try:
        for fn in os.listdir(gdir):
            low = fn.lower()
            if any(k in low for k in (
                "cover", "title", "banner", "header", "capsule", "poster",
                "img_main", "img_smp", "preview", "package", "jacket", "sample", "icon",
            )):
                add(os.path.join(gdir, fn), 2 if "icon" not in low else 4)
    except OSError:
        return ""

    if not cands:
        return ""
    cands.sort()
    for _prio, _nsz, cand_path in cands:
        if inspect_cover_quality(cand_path)["usable"]:
            return cand_path
    return ""


def _score_rpa_image_name(name: str) -> int | None:
    low = name.replace("\\", "/").lower()
    if not low.endswith(IMG_EXTS):
        return None
    if low in ("gui/main_menu.png", "gui/main_menu.jpg", "gui/main_menu.webp"):
        return 1
    if low.startswith("gui/") and any(k in low for k in ("title", "cover", "main_menu", "logo")) and "/overlay/" not in low:
        return 3
    if any(k in low for k in ("title", "cover", "main_menu", "banner")) and "thumb" not in low and "/overlay/" not in low:
        return 4
    if low == "gui/window_icon.png":
        return 5
    return None


def extract_renpy_rpa_cover(gdir: str) -> tuple[bytes, str] | None:
    """只读扫描 game/*.rpa 索引并提取单张最高优先级封面图字节，不修改原文件。"""
    game_dir = os.path.join(gdir, "game")
    if not os.path.isdir(game_dir):
        return None
    try:
        rpa_files = sorted(
            os.path.join(game_dir, fn)
            for fn in os.listdir(game_dir)
            if fn.lower().endswith(".rpa") and os.path.isfile(os.path.join(game_dir, fn))
        )
    except OSError:
        return None

    best: tuple[int, int, str, int, int, bytes, str] | None = None
    for rpa_path in rpa_files:
        try:
            with open(rpa_path, "rb") as f:
                header = f.readline().decode("utf-8", errors="ignore").strip()
                parts = header.split()
                if len(parts) >= 3 and parts[0] == "RPA-3.0":
                    offset = int(parts[1], 16)
                    key = int(parts[2], 16)
                elif len(parts) >= 2 and parts[0] == "RPA-2.0":
                    offset = int(parts[1], 16)
                    key = 0
                else:
                    continue
                f.seek(offset)
                index = pickle.loads(zlib.decompress(f.read()))
                if not isinstance(index, dict):
                    continue
                for name, entries in index.items():
                    if not isinstance(name, str) or not entries:
                        continue
                    prio = _score_rpa_image_name(name)
                    if prio is None:
                        continue
                    entry = entries[0]
                    if not isinstance(entry, (tuple, list)) or len(entry) < 2:
                        continue
                    e_off = int(entry[0]) ^ key
                    e_len = int(entry[1]) ^ key
                    prefix = entry[2] if len(entry) >= 3 and isinstance(entry[2], bytes) else b""
                    if e_len < 1024 or e_len > MAX_EMBEDDED_COVER_BYTES:
                        continue
                    ext = os.path.splitext(name)[1].lower() or ".png"
                    cand = (prio, -e_len, rpa_path, e_off, e_len, prefix, ext)
                    if best is None or (cand[0], cand[1]) < (best[0], best[1]):
                        best = cand
        except Exception:
            continue

    if best is None:
        return None
    _, _, rpa_path, e_off, e_len, prefix, ext = best
    try:
        with open(rpa_path, "rb") as f:
            f.seek(e_off)
            raw = prefix + f.read(max(0, e_len - len(prefix)))
        if len(raw) >= 1024:
            return raw, ext
    except OSError:
        return None
    return None


def extract_rpgmaker_encrypted_cover(gdir: str) -> tuple[bytes, str] | None:
    """免密钥还原 RPG Maker MV/MZ 加密标题图（.rpgmvp / .png_），自动跳过引擎默认模板图。"""
    sys_title1 = _read_rpgm_title1_name(gdir)
    for sub in ("titles1", "titles2"):
        for tdir in (os.path.join(gdir, "www", "img", sub), os.path.join(gdir, "img", sub)):
            if not os.path.isdir(tdir):
                continue
            try:
                files = sorted(
                    fn for fn in os.listdir(tdir)
                    if fn.lower().endswith((".rpgmvp", ".png_")) and not _is_rpgm_stock_title(fn)
                )
            except OSError:
                continue
            if sub == "titles1" and sys_title1:
                files.sort(key=lambda f: (0 if os.path.splitext(f)[0].strip().lower() == sys_title1 else 1, f))
            for fn in files:
                fpath = os.path.join(tdir, fn)
                try:
                    sz = os.path.getsize(fpath)
                    if sz < 64 or sz > MAX_EMBEDDED_COVER_BYTES:
                        continue
                    with open(fpath, "rb") as f:
                        data = f.read()
                    if len(data) > 32 and data[:8] == RPGM_ENC_MAGIC:
                        restored = PNG_FIXED_HEADER_16 + data[32:]
                        return restored, ".png"
                except OSError:
                    continue
    return None


def extract_and_save_auto_cover(proj, gdir: str, *, replace_default_icon: bool = False) -> str:
    """按 裸标题图 -> Ren'Py .rpa / RPGM 加密标题图 -> 本地 icon -> EXE 图标 顺序提取封面。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    existing = proj.cover_path()
    if existing:
        if not (replace_default_icon and is_rpgmaker_default_icon(existing)):
            return ""
    eng = (proj.meta.get("engine") or "").lower()

    def _remove_stale_cover(new_fname: str):
        if existing and os.path.isfile(existing) and os.path.basename(existing) != new_fname:
            try:
                os.remove(existing)
            except OSError:
                pass

    # 1. 优先非图标类真实标题图（不让 icon.png / window_icon.png 或纯色占位图抢占封面）
    found_real = find_plain_cover_image(gdir, eng, include_icons=False)
    if found_real:
        q = inspect_cover_quality(found_real)
        if q["usable"]:
            ext = os.path.splitext(found_real)[1].lower() or ".png"
            with open(found_real, "rb") as rf:
                raw, ext = normalize_cover_bytes(rf.read(), ext)
            fname = f"cover{ext}"
            _remove_stale_cover(fname)
            with open(os.path.join(proj.dir, fname), "wb") as wf:
                wf.write(raw)
            is_ic = bool(q["is_icon"] or is_rpgmaker_default_icon(found_real))
            proj.save_meta(cover=fname, cover_is_icon=is_ic, cover_source="icon" if is_ic else "local")
            return fname

    # 2. 解包 Ren'Py .rpa / Tyrano app.asar 或免密钥还原 RPG Maker 加密标题图（.rpgmvp / .png_）
    extracted = None
    if eng == "renpy":
        extracted = extract_renpy_rpa_cover(gdir)
    elif eng == "tyrano":
        from core.library.asar_probe import extract_asar_tyrano_cover
        extracted = extract_asar_tyrano_cover(gdir)
    elif eng.startswith("rpgmaker") or eng == "generic":
        extracted = extract_rpgmaker_encrypted_cover(gdir)

    if extracted:
        raw, ext = extracted
        q = inspect_cover_quality(raw)
        if q["usable"]:
            raw, ext = normalize_cover_bytes(raw, ext)
            fname = f"cover{ext}"
            _remove_stale_cover(fname)
            with open(os.path.join(proj.dir, fname), "wb") as f:
                f.write(raw)
            is_ic = bool(q["is_icon"])
            proj.save_meta(cover=fname, cover_is_icon=is_ic, cover_source="icon" if is_ic else "local")
            return fname

    if existing and replace_default_icon:
        return ""

    # 3. 退回本地 icon 文件（显式标记 cover_is_icon=True，允许后续在线刮削替换）
    found_icon = find_plain_cover_image(gdir, eng, include_icons=True)
    if found_icon:
        q = inspect_cover_quality(found_icon)
        if q["usable"]:
            ext = os.path.splitext(found_icon)[1].lower() or ".png"
            fname = f"cover{ext}"
            _remove_stale_cover(fname)
            shutil.copy2(found_icon, os.path.join(proj.dir, fname))
            is_icon = bool(q["is_icon"] or is_icon_like_path(found_icon) or is_rpgmaker_default_icon(found_icon))
            proj.save_meta(cover=fname, cover_is_icon=is_icon, cover_source="icon" if is_icon else "local")
            return fname

    # 4. 终极离线兜底：直接从游戏主程序 .exe 提取内嵌高清图标
    from core.library.pe_icon_extractor import extract_exe_icon_png
    icon_png = extract_exe_icon_png(gdir, exe_path=str(proj.meta.get("exe_path") or ""))
    if icon_png and len(icon_png) >= 256 and inspect_cover_quality(icon_png)["usable"]:
        fname = "cover.png"
        with open(os.path.join(proj.dir, fname), "wb") as f:
            f.write(icon_png)
        proj.save_meta(cover=fname, cover_is_icon=True, cover_source="icon")
        return fname

    return ""
