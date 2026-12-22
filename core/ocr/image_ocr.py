"""游戏图片 OCR 扫描、双引擎识别（Windows 原生离线 OCR + Vision LLM）、自适应重绘与无损替换还原。"""
import hashlib
import io
import os
import re
import shutil
import tempfile
import time

from PIL import Image

from adapters import IMG_EXTS, list_rpa_images, read_rpa_member, resolve_renpy_game_dir, resolve_rm_dirs
from .recognition import (
    WIN_OCR_PS as WIN_OCR_PS,
    vision_ocr_translate as vision_ocr_translate,
    win_ocr_bytes as win_ocr_bytes,
    win_ocr_files,
)
from .image_render import (
    _find_cn_font as _find_cn_font,
    _fit_font as _fit_font,
    _median_rgb as _median_rgb,
    _pick_fg_color as _pick_fg_color,
    _sample_border_bg as _sample_border_bg,
    _wrap_cn_text as _wrap_cn_text,
    render_translated_image as render_translated_image,
)
from core.common import load_json, save_json
from core.translator import translate_runtime_texts

RE_FOREIGN = re.compile(r"[A-Za-z]{2,}|[\u3040-\u30ff\uac00-\ud7af]")
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
UI_HINT_RE = re.compile(
    r"(^|/)(gui|ui|menu|menus|button|buttons|btn|title|titles1|titles2|pictures|system|"
    r"screen|screens|hud|phone|map|maps|note|notes|book|sign|card|cards|icon|logo|banner|text|help|tutorial)",
    re.I,
)


def _images_manifest_path(proj):
    return os.path.join(proj.dir, "images_ocr.json")


def _previews_dir(proj):
    d = os.path.join(proj.dir, "image_previews")
    os.makedirs(d, exist_ok=True)
    return d


def _backups_dir(proj):
    d = os.path.join(proj.dir, "image_backups")
    os.makedirs(d, exist_ok=True)
    return d


def load_images_manifest(proj):
    return load_json(_images_manifest_path(proj), {"items": [], "scanned_at": 0})


def save_images_manifest(proj, data):
    save_json(_images_manifest_path(proj), data, indent=2)


def _resolve_image_base(proj, game_dir):
    eng = (proj.meta.get("engine") or "").lower()
    if eng == "renpy":
        _, gdir = resolve_renpy_game_dir(game_dir)
        return "renpy", gdir
    if eng == "rpgmaker":
        base, _, _ = resolve_rm_dirs(game_dir)
        return "rpgmaker", os.path.join(base, "img")
    return eng or "unknown", os.path.abspath(game_dir)


def read_original_image_bytes(proj, game_dir, item):
    """读取指定条目的原始图片字节（优先从备份库，避免重复读取已替换图；封包图直接从 .rpa 读取）。"""
    _, base_dir = _resolve_image_base(proj, game_dir)
    rel = item["rel_path"]
    src = item.get("source") or "disk"
    if src.startswith("rpa:"):
        rpa_name = src[4:]
        rpa_full = os.path.join(base_dir, rpa_name)
        return read_rpa_member(rpa_full, rel)
    bak = os.path.join(_backups_dir(proj), rel.replace("/", os.sep))
    if os.path.isfile(bak):
        return open(bak, "rb").read()
    full = os.path.join(base_dir, rel.replace("/", os.sep))
    if os.path.isfile(full):
        return open(full, "rb").read()
    return None


