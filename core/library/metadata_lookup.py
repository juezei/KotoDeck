"""Small, bounded lookup plans. Evidence is never shared across projects."""
import re
from .batch_scrape_helpers import query_variants
from .name_parser import normalize_title_key
from .scrape_query_rules import _SINGLE_QUERY, build_scrape_query_variants


def lookup(fn, query, meta, direct=False):
    variants = [query]
    if not direct:
        if meta.get('internal_title') == query:
            variants.extend(query_variants(meta))
        variants.extend(build_scrape_query_variants(query))
    token = _SINGLE_QUERY.set(True)
    try:
        for term in list(dict.fromkeys(variants))[:3]:
            rows = fn(term)
            if rows:
                return [{**row, 'matched_query': term} for row in rows]
        return []
    finally:
        _SINGLE_QUERY.reset(token)


def transient(errors):
    return any(re.search(r'timeout|timed out|TLS|network|connection|429|\b5\d\d\b|超时|限流|网络', str(e), re.I)
               for e in errors.values())


def enrich(results, meta, errors, timeout):
    from .metadata_scraper import _http_get_json, scrape_steam_by_appid
    from .metadata_selection import project_steam_id
    unique = {}
    for row in results:
        key = row.get('source'), row.get('external_id') or row.get('cover_url') or id(row)
        unique.setdefault(key, row)
    rows = list(unique.values())
    title = normalize_title_key(meta.get('internal_title') or meta.get('original_title') or meta.get('name') or '')
    if not title:
        return rows
    budget = {'steam': 2 if meta.get('developer') and not project_steam_id(meta) else 0, 'bangumi': 2}
    for row in rows:
        source = row.get('source')
        key = str(row.get('external_id') or '')
        if (not budget.get(source) or row.get('developer') or not key.isdigit()
                or normalize_title_key(row.get('original_title') or '') != title):
            continue
        if source == 'bangumi' and not (meta.get('developer') or meta.get('steam_app_id') or row.get('title_zh')):
            continue
        budget[source] -= 1
        try:
            if source == 'steam':
                details = scrape_steam_by_appid(key, timeout=timeout)
                if details and str(details[0]['external_id']) == key:
                    row.update(details[0])
                else:
                    row['ineligible'] = '详情编号或条目类型不符'
            else:
                details = _http_get_json(f'https://api.bgm.tv/v0/subjects/{key}', timeout=timeout)
                if str(details.get('id')) != key or details.get('type') != 4:
                    continue
                for field in details.get('infobox') or []:
                    if field.get('key') == '开发' and isinstance(field.get('value'), str):
                        row['developer'] = field['value'].strip()
        except Exception as exc:
            errors[f'{source}:{key}'] = str(exc) or type(exc).__name__
    return rows
