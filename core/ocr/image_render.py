"""Font selection and rendering translated text on images."""
import io
import os

from PIL import Image, ImageDraw, ImageFont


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
