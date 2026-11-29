"""游戏图片 OCR 扫描、双引擎识别（Windows 原生离线 OCR + Vision LLM）、自适应重绘与无损替换还原。"""
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

from adapters.renpy.adapter import resolve_renpy_game_dir
from adapters.renpy.rpyc_reader import IMG_EXTS, list_rpa_images, read_rpa_member
from adapters.rpgmaker.adapter import resolve_rm_dirs
from core.common import load_json, save_json
from core.llm import _http_json, get_llm_adapter
from core.translator import translate_runtime_texts

RE_FOREIGN = re.compile(r"[A-Za-z]{2,}|[\u3040-\u30ff\uac00-\ud7af]")
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
UI_HINT_RE = re.compile(
    r"(^|/)(gui|ui|menu|menus|button|buttons|btn|title|titles1|titles2|pictures|system|"
    r"screen|screens|hud|phone|map|maps|note|notes|book|sign|card|cards|icon|logo|banner|text|help|tutorial)",
    re.I,
)

WIN_OCR_PS = r"""
param([string]$InJson, [string]$OutJson)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engine = $null
try {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    foreach ($pref in @('en-US','en-GB','ja-JP','ko-KR')) {
        $hit = $langs | Where-Object { $_.LanguageTag -eq $pref } | Select-Object -First 1
        if ($hit) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($hit); break }
    }
} catch {}
if (-not $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

$paths = Get-Content -LiteralPath $InJson -Raw -Encoding UTF8 | ConvertFrom-Json
if ($paths -is [string]) { $paths = @($paths) }
$results = @()

foreach ($p in $paths) {
    $entry = [ordered]@{ path = $p; text = ''; lines = @() }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $entry.text = $res.Text
        $lines = @()
        foreach ($ln in $res.Lines) {
            $minX = 1e9; $minY = 1e9; $maxX = 0; $maxY = 0
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                if ($r.X -lt $minX) { $minX = $r.X }
                if ($r.Y -lt $minY) { $minY = $r.Y }
                if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
            }
            if ($maxX -gt $minX -and $maxY -gt $minY) {
                $lines += [ordered]@{
                    text = $ln.Text
                    box = @([int][Math]::Floor($minX), [int][Math]::Floor($minY), [int][Math]::Ceiling($maxX - $minX), [int][Math]::Ceiling($maxY - $minY))
                }
            }
        }
        $entry.lines = $lines
        $stream.Dispose()
    } catch {
        $entry.error = $_.Exception.Message
    }
    $results += $entry
}

$results | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $OutJson -Encoding UTF8
"""


def _find_cn_font():
    for fp in (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ):
        if os.path.exists(fp):
            return fp
    return None


def win_ocr_files(file_paths):
    """使用 Windows 10/11 原生离线 OCR 批量识别图片文字与精确坐标框（无黑窗、零额外模型）。"""
    if not file_paths:
        return {}
    out_map = {}
    with tempfile.TemporaryDirectory(prefix="nt_ocr_") as td:
        ps_path = os.path.join(td, "ocr.ps1")
        in_path = os.path.join(td, "in.json")
        out_path = os.path.join(td, "out.json")
        with open(ps_path, "w", encoding="utf-8") as f:
            f.write(WIN_OCR_PS)
        with open(in_path, "w", encoding="utf-8") as f:
            json.dump([os.path.abspath(p) for p in file_paths], f, ensure_ascii=False)

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path, "-InJson", in_path, "-OutJson", out_path],
            capture_output=True,
            text=True,
            timeout=max(60, len(file_paths) * 2),
            creationflags=flags,
        )
        if os.path.exists(out_path):
            raw = load_json(out_path, [])
            if isinstance(raw, dict):
                raw = [raw]
            for it in raw:
                if isinstance(it, dict) and it.get("path"):
                    out_map[os.path.abspath(it["path"])] = {
                        "text": it.get("text") or "",
                        "lines": it.get("lines") or [],
                    }
    return out_map


def win_ocr_bytes(img_bytes):
    """对内存中的图片字节运行 Windows 原生离线 OCR。"""
    with tempfile.TemporaryDirectory(prefix="nt_ocr1_") as td:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        # 过小的图放大 2 倍提升 OCR 准确率，坐标后续再按比例还原
        scale = 2 if (im.width < 320 or im.height < 120) else 1
        if scale > 1:
            im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
        p = os.path.join(td, "img.png")
        im.save(p, "PNG")
        res = win_ocr_files([p]).get(os.path.abspath(p), {"text": "", "lines": []})
        if scale > 1:
            for ln in res.get("lines", []):
                b = ln.get("box")
                if isinstance(b, list) and len(b) == 4:
                    ln["box"] = [int(v / scale) for v in b]
        return res