def scan_game_images(proj, game_dir, scope="ui", max_images=220, progress_cb=None):
    """扫描游戏目录（含 Ren'Py .rpa 归档）并通过 Windows 离线 OCR 筛出真正含外文文字的图片。"""
    eng, base_dir = _resolve_image_base(proj, game_dir)
    candidates = []  # (rel_path, source, abs_or_rpa)
    seen = set()

    if os.path.isdir(base_dir):
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = [d for d in sorted(dirs) if d.lower() not in ("saves", "cache", "tl", "__pycache__", "audio", "sfx", "bgm", "movie", "movies")]
            for fn in sorted(files):
                if not fn.lower().endswith(IMG_EXTS):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, base_dir).replace("\\", "/")
                if scope == "ui" and not UI_HINT_RE.search(rel):
                    continue
                seen.add(rel)
                candidates.append((rel, "disk", full))

        # Ren'Py 额外只读扫描 .rpa 中的图片
        if eng == "renpy":
            for fn in sorted(os.listdir(base_dir)):
                if fn.lower().endswith(".rpa"):
                    rpa_full = os.path.join(base_dir, fn)
                    for rel in list_rpa_images(rpa_full):
                        if rel in seen:
                            continue
                        if scope == "ui" and not UI_HINT_RE.search(rel):
                            continue
                        seen.add(rel)
                        candidates.append((rel, f"rpa:{fn}", rpa_full))

    # 优先高含字目录排序
    candidates.sort(key=lambda x: (0 if UI_HINT_RE.search(x[0]) else 1, x[0]))
    candidates = candidates[:max_images]

    old_man = load_images_manifest(proj)
    old_by_rel = {it["rel_path"]: it for it in old_man.get("items", []) if isinstance(it, dict)}

    if progress_cb:
        progress_cb({"phase": "scanning", "message": f"正在准备 {len(candidates)} 张候选图片进行离线 OCR 筛查..."})

    found_items = []
    with tempfile.TemporaryDirectory(prefix="nt_scan_") as td:
        ocr_paths = []
        meta_by_tmp = {}
        for idx, (rel, src, full) in enumerate(candidates):
            try:
                raw = read_rpa_member(full, rel) if src.startswith("rpa:") else open(full, "rb").read()
                if not raw:
                    continue
                im = Image.open(io.BytesIO(raw))
                w, h = im.size
                if w < 36 or h < 16 or w > 3840 or h > 3840:
                    continue
                tmp_p = os.path.abspath(os.path.join(td, f"c_{idx}.png"))
                im.convert("RGB").save(tmp_p, "PNG")
                ocr_paths.append(tmp_p)
                meta_by_tmp[tmp_p] = (rel, src, w, h)
            except Exception:
                continue

        if progress_cb:
            progress_cb({"phase": "ocr", "message": f"正在使用 Windows 离线 OCR 识别 {len(ocr_paths)} 张图片..."})

        if ocr_paths and os.name != "nt":
            raise RuntimeError("当前系统不支持 Windows WinRT 离线 OCR，请在 Windows 环境中扫描游戏 UI 图片")
        # 分批跑 WinRT OCR（每批 60 张，避免单次过长）
        ocr_res = {}
        for i in range(0, len(ocr_paths), 60):
            chunk = ocr_paths[i:i + 60]
            ocr_res.update(win_ocr_files(chunk))
            if progress_cb:
                progress_cb({"phase": "ocr", "message": f"离线 OCR 进度：{min(i + 60, len(ocr_paths))}/{len(ocr_paths)}"})

        for tmp_p in ocr_paths:
            res = ocr_res.get(tmp_p) or {}
            lines = []
            for ln in res.get("lines") or []:
                txt = (ln.get("text") or "").strip()
                if txt and RE_FOREIGN.search(txt) and not (RE_CJK.search(txt) and len(RE_CJK.findall(txt)) >= len(txt) * 0.5):
                    lines.append({"text": txt, "dst": "", "box": ln.get("box")})
            if not lines:
                continue
            rel, src, w, h = meta_by_tmp[tmp_p]
            iid = hashlib.md5(rel.encode("utf-8")).hexdigest()[:12]
            prev = old_by_rel.get(rel)
            if prev:
                prev_dsts = {x.get("text"): x.get("dst", "") for x in prev.get("lines", []) if isinstance(x, dict)}
                for ln in lines:
                    if prev_dsts.get(ln["text"]):
                        ln["dst"] = prev_dsts[ln["text"]]
            found_items.append({
                "id": iid,
                "rel_path": rel,
                "source": src,
                "width": w,
                "height": h,
                "lines": lines,
                "mode": (prev.get("mode") if prev else "erase") or "erase",
                "font_scale": float(prev.get("font_scale", 1.0)) if prev else 1.0,
                "applied": bool(prev.get("applied")) if prev else False,
                "has_preview": os.path.isfile(os.path.join(_previews_dir(proj), f"{iid}.png")),
            })

    man = {"items": found_items, "scanned_at": int(time.time()), "scope": scope, "checked": len(candidates)}
    save_images_manifest(proj, man)
    return {"checked": len(candidates), "found": len(found_items), "items": found_items}


