"""本地游戏封面自动提取器（裸图扫描 + Ren'Py .rpa 只读提取 + RPG Maker 加密标题图解密）。"""
import hashlib
import os
import io
import re
from pathlib import Path

from .cover_storage import cover_protected, identity_snapshot, image_evidence

from core.library.cover_storage import MAX_COVER_BYTES, is_sample_image, publish_project_cover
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


def is_rpgmaker_default_icon(path: str | bytes) -> bool:
    """检测封面文件是否为 RPG Maker MV/MZ 模板默认骑士/长剑图标。"""
    if isinstance(path, bytes):
        return hashlib.sha256(path).hexdigest().startswith(RPGM_DEFAULT_ICON_SHA256_PREFIXES)
    if not path or not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) > 256 * 1024:
            return False
        with open(path, "rb") as f:
            return is_rpgmaker_default_icon(f.read(256 * 1024 + 1))
    except OSError:
        return False


def find_plain_cover_image(gdir: str, engine: str, *, include_icons: bool = True) -> str:
    """从游戏目录寻找未加密的标题图/封面图（优先高清标题图，可选是否回退到图标）。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    cands: list[tuple[int, int, str]] = []
    root = Path(gdir).resolve()

    def add(p: str, prio: int):
        if p and os.path.isfile(p) and p.lower().endswith(IMG_EXTS):
            if is_sample_image(os.path.basename(p)) or (not include_icons and is_icon_like_path(p)):
                return
            try:
                if not Path(p).resolve().is_relative_to(root):
                    return
                sz = os.path.getsize(p)
                if 1024 <= sz <= MAX_EMBEDDED_COVER_BYTES:
                    cands.append((prio, -sz, p))
            except (OSError, RuntimeError):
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
        from adapters import resolve_tyrano_root
        root = resolve_tyrano_root(gdir)
        for sub, prio in (("bgimage", 1), ("image", 2)):
            tdir = os.path.join(root, "data", sub)
            if os.path.isdir(tdir):
                for fn in sorted(os.listdir(tdir)):
                    low = fn.lower()
                    if any(k in low for k in ("title", "cover", "top", "menu", "logo")):
                        add(os.path.join(tdir, fn), prio)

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
                "img_main", "package", "jacket", "icon",
            )):
                add(os.path.join(gdir, fn), 2 if "icon" not in low else 4)
    except OSError:
        return ""

    if not cands:
        return ""
    cands.sort()
    for _prio, _nsz, cand_path in cands:
        if is_rpgmaker_default_icon(cand_path):
            continue
        if eng == 'tyrano' and hashlib.sha256(Path(cand_path).read_bytes()).hexdigest() == TYRANO_TEMPLATE:
            continue
        if inspect_cover_quality(cand_path)["usable"]:
            return cand_path
    return ""


def _score_rpa_image_name(name: str) -> int | None:
    low = name.replace("\\", "/").lower()
    if not low.endswith(IMG_EXTS) or is_sample_image(low):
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


TYRANO_TEMPLATE = '94849f744185c8ba58db37646d345f77c71b5cda3992e78a1e830b9b38b4445a'


def _local_art(raw, name, language='', reference=False):
    from PIL import Image
    quality = inspect_cover_quality(raw)
    if not quality['usable'] or quality['is_icon']:
        return None
    try:
        normalize_cover_bytes(raw)
        with Image.open(io.BytesIO(raw)) as im:
            alpha = im.convert('RGBA').getchannel('A').histogram()
            transparent = alpha[0] / (im.width * im.height)
            small = im.convert('RGBA').convert('L').resize((9, 8))
            dhash = sum((small.getpixel((x, y)) > small.getpixel((x + 1, y))) << (8 * y + x)
                        for y in range(8) for x in range(8))
    except ValueError:
        return None
    role = '标题层' if transparent > .2 else '主图'
    reason = '主菜单引用' if reference else '安装内候选'
    if hashlib.sha256(raw).hexdigest() == TYRANO_TEMPLATE:
        role = '通用模板'
    elif (dhash ^ 0xa18e0e0749c181c1).bit_count() <= 4:
        reason = '与通用模板相似，请核对'
    return dict(source='local', external_id=name, cover_role=role, cover_language=language,
                cover_reason=reason, raw=raw, ext=Path(name).suffix.lower())


def local_art(directory, engine):
    from adapters import list_rpa_images, read_rpa_member, resolve_tyrano_root, renpy_menu_composites
    yield from trusted_local_art(directory, engine)
    if engine == 'tyrano':
        base = Path(resolve_tyrano_root(directory))
        for folder in ('bgimage', 'image'):
            for path in sorted((base / 'data' / folder).glob('title.*')):
                if path.suffix.lower() in IMG_EXTS and path.stat().st_size <= MAX_COVER_BYTES:
                    if candidate := _local_art(path.read_bytes(), path.relative_to(base).as_posix()):
                        yield candidate
    if engine != 'renpy':
        return
    options = []
    for path in sorted(Path(directory, 'game').glob('*.rpa')):
        screens = read_rpa_member(path, 'screens.rpy', limit=2 << 20) or b''
        for name, size in list_rpa_images(path, with_sizes=True):
            score = _score_rpa_image_name(name)
            if score is None or score == 5 or not 1024 <= size <= MAX_COVER_BYTES:
                continue
            language = re.search(r'(?:^|[/_-])(ja|jp|japanese|zh|en|schinese)(?:[/_.-]|$)', name, re.I)
            ref = name.encode() in screens
            options.append((bool(language), score, not ref, -size, path, name, language[1] if language else ''))
    candidates = []
    titles = {}
    for _, _, unreferenced, _, path, name, lang in sorted(options)[:6]:
        raw = read_rpa_member(path, name, limit=MAX_COVER_BYTES)
        if raw and (candidate := _local_art(raw, f'{path.name}/{name}', lang, not unreferenced)):
            candidates.append(candidate)
            if candidate['cover_role'] == '标题层' and not lang and not unreferenced:
                titles.setdefault(path, {})[name] = raw
    previews = []
    for path, layers in titles.items():
        screens = read_rpa_member(path, 'screens.rpy', limit=2 << 20)
        for background, title, raw, preview in renpy_menu_composites(path, screens, layers, MAX_COVER_BYTES):
            if is_sample_image(background) or background.lower().startswith('tl/'):
                continue
            art = _local_art(raw, f'{path.name}/{background} + {title}')
            if art and art['cover_role'] == '主图':
                art.update(ext='.png', cover_reason='按主菜单图层顺序和位置合成')
                if preview:
                    previews.append(dict(art, cover_role='主菜单预览', cover_reason='含条件或动画，按起始背景合成，请核对'))
                else:
                    yield art
    yield from candidates
    yield from previews


def extract_renpy_rpa_cover(gdir):
    for candidate in local_art(gdir, 'renpy'):
        if candidate['cover_role'] == '主图' and not candidate['cover_language']:
            return candidate['raw'], candidate['ext']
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
                    if fn.lower().endswith((".rpgmvp", ".png_")) and not _is_rpgm_stock_title(fn) and not is_sample_image(fn)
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


def extract_and_save_auto_cover(
    proj, gdir: str, *, replace_default_icon: bool = False, replace_existing: bool = False,
) -> str:
    """按 裸标题图 -> Ren'Py .rpa / RPGM 加密标题图 -> 本地 icon -> EXE 图标 顺序提取封面。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    meta = proj.meta
    expected_cover = meta.get("cover") or ""
    existing = proj.cover_path()
    if existing and not (replace_existing or (replace_default_icon and is_rpgmaker_default_icon(existing))):
        return ""
    if cover_protected(meta, existing):
        if replace_existing:
            raise ValueError("当前使用手动封面，已跳过自动替换")
        return ""
    eng = (meta.get("engine") or "").lower()

    def _publish_candidate(raw: bytes, ext: str, *, is_icon: bool, detail=None) -> str:
        if len(raw) > MAX_COVER_BYTES or is_rpgmaker_default_icon(raw):
            return ""
        try:
            info = image_evidence(raw, "local", detail)
            raw, ext = normalize_cover_bytes(raw, ext)
        except ValueError:
            return ""
        return publish_project_cover(
            proj, raw, ext, source="icon" if is_icon else "local", is_icon=is_icon,
            expected_cover=expected_cover, evidence=info, expected_identity=identity_snapshot(meta),
            expected_cover_revision=meta.get('cover_revision') or '',
        )

    for candidate in trusted_local_art(gdir, eng):
        if candidate['cover_role'] == '主图' and candidate['cover_reason'] != '与通用模板相似，请核对':
            fname = _publish_candidate(candidate['raw'], candidate['ext'], is_icon=False, detail=candidate)
            if fname:
                return fname

    # 1. 优先非图标类真实标题图（不让 icon.png / window_icon.png 或纯色占位图抢占封面）
    found_real = find_plain_cover_image(gdir, eng, include_icons=False)
    if found_real:
        q = inspect_cover_quality(found_real)
        if q["usable"]:
            ext = os.path.splitext(found_real)[1].lower() or ".png"
            with open(found_real, "rb") as rf:
                raw = rf.read(MAX_COVER_BYTES + 1)
            is_ic = bool(q["is_icon"])
            fname = _publish_candidate(raw, ext, is_icon=is_ic, detail=dict(external_id=os.path.relpath(found_real, gdir)))
            if fname:
                return fname

    # 2. 解包 Ren'Py .rpa / Tyrano app.asar 或免密钥还原 RPG Maker 加密标题图（.rpgmvp / .png_）
    extracted = None
    if eng == "renpy":
        for candidate in local_art(gdir, eng):
            if candidate['cover_role'] == '主图' and not candidate['cover_language']:
                return _publish_candidate(candidate['raw'], candidate['ext'], is_icon=False, detail=candidate)
    elif eng == "tyrano":
        from core.library.asar_probe import extract_asar_tyrano_cover
        extracted = extract_asar_tyrano_cover(gdir)
    elif eng.startswith("rpgmaker") or eng == "generic":
        extracted = extract_rpgmaker_encrypted_cover(gdir)

    if extracted:
        raw, ext = extracted
        q = inspect_cover_quality(raw)
        if q["usable"]:
            fname = _publish_candidate(raw, ext, is_icon=bool(q["is_icon"]))
            if fname:
                return fname

    if existing and replace_default_icon and not replace_existing:
        return ""

    # 3. 退回本地 icon 文件（显式标记 cover_is_icon=True，允许后续在线刮削替换）
    found_icon = find_plain_cover_image(gdir, eng, include_icons=True)
    if found_icon:
        q = inspect_cover_quality(found_icon)
        if q["usable"]:
            ext = os.path.splitext(found_icon)[1].lower() or ".png"
            with open(found_icon, "rb") as f:
                raw = f.read(MAX_COVER_BYTES + 1)
            is_icon = bool(q["is_icon"] or is_icon_like_path(found_icon))
            fname = _publish_candidate(raw, ext, is_icon=is_icon)
            if fname:
                return fname

    # 模板项目的 EXE 可能只是同一张默认图标的另一种尺寸或编码。
    if eng.startswith('rpgmaker') or eng == 'generic':
        root = Path(gdir).resolve()
        for base in ('www', '.', 'resources/app/src', 'resources/app/www'):
            icon = root / base / 'icon/icon.png'
            if icon.is_file() and icon.resolve().is_relative_to(root) and is_rpgmaker_default_icon(icon):
                return ''

    # 4. 终极离线兜底：直接从游戏主程序 .exe 提取内嵌高清图标
    from core.library.pe_icon_extractor import extract_exe_icon_png
    icon_png = extract_exe_icon_png(gdir, exe_path=str(proj.meta.get("exe_path") or ""))
    if icon_png and len(icon_png) >= 256 and inspect_cover_quality(icon_png)["usable"]:
        return _publish_candidate(icon_png, ".png", is_icon=True)

    return ""


