"""按增强方案 §7.1 离线审计历史自动入库快照。运行 python scripts/audit_cover_title.py。

编号对应封面名字对照/接口测试对照报告.md（2026-12-23）和对照清单.md。
原 fixture 的 logo、sha256 是图题摘录和样图标识。经原名、清单或编号复核的
图片仅作作品级参考。译名按图题或历史报告单独核对，不推断社区共识。
observed 独立按 original_title 从测试输出/projects 提取：cover 为 meta.json
所指文件的实算摘要，title 为 title_zh，另摘录含汉字的别名和隐藏检索词。
旧快照只记录最终状态，不含候选顺序、人工确认过程或实际卡片裁切结果。
指定 --cold cold.json --warm warm.json 时按固定保留集计分。
"""

import argparse
import json
import re
import sys
from collections import Counter
from math import ceil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.library.batch_scrape_helpers import _clean_scrape_query, rank_metadata_results_for_project
from core.library.catalog import GameCatalog
from core.library.metadata_scraper import search_metadata

FIXTURE = Path(__file__).resolve().parents[1] / 'tests/fixtures/metadata/cover_title_samples.json'
SPLITS = ('dev', 'holdout')


def load_samples() -> list[dict]:
    rows = json.loads(FIXTURE.read_text(encoding='utf-8'))
    for row in rows:
        # 只解读已复核的标签，预测完全取自 observed。
        row['cover_answers'] = [row['sha256']] if row['cover_review'] else None
    return rows


def replay_local_ranking(rows):
    """用归档目录名查询已填充的临时名称库。仅评估当前本地找回能力。"""
    with TemporaryDirectory() as root:
        catalog = GameCatalog(str(Path(root) / 'game_catalog.db'))
        digests = {}
        for row in rows:
            # original 和 url 与归档 meta.json 的 original_title、cover_url_remote 一致。
            snapshot = row['observed']
            catalog.upsert_work(canonical_title=row['original'], title_zh=snapshot.get('title') or '',
                                aliases=snapshot.get('aliases'), cover_url=row['url'], source='local_project')
            digests[row['url']] = snapshot['cover']
        replay = []
        for row in rows:
            target = {'name': row['observed']['folder']}
            query, rj = _clean_scrape_query(target)
            result = search_metadata(query, rj_code=rj, sources=['local'], catalog=catalog, target_meta=target)
            if result['errors']:
                raise ValueError(result['errors'])
            ranked = rank_metadata_results_for_project(target, result['results'])
            replay.append({**row, 'observed': {
                'cover_candidates': [digests[c['cover_url']] for c in ranked if c.get('cover_url')],
                'title_candidates': [c['title_zh'] for c in ranked if c.get('title_zh')],
            }})
    return replay


def metric(hits: int, denominator: int, missing: int = 0) -> dict:
    """缺失观测时保留已知命中数和应测分母，避免将缺失计成零命中。"""
    return {
        'hits': hits if denominator > missing else None,
        'denominator': denominator,
        'missing': missing,
        'rate': hits / denominator if denominator and not missing else None,
    }


def diagnostics(rows: list[dict], field: str) -> dict:
    blanks = Counter()
    for row in rows:
        observed = row['observed']
        if field in observed and observed[field] is None:
            reason = observed.get(field + '_blank_reason', 'unrecorded')
            if field == 'title' and observed.get('search_title_zh'):
                reason = 'search_only'
            blanks[reason] += 1
    result = {'blank_reasons': dict(blanks)}
    if field == 'cover':
        types = Counter(image=0, icon=0, template=0, blank=0)
        damage = []
        for row in rows:
            observed = row['observed']
            if 'cover' in observed:
                default = 'image' if observed['cover'] else 'blank'
                types[observed.get('cover_type', default)] += 1
            if observed.get('card_title_damage') is not None:
                damage.append(observed['card_title_damage'])
        result['cover_types'] = dict(types)
        result['card_title_damage'] = metric(sum(damage), len(damage))
    else:
        hits = Counter(official=0, confirmed_community=0, alias=0, search_title_zh=0)
        for row in rows:
            answers = row['title_answers']
            if not answers:
                continue
            observed = row['observed']
            if observed.get('title') in answers:
                hits[observed.get('title_kind', 'unattributed')] += 1
            if any(alias in answers for alias in observed.get('aliases', [])):
                hits['alias'] += 1
            if observed.get('search_title_zh') in answers:
                hits['search_title_zh'] += 1
        result['title_hits'] = dict(hits)
    return result


