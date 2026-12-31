"""Per-project lookup evidence and measurements, independent of undo snapshots."""
from contextlib import contextmanager
from math import ceil
import time

from .cover_candidates import asset_fields, expand_cover_rows
from .http_client import count_host_requests
from .title_candidates import records_from_rows
from .title_usage import merge_collected


def split_errors(aggregate):
    # Old search providers put discussion and artwork tasks in the shared map.
    titles, covers, usage = {}, {}, {}
    for site, error in (aggregate.get('errors') or {}).items():
        if site in ('bangumi_reviews', 'bangumi_board', 'community') or site.startswith('steam_reviews_'):
            usage[site] = error
        elif site in ('bing_img', 'steamgriddb', 'vndb_release', 'cover'):
            covers[site] = error
        else:
            titles[site] = covers[site] = error
    for row in aggregate.get('results') or []:
        if isinstance(row, dict):
            titles.update(row.get('title_source_errors') or {})
    titles.update(aggregate.get('title_source_errors') or {})
    covers.update(aggregate.get('cover_source_errors') or {})
    usage.update(aggregate.get('community_source_errors') or {})
    return dict(title_source_errors=titles, cover_source_errors=covers, community_source_errors=usage)


def batch_errors(items):
    summary = dict(title_source_errors={}, cover_source_errors={}, community_source_errors={})
    for item in items:
        for channel, errors in summary.items():
            for site, error in item.get(channel, {}).items():
                errors.setdefault(site, error)
    return summary


def lookup_details(meta, aggregate, evaluation, enabled):
    """Keep actual ranking, including unverified options after the verified choices."""
    details = split_errors(aggregate)
    best = evaluation.get('best') or {}
    candidates = evaluation.get('candidates') or []
    names = records_from_rows(meta, candidates, include_usage=True)
    preferred = best.get('title_zh'), best.get('title_zh_source')
    names.sort(key=lambda item: (item['text'], item['source']) != preferred)
    saved = {item['id']: item for item in meta.get('title_candidates') or []}
    unique = {}
    for item in names:
        if item['kind'] == 'community' and item['id'] in saved:
            item['usage_evidence'] = merge_collected(saved[item['id']], item.get('usage_evidence') or [])
        unique.setdefault((item['text'], item['source'], item['external_id']), item)
        if len(unique) == 3:
            break
    details['title_top3'] = list(unique.values())
    if enabled:
        covers = {}
        rows = [*(best.get('cover_assets') or []), *expand_cover_rows(candidates), *(aggregate.get('cover_assets') or [])]
        for row in rows:
            if row.get('cover_url'):
                covers.setdefault(row['cover_url'], asset_fields(row))
                if len(covers) == 3:
                    break
        details['cover_top3'] = list(covers.values())
    else:
        details.pop('cover_source_errors')
    return details


def record_adoption(details, meta, fields):
    if 'title_zh' in fields and meta.get('title_zh'):
        details['adopted_title'] = dict(text=meta['title_zh'], source=meta.get('title_zh_source'),
                                        kind=meta.get('title_zh_kind'), language=meta.get('title_zh_locale'))
    if 'cover' in fields and meta.get('cover'):
        evidence = meta.get('cover_evidence') or {}
        details['adopted_cover'] = dict(cover_url=meta.get('cover_url_remote') or '', file=meta['cover'],
                                        cover_source=evidence.get('source') or meta.get('cover_source'),
                                        cover_external_id=evidence.get('external_id'), cover_role=evidence.get('role'),
                                        cover_release_id=evidence.get('release_id'), sha256=evidence.get('sha256'))


def _percentiles(samples):
    times = sorted(samples)
    return dict(count=len(times), p50_ms=times[ceil(len(times) * .50) - 1] if times else None,
                p95_ms=times[ceil(len(times) * .95) - 1] if times else None)


@contextmanager
def measure_project(details):
    started = time.perf_counter()
    durations = details.get('_request_ms', [])
    with count_host_requests(durations) as counts:
        try:
            yield
        finally:
            elapsed = details.get('elapsed_ms', 0) + (time.perf_counter() - started) * 1000
            for host, count in details.get('requests_by_host', {}).items():
                counts[host] = counts.get(host, 0) + count
            details.update(elapsed_ms=round(elapsed, 2), requests_by_host=counts,
                           request_timing=_percentiles(durations), _request_ms=durations)


def batch_timings(items, started):
    # Percentiles of all individual attempts, never an average of per-game percentiles.
    requests = _percentiles(ms for item in items for ms in item.pop('_request_ms', ()))
    return dict(**_percentiles(item['elapsed_ms'] for item in items), requests=requests,
                total_ms=round((time.perf_counter() - started) * 1000, 2))
