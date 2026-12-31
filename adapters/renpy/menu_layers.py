"""Read literal Ren'Py main-menu layers without executing scripts or loading saves."""
import io
import re

from .rpyc_reader import read_rpa_member

_ADD = re.compile(r'''add\s+["']([^"'\n]+)["'](?:\s+at\s+(.+))?''')
_PAN = re.compile(r'Pan\(\(0, 0\), \(0, (\d{1,5})\), [\d.]+, repeat=True\)')
_TILE = re.compile(
    r'image\s+(\w+)\s*=\s*im\.Composite\(\s*\((\d{1,5}), (\d{1,5})\),'
    r'\s*\(0, 0\), "([^"\n]+)",\s*\(0, (\d{1,5})\), "\4"\)'
)


def _block(source, header):
    matches = list(re.finditer(r'(?m)^' + header + r':$', source))
    if len(matches) != 1:
        return []
    lines = []
    for line in source[matches[0].end():].splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            break
        lines.append(line)
    return lines


def _layers(menu):
    """Accept a single pair or both backgrounds of a flag-dependent pair."""
    lines = [line for line in menu if not line.strip().startswith(('style_prefix ', 'tag '))]
    if not lines:
        return
    indent = len(lines[0]) - len(lines[0].lstrip())
    direct = [line.strip() if len(line) - len(line.lstrip()) == indent else '' for line in lines]
    if len(lines) >= 2 and all(_ADD.fullmatch(line) for line in direct[:2]):
        count, backgrounds = 2, [direct[0]]
    elif (len(lines) >= 5 and re.fullmatch(r'if persistent\.\w+:', direct[0]) and direct[2] == 'else:'
          and not direct[1] and not direct[3] and _ADD.fullmatch(direct[4])):
        count, backgrounds = 5, [lines[1].strip(), lines[3].strip()]
    else:
        return
    if any(line.lstrip().startswith('add ') for line in lines[count:]):
        return
    title = _ADD.fullmatch(direct[count - 1])
    for background in backgrounds:
        if match := _ADD.fullmatch(background):
            yield match.groups(), title.groups(), count == 5


def _alignment(transform, source):
    if not transform:
        return (0., 0.)
    if not re.fullmatch(r'\w+', transform):
        return None
    body = _block(source, rf'transform {transform}')
    if not body:
        return None
    # Only a fixed position and an optional fade to fully opaque are reproducible.
    if len(body) > 1 and (len(body) != 3 or not re.fullmatch(r'alpha 0(?:\.0)?', body[1].strip())
                         or not re.fullmatch(r'(?:linear|easein|ease) [\d.]+ alpha 1(?:\.0)?', body[2].strip())):
        return None
    match = re.fullmatch(r'(?:xanchor [\d.]+ yanchor [\d.]+ )?xalign (0\.\d+|1\.0) yalign (0\.\d+|1\.0)',
                         body[0].strip())
    return tuple(map(float, match.groups())) if match else None


def _render(background, title, size, alignment, tile_height):
    from PIL import Image
    width, height = size
    with Image.open(io.BytesIO(background)) as base, Image.open(io.BytesIO(title)) as layer:
        if (base.size != (width, tile_height or height) or base.height < height
                or base.width * base.height > 16_000_000 or layer.width > width or layer.height > height):
            return
        canvas = base.crop((0, 0, width, height)).convert('RGBA')
        logo = layer.convert('RGBA')
        if canvas.getchannel('A').getextrema()[0] < 255 or logo.getchannel('A').getextrema() != (0, 255):
            return
        left = round((width - logo.width) * alignment[0])
        top = round((height - logo.height) * alignment[1])
        canvas.alpha_composite(logo, (left, top))
        result = io.BytesIO()
        canvas.convert('RGB').save(result, 'PNG')
        return result.getvalue()


def renpy_menu_composites(path, screens, titles, limit):
    """Read members of one archive only. Pan previews use the initial viewport."""
    from PIL import Image

    def script(name):
        data = screens if name == 'screens.rpy' else read_rpa_member(path, name, limit=2 << 20)
        return '\n'.join(line.split('#', 1)[0].rstrip() for line in (data or b'').decode('utf-8-sig').splitlines())

    try:
        screen = script('screens.rpy')
        layers = list(_layers(_block(screen, r'screen main_menu(?:\(\))?')))
        if not layers:
            return
        options = script('options.rpy')
        definitions = screen + '\n' + script('script.rpy')
    except UnicodeError:
        return
    dimensions = re.findall(r'(?m)^define config\.screen_(width|height)\s*=\s*(\d{3,4})$', options)
    if len(dimensions) != 2 or len(dict(dimensions)) != 2:
        return
    size = tuple(int(dict(dimensions)[axis]) for axis in ('width', 'height'))
    if size[0] * size[1] > 8_500_000:
        return
    for (background, effect), (title, transform), conditional in layers:
        if title not in titles or (alignment := _alignment(transform, definitions)) is None:
            continue
        tile_height = None
        if effect:
            pan = _PAN.fullmatch(effect)
            tiles = [tile for tile in _TILE.finditer(definitions) if tile[1] == background]
            if not pan or len(tiles) != 1:
                continue
            tile = tiles[0]
            tile_height = int(pan[1])
            if (int(tile[2]), int(tile[3]), int(tile[5])) != (size[0], 2 * tile_height, tile_height):
                continue
            background = tile[4]
        data = read_rpa_member(path, background, limit=limit)
        if not data:
            continue
        try:
            raw = _render(data, titles[title], size, alignment, tile_height)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        if raw and len(raw) <= limit:
            yield background, title, raw, conditional or bool(effect)
