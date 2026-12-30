"""Release-bound image discovery that never supplies title or identity metadata."""
import json
import re
from urllib.error import HTTPError
from urllib.request import Request

from core.common import load_json
from core.storage_paths import get_settings_path
from .cover_candidates import card_score, cover_asset, image_url
from .http_client import host_concurrency_slot, pooled_direct_request, run_source_tasks, source_circuit
from .id_evidence import conflicts


def _vndb_cover(meta, timeout):
    from .edition_lookup import release_options
    rid = meta.get('release_id')
    vn = (meta.get('external_ids') or {}).get('vndb')
    rows = release_options(meta, release_id=rid, timeout=timeout)
    confirmed = meta.get('confirmed_store_ids') or {}
    match = next((row for row in rows if not row['reason'] and confirmed.get(row['site']) == row['external_id']), None)
    if not match:
        raise ValueError('发行版与当前已确认商店编号不一致')
    assets = []
    for image in match['images']:
        url = image.get('url') or ''
        role = {'dig': '数字发行图', 'pkgfront': '发行版盒面'}.get(image.get('type'))
        if not role or not image_url(url, 'vndb.org'):
            continue
        dims = image.get('dims') or []
        width, height = dims if len(dims) == 2 else (None, None)
        asset = cover_asset(url, 'vndb', vn, role, width=width, height=height,
                            release_id=rid, reason='已核验 VNDB Windows 完整发行版')
        languages = image.get('languages') or []
        asset['cover_language'] = '/'.join(lang for lang in languages if isinstance(lang, str))
        assets.append({**asset, 'cover_edition_title': match['title']})
    return sorted(assets, key=lambda asset: card_score(meta, asset), reverse=True)[:6]


def _grid_json(path, key, timeout):
    from urllib.request import HTTPRedirectHandler, build_opener
    from .metadata_scraper import USER_AGENT

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    req = Request('https://www.steamgriddb.com/api/v2/' + path,
                  headers={'Authorization': 'Bearer ' + key, 'User-Agent': USER_AGENT, 'Accept': 'application/json'})
    with host_concurrency_slot(req.full_url):
        raw = pooled_direct_request(req, timeout=timeout, max_bytes=1 << 20)
        if raw is None:
            with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                data = response.read(1 << 20)
        else:
            data = raw[0]
    return json.loads(data)


def _grid_cover(meta, key, timeout):
    binding = str(meta.get('steamgriddb_game_id') or '')
    appid = str((meta.get('confirmed_store_ids') or {}).get('steam') or '')
    if re.fullmatch(r'[0-9]{1,12}', binding):
        path, identifier = f'grids/game/{binding}', binding
    elif re.fullmatch(r'[0-9]{1,12}', appid):
        path, identifier = f'grids/steam/{appid}', f'steam:{appid}'
    else:
        return []
    try:
        payload = _grid_json(path, key, timeout)
    except HTTPError as exc:
        if exc.code == 404:
            return []
        if exc.code == 429:
            source_circuit.trip('steamgriddb', 60)
            raise ValueError('SteamGridDB 限流（429）') from None
        raise ValueError(f'SteamGridDB 不可用（HTTP {exc.code}）') from None
    except Exception:
        raise ValueError('SteamGridDB 请求失败') from None
    if not isinstance(payload, dict) or payload.get('success') is not True or not isinstance(payload.get('data'), list):
        raise ValueError('SteamGridDB 响应无效')
    assets = []
    for image in payload['data']:
        if not isinstance(image, dict) or image.get('nsfw') or image.get('humor'):
            continue
        url = image.get('url') or ''
        if not image_url(url, 'steamgriddb.com'):
            continue
        asset = cover_asset(url, 'steamgriddb', str(image.get('id') or identifier), '社区封面',
                            width=image.get('width'), height=image.get('height'),
                            reason=f'已绑定作品 {binding}' if binding else f'已核验 Steam AppID {appid}')
        assets.append(asset)
    return sorted(assets, key=lambda asset: card_score(meta, asset), reverse=True)[:8]


def lookup_cover_channels(meta, sources, timeout):
    """Detached rows are cover-only. SteamGridDB art always requires a user selection."""
    tasks, assets, errors = {}, [], {}
    blocked = conflicts(meta)
    if 'vndb' in sources and re.fullmatch(r'r[0-9]+', str(meta.get('release_id') or '')) and not blocked:
        tasks['vndb_release'] = lambda: _vndb_cover(meta, timeout)
    if 'steamgriddb' in sources:
        key = str(load_json(get_settings_path(), {}).get('steamgriddb_api_key') or '').strip()
        if not key:
            errors['steamgriddb'] = '未配置'
        elif blocked or not (meta.get('steamgriddb_game_id') or (meta.get('confirmed_store_ids') or {}).get('steam')):
            errors['steamgriddb'] = '待核验 Steam AppID 或明确绑定作品'
        else:
            tasks['steamgriddb'] = lambda: _grid_cover(meta, key, timeout)
    run_source_tasks(tasks, assets, errors)
    return assets, errors


def merge_release_art(meta, rows, assets):
    """Attach edition art to the already bound work while keeping its unscoped main image visible."""
    edition_art = [asset for asset in assets if asset['cover_source'] == 'vndb']
    if not edition_art:
        return rows
    vn = (meta.get('external_ids') or {}).get('vndb')
    cover = edition_art[0]
    ids = {site: value for site, value in (meta.get('confirmed_store_ids') or {}).items() if value}
    return [dict(source='vndb', external_id=vn, original_title=cover['cover_edition_title'], developer=meta.get('developer', ''),
                 external_ids=ids, cover_url=cover['cover_url'], cover_assets=edition_art,
                 release_id=cover['cover_release_id'], cover_only=True), *rows]
