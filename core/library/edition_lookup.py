"""Only bind an explicitly chosen Windows release of a confirmed VNDB work."""
import re
from .cover_storage import identity_snapshot
from .id_evidence import conflicts
from .metadata_selection import collect_external_ids
from .project_cache import get_cache_lock
from .scrape_matcher import extract_work_identity, parse_work_title


def release_options(meta, language='', *, release_id='', timeout=8.0):
    from .metadata_scraper import _http_post_json
    vn = (meta.get('external_ids') or {}).get('vndb', '')
    if not re.fullmatch(r'v\d+', str(vn)) or conflicts(meta):
        raise ValueError('请先核对编号并确认 VNDB 作品')
    target = extract_work_identity(meta)
    filters = ['vn', '=', ['id', '=', vn]]
    fields = 'id,title,platforms,official,patch,languages.lang,vns.id,vns.rtype,extlinks.url'
    if release_id:
        filters = ['and', ['id', '=', release_id], filters]
        fields += ',images.url,images.dims,images.type,images.languages'
    payload = dict(filters=filters, results=1 if release_id else 100, fields=fields)
    rows = []
    for page in range(1, 11):
        response = _http_post_json('https://api.vndb.org/kana/release', {**payload, 'page': page}, timeout=timeout)
        for item in response.get('results', []):
            if release_id and item['id'] != release_id:
                continue
            if (not item.get('official') or item.get('patch') is not False or 'win' not in item.get('platforms', [])
                    or not any(v['id'] == vn and v['rtype'] == 'complete' for v in item.get('vns', []))):
                continue
            languages = [lang['lang'] for lang in item['languages']]
            identity = parse_work_title(item['title'])
            if not languages or (language and language not in languages) or identity['edition'] == 'demo':
                continue
            for link in item['extlinks']:
                if match := re.match(r'https://store\.steampowered\.com/app/(\d+)(?:/|$)', link['url']):
                    site = 'steam'
                elif match := re.match(r'https://www\.dlsite\.com/[^?]+/product_id/([RVB]J\d{6,8})\.html', link['url']):
                    site = 'dlsite'
                else:
                    continue
                key = match[1]
                reason = ''
                if (target['edition'], target['sequel']) != (identity['edition'], identity['sequel']):
                    reason = '发行版与安装标题不符'
                if target['steam_app_id'] or target['rj_code']:
                    current = target['steam_app_id'] if site == 'steam' else target['rj_code']
                    if current != key:
                        reason = '商店或编号不一致'
                row = dict(vn=vn, release_id=item['id'], title=item['title'], languages=languages,
                           site=site, external_id=key, reason=reason)
                if release_id:
                    row['images'] = item.get('images') or []
                rows.append(row)
        if not response.get('more'):
            return rows
    raise ValueError('发行条目超过查询上限，需人工核对')


def select_release(proj, body):
    meta = proj.meta
    rows = release_options(meta, body.get('language', ''))
    choice = body.get('choice')
    if not choice:
        return dict(items=rows)
    if choice not in rows or choice['reason']:
        raise ValueError('发行记录变化或版本冲突，请重新查询')
    site, key = choice['site'], choice['external_id']
    ids = collect_external_ids([meta, dict(source=site, external_id=key)])
    with get_cache_lock(proj.id):
        if identity_snapshot(proj.meta) != identity_snapshot(meta):
            raise ValueError('安装已改变，请刷新')
        updates = {'steam_app_id' if site == 'steam' else 'rj_code': key}
        proj.save_meta(**updates, external_ids=ids, release_id=choice['release_id'],
                       confirmed_store_ids={**meta.get('confirmed_store_ids', {}), site: key})
    return dict(project=proj.stats(), items=rows)