def vision_ocr_translate(img_bytes, cfg, glossary_hint=""):
    """调用多模态大模型（OpenAI / Claude / Gemini / Ollama）直接识图并翻译为自然中文。"""
    b64 = base64.b64encode(img_bytes).decode("ascii")
    prompt = (
        f"{glossary_hint}请识别这张游戏图片中的所有外文文字，并翻译为自然流畅的简体中文。\n"
        "请严格返回 JSON 对象：{\"ocr_text\":\"识别出的原文（多行用换行分隔）\",\"translated\":\"对应中文译文（多行用换行分隔）\"}，不要输出多余说明。"
    )
    proto = (cfg.get("protocol") or "openai").lower()
    ad = get_llm_adapter(cfg)
    headers = ad._headers()
    timeout = min(int(cfg.get("timeout") or 35), 40)

    if proto == "anthropic":
        body = {
            "model": ad.model,
            "max_tokens": 1024,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                    {"type": "text", "text": prompt},
                ],
            }],
        }
        data = _http_json(f"{ad.api_base}/messages", method="POST", body=body, headers=headers, timeout=timeout, retries=2)
        raw = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    elif proto == "gemini":
        url = f"{ad.api_base}/models/{ad.model}:generateContent?key={ad.api_key}"
        body = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                    {"text": prompt},
                ],
            }],
            "generationConfig": {"temperature": 0.2},
        }
        data = _http_json(url, method="POST", body=body, headers=headers, timeout=timeout, retries=2)
        raw = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    else:
        body = {
            "model": ad.model,
            "temperature": 0.2,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }],
        }
        data = _http_json(f"{ad.api_base}/chat/completions", method="POST", body=body, headers=headers, timeout=timeout, retries=2)
        raw = data["choices"][0]["message"]["content"]

    m = re.search(r"\{[\s\S]*\}", raw or "")
    if m:
        try:
            obj = json.loads(m.group(0))
            return {"ocr_text": obj.get("ocr_text", ""), "translated": obj.get("translated", ""), "engine": "vision"}
        except Exception:
            pass
    return {"ocr_text": "", "translated": (raw or "").strip(), "engine": "vision"}


def _median_rgb(pixels):
    if not pixels:
        return (24, 30, 42)
    rs = sorted(p[0] for p in pixels)
    gs = sorted(p[1] for p in pixels)
    bs = sorted(p[2] for p in pixels)
    mid = len(pixels) // 2
    return (rs[mid], gs[mid], bs[mid])