def score(rows: list[dict], field: str) -> dict:
    """None 表示无真值，[] 表示明确应留空。缺失观测键与实测空值分开。"""
    positives = negatives = top3_hits = missing_rank = 0
    writes = correct = missing_auto = 0
    wrong_ids = []
    unknown_ids = []
    unjudged_writes = []
    for row in rows:
        answers = row[field + '_answers']
        observed = row['observed']
        value = observed.get(field)
        if value is not None:
            writes += 1
        if answers is None:
            unknown_ids.append(row['id'])
            if value is not None:
                unjudged_writes.append(row['id'])
            continue
        if not isinstance(answers, list) or any(not isinstance(a, str) or not a.strip() for a in answers):
            raise ValueError(f"Invalid {field} answers for {row['id']}")
        if answers:
            positives += 1
            candidates = observed.get(field + '_candidates')
            if candidates is None:
                missing_rank += 1
            elif not isinstance(candidates, list):
                raise ValueError(f"Invalid {field} ranking for {row['id']}")
            elif any(item in answers for item in candidates[:3]):
                top3_hits += 1
            if field not in observed:
                missing_auto += 1
        else:
            negatives += 1
        if value is not None:
            if value in answers:
                correct += 1
            else:
                wrong_ids.append(row['id'])

    return {
        'positive': positives,
        'negative': negatives,
        'unknown': len(unknown_ids),
        'unknown_ids': unknown_ids,
        'top3_recall': metric(top3_hits, positives, missing_rank),
        'auto_precision': metric(correct, writes, len(unjudged_writes)),
        'judged_auto_precision': metric(correct, writes - len(unjudged_writes)),
        'auto_coverage': metric(correct, positives, missing_auto),
        'unjudged_write_ids': unjudged_writes,
        'wrong_write_ids': wrong_ids,
        **diagnostics(rows, field),
    }


def audit(rows: list[dict]) -> dict:
    seen_ids = set()
    seen_works = set()
    for row in rows:
        work = row['original'].strip().casefold()
        if not work or work in seen_works or row['id'] in seen_ids:
            raise ValueError(f"Empty or repeated work: {row['id']}")
        if row['split'] not in SPLITS:
            raise ValueError(f"Invalid split: {row['id']}")
        seen_ids.add(row['id'])
        seen_works.add(work)

    report = {}
    for split in ('all', *SPLITS):
        group = rows if split == 'all' else [row for row in rows if row['split'] == split]
        report[split] = {
            'works': len(group),
            'cover': score(group, 'cover'),
            'title': score(group, 'title'),
        }
    return report


def _report_rows(report):
    if not isinstance(report, dict):
        raise ValueError('Expected a JSON object containing a batch or preview report')
    if 'preview' in report or 'result' in report:
        report = report.get('preview', report.get('result'))
    if not isinstance(report, dict):
        raise ValueError('Missing batch or preview payload')
    mode, key = ('batch', 'details') if 'details' in report else ('preview', 'items')
    rows = report.get(key)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f'Expected an array of report rows in {key}')
    return mode, rows, report.get('timing')


def _work_keys(row):
    snapshot = row['observed']
    return (row['id'], row['original'], snapshot['folder'], PurePosixPath(snapshot['source']).parent.name)


def _match_rows(samples, rows):
    # Match exact project identifiers or original names. Candidate identities are predictions.
    keys = {}
    for sample in samples:
        for key in _work_keys(sample):
            normalized = key.strip().casefold()
            if keys.setdefault(normalized, sample['id']) != sample['id']:
                raise ValueError(f'Ambiguous holdout identifier: {key}')
    matched, unmatched, project_ids = {}, [], set()
    for row in rows:
        pid = row.get('project_id')
        if not isinstance(pid, str) or not pid.strip() or pid in project_ids:
            raise ValueError(f'Missing or repeated report project_id: {pid!r}')
        project_ids.add(pid)
        outcome = row.get('title_outcome')
        title_name = outcome.get('name') if isinstance(outcome, dict) else None
        identifiers = (pid, row.get('name'), title_name)
        ids = {keys[value.strip().casefold()] for value in identifiers
               if isinstance(value, str) and value.strip().casefold() in keys}
        if not ids:
            unmatched.append(pid)
            continue
        if len(ids) != 1 or next(iter(ids)) in matched:
            raise ValueError(f'Ambiguous or repeated holdout match: {pid}')
        matched[ids.pop()] = row
    return matched, unmatched


def _value(record, field):
    if not isinstance(record, dict):
        return None
    value = record.get('sha256' if field == 'cover' else 'text')
    if not isinstance(value, str) or not value.strip():
        return None
    if field == 'cover':
        # Compare explicitly recorded bytes only. A URL cannot attest to their digest.
        return value.lower() if re.fullmatch(r'[0-9a-fA-F]{64}', value) else None
    return value.strip()