def translate_and_render_images(proj, game_dir, cfg, img_ids=None, progress_cb=None):
    """批量翻译已扫描图片中的 OCR 文本并生成汉化预览图（不直接覆盖游戏原图，由用户自由切换）。"""
    man = load_images_manifest(proj)
    items = man.get("items", [])
    targets = [it for it in items if not img_ids or it["id"] in img_ids]
    done = 0
    for it in targets:
        pending = [ln["text"] for ln in it.get("lines", []) if ln.get("text") and not (ln.get("dst") or "").strip()]
        if pending:
            res = translate_runtime_texts(proj, pending, cfg)
            trs = res.get("translations") or {}
            for ln in it["lines"]:
                if not (ln.get("dst") or "").strip() and trs.get(ln["text"]):
                    ln["dst"] = trs[ln["text"]]
        raw = read_original_image_bytes(proj, game_dir, it)
        if raw and any((ln.get("dst") or "").strip() for ln in it.get("lines", [])):
            png = render_translated_image(raw, it["lines"], mode=it.get("mode", "erase"), font_scale=float(it.get("font_scale", 1.0)))
            with open(os.path.join(_previews_dir(proj), f"{it['id']}.png"), "wb") as f:
                f.write(png)
            it["has_preview"] = True
        done += 1
        if progress_cb:
            progress_cb({"phase": "translating", "message": f"正在翻译并重绘图片：{done}/{len(targets)}"})
    save_images_manifest(proj, man)
    return {"processed": done, "total": len(items)}


def update_single_image(proj, game_dir, img_id, lines=None, mode=None, font_scale=None):
    """更新单张图片的译文或重绘样式，并立刻重新生成预览图（若当前已应用，同步刷新游戏内图片）。"""
    man = load_images_manifest(proj)
    target = next((it for it in man.get("items", []) if it["id"] == img_id), None)
    if not target:
        raise ValueError("未找到指定图片条目")
    if isinstance(lines, list):
        target["lines"] = lines
    if mode in ("erase", "banner"):
        target["mode"] = mode
    if font_scale is not None:
        target["font_scale"] = max(0.5, min(2.0, float(font_scale)))
    raw = read_original_image_bytes(proj, game_dir, target)
    if not raw:
        raise ValueError("无法读取原始图片")
    png = render_translated_image(raw, target["lines"], mode=target.get("mode", "erase"), font_scale=float(target.get("font_scale", 1.0)))
    prev_p = os.path.join(_previews_dir(proj), f"{img_id}.png")
    with open(prev_p, "wb") as f:
        f.write(png)
    target["has_preview"] = True
    save_images_manifest(proj, man)
    if target.get("applied"):
        set_image_applied(proj, game_dir, img_id, True)
    return target


def set_image_applied(proj, game_dir, img_id, applied: bool):
    """在「原图」与「翻译后图片」之间无损切换单张游戏图片。"""
    man = load_images_manifest(proj)
    target = next((it for it in man.get("items", []) if it["id"] == img_id), None)
    if not target:
        raise ValueError("未找到指定图片条目")
    _, base_dir = _resolve_image_base(proj, game_dir)
    rel = target["rel_path"]
    dest = os.path.join(base_dir, rel.replace("/", os.sep))
    src = target.get("source") or "disk"
    prev_p = os.path.join(_previews_dir(proj), f"{img_id}.png")

    if applied:
        if not os.path.isfile(prev_p):
            raise ValueError("该图片尚未生成汉化预览图，请先翻译并重绘")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if not src.startswith("rpa:") and os.path.isfile(dest):
            bak = os.path.join(_backups_dir(proj), rel.replace("/", os.sep))
            if not os.path.isfile(bak):
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dest, bak)
        ext = os.path.splitext(dest)[1].lower()
        im = Image.open(prev_p)
        if ext in (".jpg", ".jpeg"):
            im.convert("RGB").save(dest, "JPEG", quality=92)
        elif ext == ".webp":
            im.save(dest, "WEBP", quality=92)
        else:
            im.save(dest, "PNG")
        target["applied"] = True
    else:
        if src.startswith("rpa:"):
            # Ren'Py 封包图：删掉磁盘覆盖文件即自动回退到 .rpa 原图
            if os.path.isfile(dest):
                os.remove(dest)
        else:
            bak = os.path.join(_backups_dir(proj), rel.replace("/", os.sep))
            if os.path.isfile(bak):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(bak, dest)
        target["applied"] = False

    save_images_manifest(proj, man)
    return target