def _sample_border_bg(img_rgb, x1, y1, x2, y2):
    w, h = img_rgb.size
    top_px, bot_px = [], []
    for x in range(max(0, x1 - 2), min(w, x2 + 2), max(1, (x2 - x1) // 24)):
        for dy in (1, 2, 3):
            if y1 - dy >= 0:
                top_px.append(img_rgb.getpixel((x, y1 - dy)))
            if y2 + dy < h:
                bot_px.append(img_rgb.getpixel((x, y2 + dy)))
    if not top_px and not bot_px:
        for y in range(max(0, y1), min(h, y2), max(1, (y2 - y1) // 10)):
            if x1 - 2 >= 0:
                top_px.append(img_rgb.getpixel((x1 - 2, y)))
            if x2 + 2 < w:
                bot_px.append(img_rgb.getpixel((x2 + 2, y)))
    c_top = _median_rgb(top_px or bot_px)
    c_bot = _median_rgb(bot_px or top_px)
    return c_top, c_bot


def _pick_fg_color(img_rgb, x1, y1, x2, y2, bg_rgb):
    w, h = img_rgb.size
    best_dist, best_c = -1, None
    sx = max(1, (x2 - x1) // 18)
    sy = max(1, (y2 - y1) // 10)
    for y in range(max(0, y1), min(h, y2), sy):
        for x in range(max(0, x1), min(w, x2), sx):
            c = img_rgb.getpixel((x, y))
            d = abs(c[0] - bg_rgb[0]) + abs(c[1] - bg_rgb[1]) + abs(c[2] - bg_rgb[2])
            if d > best_dist:
                best_dist, best_c = d, c
    if best_c and best_dist > 110:
        return best_c
    lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
    return (248, 250, 252) if lum < 140 else (20, 24, 32)


def _wrap_cn_text(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return [text]
    lines, cur = [], ""
    for ch in text:
        if cur and draw.textlength(cur + ch, font=font) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines or [text]


def _fit_font(draw, text, font_path, box_w, box_h, scale=1.0):
    hi = max(11, int(box_h * 0.88 * scale))
    lo = 10
    best = (ImageFont.truetype(font_path, lo) if font_path else ImageFont.load_default(), [text], lo)
    while lo <= hi:
        mid = (lo + hi) // 2
        fnt = ImageFont.truetype(font_path, mid) if font_path else ImageFont.load_default()
        lines = _wrap_cn_text(draw, text, fnt, max(16, box_w))
        line_h = int(mid * 1.18)
        total_h = line_h * len(lines)
        max_lw = max((draw.textlength(l, font=fnt) for l in lines), default=0)
        if total_h <= box_h * 1.15 and max_lw <= box_w * 1.05:
            best = (fnt, lines, mid)
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def render_translated_image(img_bytes, lines, mode="erase", font_scale=1.0):
    """根据 OCR 坐标框与译文重绘中文图片，返回 PNG 字节。"""
    src_im = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    rgb_ref = src_im.convert("RGB")
    overlay = Image.new("RGBA", src_im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    base_draw = ImageDraw.Draw(src_im)
    font_path = _find_cn_font()
    w, h = src_im.size

    for ln in (lines or []):
        dst = (ln.get("dst") or "").strip()
        box = ln.get("box")
        if not dst or not isinstance(box, list) or len(box) != 4:
            continue
        x, y, bw, bh = [int(v) for v in box]
        if bw < 6 or bh < 6:
            continue
        pad = 2
        x1, y1 = max(0, x - pad), max(0, y - pad)
        x2, y2 = min(w - 1, x + bw + pad), min(h - 1, y + bh + pad)

        if mode == "banner":
            draw.rounded_rectangle([x1 - 2, y1 - 2, x2 + 2, y2 + 2], radius=min(8, max(3, bh // 4)), fill=(12, 18, 30, 215))
            fg = (248, 250, 252, 255)
            stroke_c = (0, 0, 0, 200)
        else:
            c_top, c_bot = _sample_border_bg(rgb_ref, x1, y1, x2, y2)
            bg_mid = ((c_top[0] + c_bot[0]) // 2, (c_top[1] + c_bot[1]) // 2, (c_top[2] + c_bot[2]) // 2)
            span = max(1, y2 - y1)
            for yy in range(y1, y2 + 1):
                t = (yy - y1) / span
                rc = int(c_top[0] + (c_bot[0] - c_top[0]) * t)
                gc = int(c_top[1] + (c_bot[1] - c_top[1]) * t)
                bc = int(c_top[2] + (c_bot[2] - c_top[2]) * t)
                base_draw.line([(x1, yy), (x2, yy)], fill=(rc, gc, bc, 255))
            fg_rgb = _pick_fg_color(rgb_ref, x1, y1, x2, y2, bg_mid)
            fg = (*fg_rgb, 255)
            lum = 0.299 * fg_rgb[0] + 0.587 * fg_rgb[1] + 0.114 * fg_rgb[2]
            stroke_c = (15, 20, 30, 180) if lum > 130 else (255, 255, 255, 160)

        fnt, wrapped, fsize = _fit_font(draw, dst, font_path, max(16, x2 - x1), max(12, y2 - y1), scale=font_scale)
        line_h = int(fsize * 1.15)
        total_h = line_h * len(wrapped)
        cy = y1 + max(0, ((y2 - y1) - total_h) // 2)
        for wl in wrapped:
            lw = draw.textlength(wl, font=fnt)
            cx = x1 + max(0, ((x2 - x1) - lw) / 2)
            draw.text((cx, cy), wl, font=fnt, fill=fg, stroke_width=1 if fsize >= 14 else 0, stroke_fill=stroke_c)
            cy += line_h

    out_im = Image.alpha_composite(src_im, overlay)
    buf = io.BytesIO()
    out_im.save(buf, format="PNG")
    return buf.getvalue()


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
