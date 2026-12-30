"""Artwork evidence shared by cover discovery, the gallery and automatic selection."""
import re
from urllib.parse import urlsplit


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


def steam_cover_assets(appid, *urls):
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
    filenames = {
        'capsule_616x353.jpg': ('商店大胶囊', 616, 353),
        'header.jpg': ('商店横幅', 460, 215),
        'library_600x900.jpg': ('商店竖图', 600, 900),
        'capsule_231x87.jpg': ('商店小胶囊', 231, 87),
    }
    assets = []
    for filename, (role, width, height) in filenames.items():
        matching = next((url for url in supplied if urlsplit(url).path.endswith('/' + filename)), '')
        url = matching or root + filename
        assets.append(cover_asset(url, 'steam', appid, role, width=width, height=height))
    for url in supplied:
        if all(asset['cover_url'] != url for asset in assets):
            assets.append(cover_asset(url, 'steam', appid, '商店横幅'))
    return assets


def expand_cover_rows(rows):
    for row in rows:
        if row.get('cover_assets'):
            for asset in row['cover_assets']:
                yield {**row, **asset}
        else:
            yield row
