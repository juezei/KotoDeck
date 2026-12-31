"""Artwork evidence shared by cover discovery, the gallery and automatic selection."""
import re
from urllib.parse import urlsplit

AUTO_COVER_ROLES = ('主图', '商店横幅', '商店竖图', '商店大胶囊', '数字发行图', '发行版盒面')

_STEAM_FORMATS = {
    'capsule_616x353.jpg': ('商店大胶囊', 616, 353),
    'header.jpg': ('商店横幅', 460, 215),
    'library_600x900.jpg': ('商店竖图', 600, 900),
    'capsule_231x87.jpg': ('商店小胶囊', 231, 87),
}


def image_url(url, domain):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ''
        return (parsed.scheme == 'https' and parsed.username is None and parsed.port in (None, 443)
                and (host == domain or host.endswith('.' + domain)))
    except ValueError:
        return False


def steam_image_url(url, appid):
    return image_url(url, 'steamstatic.com') and bool(re.search(rf'/apps/{re.escape(appid)}/', urlsplit(url).path))


def cover_asset(url, source, external_id, role, *, width=None, height=None, release_id='', reason=''):
    return dict(cover_url=url, cover_source=source, cover_external_id=external_id, cover_role=role,
                cover_width=width, cover_height=height, cover_release_id=release_id, cover_reason=reason)


def steam_cover_assets(appid, *urls, edition=''):
    """Use known same-AppID formats and preserve published hashed paths when supplied."""
    if not re.fullmatch(r'[0-9]+', appid):
        return []
    supplied = [url for url in urls if url and steam_image_url(url, appid)]
    default = f'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/'
    root = default
    for url in supplied:
        parsed = urlsplit(url)
        if '/store_item_assets/' in parsed.path:
            root = parsed._replace(path=parsed.path.rsplit('/', 1)[0] + '/', query='', fragment='').geturl()
            break
    assets = []
    for filename, (role, width, height) in _STEAM_FORMATS.items():
        matching = next((url for url in supplied if urlsplit(url).path.endswith('/' + filename)), '')
        url = matching or root + filename
        assets.append(cover_asset(url, 'steam', appid, role, width=width, height=height))
    for url in supplied:
        if all(asset['cover_url'] != url for asset in assets):
            assets.append(cover_asset(url, 'steam', appid, '商店横幅'))
    for asset in assets:
        asset['cover_edition_title'] = edition
    return assets


def store_url_fields(url):
    """Recover store evidence for legacy direct links and CDN fallbacks only."""
    path = urlsplit(url).path
    app = re.search(r'/apps/(\d+)/', path)
    if app and steam_image_url(url, app[1]):
        for filename, (role, _, _) in _STEAM_FORMATS.items():
            stem = filename.removesuffix('.jpg')
            if re.search(rf'/{stem}(?:_\w+)?\.jpe?g$', path):
                return dict(cover_source='steam', cover_external_id=app[1], cover_role=role)
    code = re.search(r'/([RVB]J\d{6,8})_img_main\.', path, re.I)
    if code and image_url(url, 'dlsite.jp'):
        return dict(cover_source='dlsite', cover_external_id=code[1].upper(), cover_role='主图')
    return {}


def card_score(meta, asset):
    """Use format estimates in previews and measured lettering after decoding."""
    role = asset.get('cover_role')
    if role == '商店小胶囊':
        return -1
    portrait = meta.get('cover_portrait') is True
    target = 3 / 4 if portrait else 16 / 10
    width, height = asset.get('cover_width'), asset.get('cover_height')
    visible = asset.get('cover_title_visible')
    # Store capsules and fronts are designed for a title. Unknown artwork has weaker evidence.
    title = 1.0 if role in ('商店大胶囊', '商店横幅', '商店竖图', '发行版盒面') else 0.5
    if isinstance(visible, bool):
        title = float(visible)
    if not all(type(value) is int and 0 < value <= 65535 for value in (width, height)):
        return 20 * title
    ratio = width / height
    mismatch = max(ratio / target, target / ratio)
    if 'title_regions' in asset:
        from .cover_visibility import cover_layout
        regions = asset['title_regions']
        layout = cover_layout(width, height, regions, portrait=portrait, complete=bool(meta.get('cover_contain')))
        if not isinstance(visible, bool):
            title = 1.0 if regions else 0.3
        title_scale = 1 / mismatch if layout['contain'] else 1
        if layout['crop_risk'] and not meta.get('cover_contain') and mismatch <= 1.15:
            # An otherwise fillable image has to shrink to protect edge lettering.
            title_scale *= 0.7
    else:
        contain = meta.get('cover_contain') or mismatch > 1.15
        title_scale = 1 / mismatch if contain else max(0, 1 - 2 * (1 - 1 / mismatch))
    usable_width = min(width, height * target)
    orientation = 30 if (width < height) == portrait else 0
    resolution = 15 * min(usable_width / 600, 1)
    return orientation + 25 / mismatch + resolution + 30 * title * title_scale


def asset_identity(row, source):
    """Keep evidence scoped to the image, even when another row supplied the metadata."""
    same_source = not row.get('source') or source == row['source']
    external = row.get('cover_external_id') or (row.get('external_id') if same_source else '')
    external = external or (row.get('external_ids') or {}).get(source)
    if not external and source == 'dlsite':
        external = row.get('rj_code')
    if not external and source == 'steam':
        external = row.get('steam_app_id')
    edition = row.get('cover_edition_title')
    if not edition and same_source and source in ('steam', 'dlsite'):
        edition = row.get('original_title') or row.get('canonical_title')
    release = row.get('cover_release_id') or (row.get('release_id') if same_source else '')
    return str(external or ''), release or '', edition or ''


def asset_fields(row):
    source = row.get('cover_source') or row.get('source', '')
    external, release, edition = asset_identity(row, source)
    role = row.get('cover_role') or ('主图' if row.get('cover_url') else '')
    fields = cover_asset(row.get('cover_url', ''), source, external, role,
                         width=row.get('cover_width'), height=row.get('cover_height'),
                         release_id=release, reason=row.get('cover_reason', ''))
    fields.update(cover_edition_title=edition, cover_language=row.get('cover_language', ''))
    if isinstance(row.get('cover_title_visible'), bool):
        fields['cover_title_visible'] = row['cover_title_visible']
    return fields


def _scoped_assets(row):
    for asset in row['cover_assets']:
        if isinstance(row.get('cover_title_visible'), bool) and asset.get('cover_url') == row.get('cover_url'):
            yield {'cover_title_visible': row['cover_title_visible'], **asset}
        else:
            yield asset


def ranked_candidate(meta, row):
    """Manual lists retain all options, including images excluded from automatic use."""
    if row.get('cover_assets'):
        assets = sorted(_scoped_assets(row), key=lambda asset: card_score(meta, asset), reverse=True)
        result = dict(row, cover_assets=assets)
        result.pop('cover_title_visible', None)
        return {**result, **asset_fields({**result, **assets[0]})}
    if row.get('cover_url'):
        return {**row, **asset_fields(row)}
    return row


def expand_cover_rows(rows):
    for row in rows:
        if row.get('cover_assets'):
            base = dict(row)
            base.pop('cover_title_visible', None)
            for asset in _scoped_assets(row):
                yield {**base, **asset}
        else:
            yield row