def _batch_observation(row, mode):
    observed = {}
    fields = row.get('fields') or []
    if not isinstance(fields, list):
        raise ValueError(f"Invalid applied fields for {row['project_id']}")
    outcome = row.get('title_outcome')
    title_reason = outcome.get('reason') if isinstance(outcome, dict) else None
    for field, applied_field in (('cover', 'cover'), ('title', 'title_zh')):
        ranking = row.get(field + '_top3')
        if isinstance(ranking, list):
            observed[field + '_candidates'] = [_value(record, field) for record in ranking[:3]]
        if mode != 'batch':
            continue
        adopted = row.get('adopted_' + field)
        value = _value(adopted, field)
        reason = row.get('cover_reason') if field == 'cover' else title_reason
        if value is not None:
            observed[field] = value
            if field == 'title' and adopted.get('kind'):
                observed['title_kind'] = adopted['kind']
        elif adopted is not None or applied_field in fields or (field == 'cover' and row.get('cover_status') == 'applied'):
            observed[field + '_unknown_write'] = True
        elif row.get('status') in ('updated', 'skipped', 'needs_confirm') or (
            row.get('status') == 'failed' and isinstance(row.get('fields'), list)
        ):
            observed[field] = None
            if reason:
                observed[field + '_blank_reason'] = reason
    return observed


def _batch_score(rows, field):
    # Use the historical scorer for fully known observations, then count known writes with missing values.
    report = score(rows, field)
    missing_rank, missing_write, unjudged = [], [], []
    for row in rows:
        observed = row['observed']
        answers = row[field + '_answers']
        if answers:
            ranking = observed.get(field + '_candidates')
            if ranking is None or (None in ranking and not any(value in answers for value in ranking)):
                missing_rank.append(row['id'])
            if field not in observed:
                missing_write.append(row['id'])
        if observed.get(field + '_unknown_write') or (answers is None and observed.get(field) is not None):
            unjudged.append(row['id'])
    hits = report['top3_recall']['hits'] or 0
    correct = report['auto_coverage']['hits'] or 0
    precision = report['judged_auto_precision']
    report.update(
        top3_recall=metric(hits, report['positive'], len(missing_rank)), missing_top3_ids=missing_rank,
        auto_precision=metric(correct, precision['denominator'] + len(unjudged), len(unjudged)),
        auto_coverage=metric(correct, report['positive'], len(missing_write)), missing_write_ids=missing_write,
        unjudged_write_ids=unjudged,
    )
    return report


def _milliseconds(value):
    return value if type(value) in (int, float) and 0 <= value < float('inf') else None


def _batch_timing(matched, timing, all_rows_matched):
    measured = {sid: ms for sid, row in matched.items() if (ms := _milliseconds(row.get('elapsed_ms'))) is not None}
    samples = sorted(measured.values())
    timing = timing if isinstance(timing, dict) else {}
    # The API exports request percentiles for the whole batch, without individual request durations.
    requests = timing.get('requests')
    if all_rows_matched and timing.get('count') == len(matched) and isinstance(requests, dict):
        requests = {key: requests.get(key) for key in ('count', 'p50_ms', 'p95_ms')}
    else:
        requests = None
    return {
        'count': len(samples), 'p50_ms': samples[ceil(len(samples) * .50) - 1] if samples else None,
        'p95_ms': samples[ceil(len(samples) * .95) - 1] if samples else None,
        'requests': requests,
        'missing_elapsed_ids': [sid for sid in matched if sid not in measured],
    }


def _audit_batch_report(samples, payload):
    mode, rows, timing = _report_rows(payload)
    matched, unmatched = _match_rows(samples, rows)
    scored = []
    missing = []
    for sample in samples:
        sid = sample['id']
        row = matched.get(sid)
        if row is None:
            missing.append(sid)
        scored.append({**sample, 'observed': _batch_observation(row, mode) if row is not None else {}})
    return {
        'mode': mode, 'matched_works': len(matched), 'missing_work_ids': missing, 'unmatched_project_ids': unmatched,
        'cover': _batch_score(scored, 'cover'), 'title': _batch_score(scored, 'title'),
        'timing': _batch_timing(matched, timing, not unmatched),
    }


def audit_batch_reports(cold, warm):
    samples = [row for row in load_samples() if row['split'] == 'holdout']
    if len(samples) != 11:
        raise ValueError('Expected the fixed 11-work holdout')
    return {'works': len(samples), 'cold': _audit_batch_report(samples, cold), 'warm': _audit_batch_report(samples, warm)}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Offline audit of archived snapshots or two batch/preview JSON reports.',
        epilog='Report rows match by project ID or exact original name. Preview rows have no write observations.',
    )
    parser.add_argument('--cold', type=Path, help='Cold batch or preview JSON')
    parser.add_argument('--warm', type=Path, help='Warm batch or preview JSON')
    args = parser.parse_args(argv)
    if bool(args.cold) != bool(args.warm):
        parser.error('--cold and --warm must be supplied together')
    if args.cold:
        try:
            cold = json.loads(args.cold.read_text(encoding='utf-8-sig'))
            warm = json.loads(args.warm.read_text(encoding='utf-8-sig'))
            report = audit_batch_reports(cold, warm)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    else:
        samples = load_samples()
        report = audit(samples)
        local = audit(replay_local_ranking(samples))
        for split, group in report.items():
            for field in ('cover', 'title'):
                group[field]['local_top3_recall'] = local[split][field]['top3_recall']
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
