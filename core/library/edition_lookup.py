"""Only bind an explicitly chosen Windows release of a confirmed VNDB work."""
import re
from .cover_storage import identity_snapshot
from .id_evidence import conflicts
from .metadata_selection import collect_external_ids
from .project_cache import get_cache_lock
from .scrape_matcher import extract_work_identity, parse_work_title
from .store_provenance import STORE_FIELDS, id_sources


def _store_links(item):
    links = {}
    for link in item.get('extlinks') or []:
        url = link.get('url') or ''
        if match := re.fullmatch(r'https://store\.steampowered\.com/app/([1-9][0-9]*)(?:/[^?#]*)?(?:[?#].*)?', url):
            site = 'steam'
        elif match := re.fullmatch(r'https://www\.dlsite\.com/[\w-]+/work/=/product_id/([RVB]J[0-9]{6,8})\.html(?:[?#].*)?', url):
            site = 'dlsite'
        else:
            continue
        links.setdefault((site, match[1]), url)
    return links


def _related_releases(row, rows):
    # 发行名只消除明确的下载渠道后缀。不同发行号保留为线索，不能共用商店身份。
    def edition(title):
        return re.sub(r'\s*-\s*Download Edition$', '', title, flags=re.I).strip().casefold()

    return [dict(release_id=other['release_id'], site=other['site'], external_id=other['external_id'],
                 title=other['title'], languages=other['languages'], url=other['url'],
                 relation='same_release' if row['release_id'] == other['release_id'] else 'related')
            for other in rows if other['site'] != row['site'] and other['compatible']
            and (other['release_id'] == row['release_id'] or (
                edition(other['title']) == edition(row['title']) and set(row['languages']).intersection(other['languages'])
            ))]


def release_options(meta, language='', *, release_id='', timeout=8.0):
    from .metadata_scraper import _http_post_json
    vn = (meta.get('external_ids') or {}).get('vndb', '')
    if not re.fullmatch(r'v\d+', str(vn)) or conflicts(meta):
        raise ValueError('请先核对编号并确认 VNDB 作品')
    target = extract_work_identity(meta)
    known = collect_external_ids([meta])
    for site, value in (meta.get('confirmed_store_ids') or {}).items():
        if value and known.setdefault(site, value) != value:
            raise ValueError('已确认编号与商店记录冲突，请先核对编号')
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
            if (not re.fullmatch(r'r[0-9]+', str(item.get('id'))) or item.get('official') is not True
                    or item.get('patch') is not False or 'win' not in item.get('platforms', [])
                    or not any(v['id'] == vn and v['rtype'] == 'complete' for v in item.get('vns', []))):
                continue
            languages = [lang['lang'] for lang in item['languages']]
            identity = parse_work_title(item['title'])
            if not languages or (language and language not in languages) or not identity['base']:
                continue
            if identity['edition'] in ('demo', 'ost') or re.search(r'\b(?:demo|trial|prologue|dlc)\b|体験版|体验版|试玩版', item['title'], re.I):
                continue
            links = _store_links(item)
            ambiguous = len(links) != len({site for site, key in links})
            for (site, key), url in links.items():
                reason = ''
                if (target['edition'], target['sequel']) != (identity['edition'], identity['sequel']):
                    reason = '发行版与安装标题不符'
                elif ambiguous or any(known.get(s) and known[s] != value for s, value in links):
                    reason = '同站编号冲突'
                compatible = not reason
                if compatible and not known.get(site) and any(known.get(s) for s in STORE_FIELDS):
                    if not any((s, known.get(s)) in links for s in STORE_FIELDS):
                        reason = '其他商店发行号，需独立核验'
                row = dict(vn=vn, release_id=item['id'], title=item['title'], languages=languages,
                           site=site, external_id=key, reason=reason, compatible=compatible, url=url)
                if release_id:
                    row['images'] = item.get('images') or []
                rows.append(row)
        if not response.get('more'):
            if not release_id:
                for row in rows:
                    if not row['reason']:
                        row['release_links'] = _related_releases(row, rows)
                        row['installation'] = meta.get('active_installation_id', '')
                        row['installation_revision'] = meta.get('installation_revision', 0)
            return rows
    raise ValueError('发行条目超过查询上限，需人工核对')


def select_release(proj, body, *, catalog=None):
    meta = proj.meta
    rows = release_options(meta, body.get('language', ''))
    submitted = body.get('choice')
    if not submitted:
        return dict(items=rows)
    # 老客户端仅保留原有字段。以本次重新获取的发行记录写入，逐项核对客户端带回的证据。
    required = {'vn', 'release_id', 'site', 'external_id', 'title', 'languages', 'reason'}
    if not isinstance(submitted, dict) or not required.issubset(submitted):
        raise ValueError('请重新查询并选择发行记录')
    choice = next((row for row in rows if not row['reason'] and all(
        key in row and row[key] == value for key, value in submitted.items()
    )), None)
    if not choice:
        raise ValueError('发行记录变化或版本冲突，请重新查询')
    site, key = choice['site'], choice['external_id']
    ids = {**meta['external_ids'], site: key}
    with get_cache_lock(proj.id):
        current = proj.meta
        if (identity_snapshot(current) != identity_snapshot(meta)
                or current.get('installation_revision') != meta.get('installation_revision')
                or extract_work_identity(current) != extract_work_identity(meta)):
            raise ValueError('安装已改变，请刷新')
        field = STORE_FIELDS[site]
        sources = id_sources(meta)
        sources[field] = dict(site=site, value=key, source='vndb', kind='release', method='confirmed',
                              external_id=choice['vn'], release_id=choice['release_id'], url=choice['url'])
        updates = {field: key, 'id_sources': sources, 'release_links': choice['release_links']}
        if catalog is not None:
            catalog.check_project_ids(dict(meta, **updates, external_ids=ids))
        proj.save_meta(**updates, external_ids=ids, release_id=choice['release_id'],
                       confirmed_store_ids={**meta.get('confirmed_store_ids', {}), site: key})
    return dict(project=proj.stats(), items=rows)
