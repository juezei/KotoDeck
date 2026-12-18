"""本地游戏封面自动提取器（裸图扫描 + Ren'Py .rpa 只读提取 + RPG Maker 加密标题图解密）。"""
import os
import pickle
import shutil
import zlib

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
PNG_FIXED_HEADER_16 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
RPGM_ENC_MAGIC = b"RPGMV\x00\x00\x00"
MAX_EMBEDDED_COVER_BYTES = 10 * 1024 * 1024


def find_plain_cover_image(gdir: str, engine: str) -> str:
    """从游戏目录寻找未加密的标题图/封面图（优先高清标题图，其次图标/根目录图片）。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    cands: list[tuple[int, int, str]] = []

    def add(p: str, prio: int):
        if p and os.path.isfile(p) and p.lower().endswith(IMG_EXTS):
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
            os.path.join("game", "gui", "overlay", "main_menu.png"),
            os.path.join("game", "gui", "window_icon.png"),
        ):
            add(os.path.join(gdir, rel), 1)
        img_dir = os.path.join(gdir, "game", "images")
        if os.path.isdir(img_dir):
            for fn in os.listdir(img_dir):
                low = fn.lower()
                if any(k in low for k in ("title", "cover", "menu", "logo", "banner")):
                    add(os.path.join(img_dir, fn), 2)
    elif eng.startswith("rpgmaker"):
        for sub in ("titles1", "titles2"):
            for tdir in (os.path.join(gdir, "www", "img", sub), os.path.join(gdir, "img", sub)):
                if os.path.isdir(tdir):
                    for fn in sorted(os.listdir(tdir)):
                        add(os.path.join(tdir, fn), 1 if sub == "titles1" else 2)
        for rel in (os.path.join("www", "icon", "icon.png"), os.path.join("icon", "icon.png")):
            add(os.path.join(gdir, rel), 3)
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
                                add(os.path.join(res_dir, rfn), 2)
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
    return cands[0][2]


def _score_rpa_image_name(name: str) -> int | None:
    low = name.replace("\\", "/").lower()
    if not low.endswith(IMG_EXTS):
        return None
    if low in ("gui/main_menu.png", "gui/main_menu.jpg", "gui/main_menu.webp"):
        return 1
    if low.startswith("gui/overlay/main_menu."):
        return 2
    if low.startswith("gui/") and any(k in low for k in ("title", "cover", "main_menu", "logo")):
        return 3
    if any(k in low for k in ("title", "cover", "main_menu", "banner")) and "thumb" not in low:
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
    """免密钥还原 RPG Maker MV/MZ 加密标题图（.rpgmvp / .png_）。"""
    for sub in ("titles1", "titles2"):
        for tdir in (os.path.join(gdir, "www", "img", sub), os.path.join(gdir, "img", sub)):
            if not os.path.isdir(tdir):
                continue
            try:
                files = sorted(
                    fn for fn in os.listdir(tdir)
                    if fn.lower().endswith((".rpgmvp", ".png_"))
                )
            except OSError:
                continue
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


def extract_and_save_auto_cover(proj, gdir: str) -> str:
    """若项目尚无封面，按 裸图 -> Ren'Py .rpa -> RPGM 加密图 顺序自动提取保存。"""
    if not gdir or not os.path.isdir(gdir) or proj.cover_path():
        return ""
    eng = (proj.meta.get("engine") or "").lower()

    found = find_plain_cover_image(gdir, eng)
    if found:
        ext = os.path.splitext(found)[1].lower() or ".png"
        fname = f"cover{ext}"
        shutil.copy2(found, os.path.join(proj.dir, fname))
        proj.save_meta(cover=fname, cover_is_icon=False)
        return fname

    extracted = None
    if eng == "renpy":
        extracted = extract_renpy_rpa_cover(gdir)
    elif eng.startswith("rpgmaker"):
        extracted = extract_rpgmaker_encrypted_cover(gdir)

    if extracted:
        raw, ext = extracted
        fname = f"cover{ext}"
        with open(os.path.join(proj.dir, fname), "wb") as f:
            f.write(raw)
        proj.save_meta(cover=fname, cover_is_icon=False)
        return fname

    # 终极离线兜底：直接从游戏主程序 .exe 提取内嵌高清图标（支持 Unity / RPGM / Ren'Py / 任意 Windows 游戏）
    from core.library.pe_icon_extractor import extract_exe_icon_png
    icon_png = extract_exe_icon_png(gdir, exe_path=str(proj.meta.get("exe_path") or ""))
    if icon_png and len(icon_png) >= 256:
        fname = "cover.png"
        with open(os.path.join(proj.dir, fname), "wb") as f:
            f.write(icon_png)
        proj.save_meta(cover=fname, cover_is_icon=True)
        return fname

    return ""
