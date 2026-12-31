"""Local OCR line bounds, fallback stroke detection and card crop geometry."""
import io

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from core.ocr.native_bridge import is_native_bridge_configured, native_ocr_bytes


def _ocr_regions(image):
    """The bridge returns x/y/width/height in pixels. Keep only boxes, never OCR text."""
    if min(image.size) < 96 or not is_native_bridge_configured():
        return []
    preview = io.BytesIO()
    image.save(preview, 'PNG')
    result = native_ocr_bytes(preview.getvalue(), timeout=1.0)
    if not result or result.get('error'):
        return []
    boxes = []
    for line in result.get('lines', []):
        if not isinstance(line, dict) or not str(line.get('text') or '').strip():
            continue
        rect = line.get('box')
        if not isinstance(rect, list) or len(rect) != 4 or any(type(n) is not int for n in rect):
            continue
        x, y, w, h = rect
        if x < 0 or y < 0 or min(w, h) <= 0 or x + w > image.width + 1 or y + h > image.height + 1:
            continue
        boxes.append([max(0, x - 2) / image.width, max(0, y - 2) / image.height,
                      min(image.width, x + w + 2) / image.width, min(image.height, y + h + 2) / image.height])
    return [[round(n, 5) for n in box] for box in boxes[:16]]


def _stroke_density(gray, grid, dx, dy):
    # Count strong transitions two pixels apart. Exclude the wrapped border.
    edge = ImageChops.difference(gray, ImageChops.offset(gray, dx, dy))
    edge.paste(0, (0, 0, dx or gray.width, dy or gray.height))
    return edge.point(lambda value: 255 if value >= 58 else 0).resize(grid, Image.Resampling.BOX)


def _groups(cells):
    # Nearby glyphs share a cluster in the smoothed density map.
    while cells:
        stack = [cells.pop()]
        group = []
        while stack:
            x, y = stack.pop()
            group.append((x, y))
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in cells:
                    cells.remove(neighbor)
                    stack.append(neighbor)
        yield group


def detect_title_regions(raw: bytes) -> list[list[float]]:
    """Return padded [left, top, right, bottom] fractions, or [] for unknown art."""
    with Image.open(io.BytesIO(raw)) as image:
        image.thumbnail((448, 448), Image.Resampling.LANCZOS)
        rgba = ImageOps.exif_transpose(image).convert('RGBA')
    gray = Image.new('L', rgba.size, 128)
    gray.paste(rgba.convert('L'), mask=rgba.getchannel('A'))
    boxes = _ocr_regions(gray)
    cols, rows = grid = (max(1, gray.width // 8), max(1, gray.height // 8))
    horizontal = _stroke_density(gray, grid, 2, 0)
    vertical = _stroke_density(gray, grid, 0, 2)
    # Both axes must show repeated strokes. A single border is insufficient.
    density = ImageChops.darker(horizontal, vertical).filter(ImageFilter.BoxBlur(1))
    stats = ImageStat.Stat(density)
    # Uniform texture (including noise) lacks a distinct concentration of lettering.
    if stats.stddev[0] < max(4, stats.mean[0] * 0.35):
        return boxes
    threshold = max(18, stats.mean[0] + 1.3 * stats.stddev[0])
    cells = {(i % cols, i // cols) for i, value in enumerate(density.tobytes()) if value > threshold}
    regions = []
    for group in _groups(cells):
        xs, ys = zip(*group)
        width, height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if min(width, height) < 2 or max(width, height) < 5 or len(group) < max(10, width * height * 0.25):
            continue
        # Allow for outlines and the less dense first and last characters.
        box = [max(0, min(xs) - 2) / cols, max(0, min(ys) - 2) / rows,
               min(cols, max(xs) + 3) / cols, min(rows, max(ys) + 3) / rows]
        regions.append((len(group), [round(coord, 5) for coord in box]))
    return boxes + [box for _, box in sorted(regions, reverse=True)[:6]]


def _valid_region(box):
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    if not all(type(value) in (float, int) for value in box):
        return False
    left, top, right, bottom = box
    return 0 <= left < right <= 1 and 0 <= top < bottom <= 1


def cover_layout(width, height, regions, *, portrait=False, complete=False):
    """Model object-position 50% 35%. Unknown boundaries favor the whole image."""
    # A partial set of title boxes cannot establish a safe crop for old artwork.
    if not isinstance(regions, (list, tuple)) or not all(map(_valid_region, regions)):
        regions = ()
    target = 3 / 4 if portrait else 16 / 10
    ratio = width / height
    dx = max(0, 1 - target / ratio)
    dy = max(0, 1 - ratio / target)
    risk = any(left < dx * 0.5 or right > 1 - dx * 0.5 or top < dy * 0.35 or bottom > 1 - dy * 0.65
               for left, top, right, bottom in regions)
    mismatch = max(target / ratio, ratio / target)
    contain = complete or risk or mismatch > 1.15 or (not regions and mismatch > 1)
    return {'contain': contain, 'crop_risk': risk}