def trusted_local_art(directory, engine):
    """Named cover files or titles referenced by the selected installation's configuration."""
    import json

    if not directory:
        return
    root = Path(directory).resolve()
    candidates = [(root / name, '安装根目录封面') for name in ('cover.jpg', 'folder.jpg')]
    if engine and engine.startswith('rpgmaker'):
        for base in (root / 'www', root, root / 'resources/app/src', root / 'resources/app/www'):
            config = base / 'data/System.json'
            try:
                if not config.resolve().is_relative_to(root) or config.stat().st_size > 2 << 20:
                    continue
                title = json.loads(config.read_text(encoding='utf-8-sig')).get('title1Name')
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(title, str) or not title or re.search(r'[/\\:]', title) or _is_rpgm_stock_title(title):
                continue
            candidates.extend((base / 'img/titles1' / (title + ext), 'System.json 标题图引用') for ext in IMG_EXTS)
    for path, reason in candidates:
        try:
            if not path.resolve().is_relative_to(root) or is_sample_image(path.name):
                continue
            with path.open('rb') as source:
                raw = source.read(MAX_COVER_BYTES + 1)
        except (OSError, RuntimeError):
            continue
        if len(raw) <= MAX_COVER_BYTES and (art := _local_art(raw, path.relative_to(root).as_posix())):
            if art['cover_role'] == '主图' and art['cover_reason'] == '安装内候选':
                art['cover_reason'] = reason
            yield art
