"""按增强方案 §7.1 离线审计历史自动入库快照。运行 python scripts/audit_cover_title.py。

编号对应封面名字对照/接口测试对照报告.md（2026-12-23）和对照清单.md。
原 fixture 的 logo、sha256 是图题摘录和样图标识。经原名、清单或编号复核的
图片仅作作品级参考。译名按图题或历史报告单独核对，不推断社区共识。
observed 独立按 original_title 从测试输出/projects 提取：cover 为 meta.json
所指文件的实算摘要，title 为 title_zh，另摘录含汉字的别名和隐藏检索词。
旧快照只记录最终状态，不含候选顺序、人工确认过程或实际卡片裁切结果。
"""

import json
import sys
from collections import Counter
from pathlib import Path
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


if __name__ == '__main__':
    samples = load_samples()
    report = audit(samples)
    local = audit(replay_local_ranking(samples))
    for split, group in report.items():
        for field in ('cover', 'title'):
            group[field]['local_top3_recall'] = local[split][field]['top3_recall']
    print(json.dumps(report, ensure_ascii=False, indent=2))
