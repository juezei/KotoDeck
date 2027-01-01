"""Run the frozen Chinese library against a fresh local KotoDeck backend."""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
import uuid

from comparison_api import ComparisonAPI
from freeze import open_set
from gold_dictionary import dictionary_rows
from library_cases import BLOCKED, GROUPS, ORIGINALS, SCOPE, inventory
from recall_report import LABELS, PRIMARY, aggregate, line, save_summary
from reference import check_reference, fingerprint_id, load_json, write_json
from run_comparison import REPO, _build
from score import compare, delta

CACHE = REPO / 'cache/official-comparison/library'


def measure(reference, entries, previous=None):
    """One vote per literal source in each installation. A translation never earns a source hit."""
    expected = defaultdict(set)
    for row in reference['rows']:
        if row.get('reference_group') == 'target_only':
            continue
        options = expected[row['src']]
        if row['dst']:
            options.add(row['dst'])
        options.update(row.get('dst_variants', ()))
    if not expected:
        raise ValueError('没有可用的原文分母')
    found = {row['src']: row['dst'] for row in entries}
    if len(found) != len(entries):
        raise ValueError('API 词典分页出现重复原文')
    identity = fingerprint_id(reference)
    missing = expected.keys() - found.keys()
    hit = len(expected) - len(missing)
    paired = {src for src, options in expected.items() if options}
    result = dict(reference_id=identity, total=len(expected), hit=hit, recall=hit / len(expected),
                  missed=len(missing), target_only=sum(r.get('reference_group') == 'target_only' for r in reference['rows']),
                  rows=len(reference['rows']), extracted=len(found), outside=len(found.keys() - expected.keys()),
                  translated=len(paired), paired_hit=len(paired & found.keys()),
                  exact=sum(found.get(k) in v for k, v in expected.items()), missing=sorted(missing))
    if previous is not None:
        if previous['reference_id'] != identity:
            raise ValueError('参考集不同，无法计算增减')
        old = set(previous['missing'])
        if (len(old) != len(previous['missing']) or previous['total'] != len(expected)
                or previous['hit'] != len(expected) - len(old)
                or not old.issubset(expected)):
            raise ValueError('旧报告与分母不一致')
        result.update(gained=sorted(old - missing), lost=sorted(missing - old),
                      change_pp=100 * (hit - previous['hit']) / len(expected), before=previous['hit'],
                      before_recall=previous['hit'] / len(expected))
    return result


def details(path, reference, entries, result):
    groups = [('新增漏抓', 'lost'), ('本轮补抓', 'gained'), ('仍未抓到', 'missing')]
    locations = {}
    for row in reference['rows']:
        if row.get('reference_group') != 'target_only':
            locations.setdefault(row['src'], row)
    gained = set(result.get('gained', ()))
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['状态', '原文', '参考译文示例', '首个参考位置'])
        for label, key in groups:
            for src in result.get(key, []):
                row = locations.pop(src, None)
                if row:
                    variants = row.get('dst_variants', [])
                    example = row['dst'] or (variants[0] if variants else '')
                    writer.writerow([label, src, example, row['position']])
        for item in entries:
            if item['src'] not in locations:
                # Changed hits were already listed above. Missing keys cannot be in entries.
                if item['src'] not in gained:
                    writer.writerow(['参考范围外', item['src'], '', ''])


def _run_one(args, case, folder, build):
    start = time.monotonic()
    key = case['id']
    frozen, reference = open_set(case, args.cache, args.refresh, args.frozen)
    if any(case[k] != frozen[k] for k in ('id', 'edition', 'engine', 'source', 'title')):
        raise ValueError('当前清单和快照不是同一安装版本或来源')
    game = Path(frozen['game_dir'])
    if args.prepare:
        if not reference['rows']:
            return dict(status='pending', error=BLOCKED[key])
        sources = {r['src'] for r in reference['rows'] if r.get('reference_group') != 'target_only'}
        if not sources:
            raise ValueError('缺少可比的原文')
        return dict(status='prepared', rows=len(reference['rows']), total=len(sources))
    pointer = game.parent / 'last-run.json'
    prior = args.previous
    if prior is None and not args.baseline and pointer.is_file():
        prior = args.cache / 'runs' / load_json(pointer)['run']
    previous = load_json(prior / f'{key}.json') if prior else None
    if previous is not None and previous['reference_id'] != fingerprint_id(reference):
        raise ValueError('旧报告与当前固定参考集不匹配')
    with ComparisonAPI(args.repo, args.timeout) as api:
        observed = api.extract(game, case['engine'], positions=args.positions)
    check_reference(frozen, reference)
    entries = observed['entries']
    if not reference['rows']:
        write_json(folder / f'{key}.json', dict(reference_id=fingerprint_id(reference), entries=entries,
                                               build=build, api_version=observed['api_version'], status='pending'))
        return dict(status='pending', reference_id=fingerprint_id(reference), extracted=len(entries),
                    api_version=observed['api_version'],
                    error=f'后端提取 {len(entries)} 条，{BLOCKED[key]}')
    result = measure(reference, entries, previous)
    if frozen['reader'] == 'mtool':
        keys = {row['src'] for row in dictionary_rows(Path(frozen['reference_path']))}
        matches = keys.intersection(row['src'] for row in entries)
        result.update(mtool_total=len(keys), mtool_hit=len(matches), mtool_recall=len(matches) / len(keys))
    result['api_version'] = observed['api_version']
    result['build'] = {**build, 'api_version': observed['api_version']}
    result['run'] = folder.name
    if prior:
        result['previous'] = prior.name
        result['before_version'] = previous['build'].get('api_version')
    if args.positions:
        report = compare(reference, observed, result['build'])
        if prior and (prior / f'{key}.positions.json').exists():
            report['delta'] = delta(load_json(prior / f'{key}.positions.json'), report)
        write_json(folder / f'{key}.positions.json', report)
    details(folder / f'{key}.csv', reference, entries, result)
    result['seconds'] = round(time.monotonic() - start, 2)
    write_json(folder / f'{key}.json', result)
    if not (args.fail_on_loss and result.get('lost')):
        write_json(pointer, {'run': folder.name})
    summary = {k: v for k, v in result.items() if k not in ('missing', 'gained', 'lost', 'build')}
    summary.update(status='ok', gained=len(result.get('gained', [])), lost=len(result.get('lost', [])))
    return summary


def _evaluate(args, case, folder, build):
    key = case['id']
    record = dict(id=key, title=case['title'], engine=case['engine'], source=case['source'],
                  note=SCOPE.get(key, case['scope_note']))
    try:
        record.update(_run_one(args, case, folder, build))
    except Exception as exc:
        record.update(status='failed', error=f'{type(exc).__name__}: {exc}')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', dest='ids', help='one or more installation IDs', nargs='+')
    parser.add_argument('--jobs', type=int, choices=range(1, 5), default=1, help='number of isolated backends')
    parser.add_argument('--list', action='store_true')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--primary', action='store_true', help='only bundled Chinese and human translations')
    selection.add_argument('--originals', action='store_true', help='only the 13 installations without Chinese')
    parser.add_argument('--prepare', action='store_true', help='build missing references without a backend run')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--refresh', action='store_true', help='build a new edition from local game inputs')
    mode.add_argument('--frozen', action='store_true', help='only read existing sets')
    parser.add_argument('--positions', action='store_true', help='also compare scene positions, roles and translations')
    history = parser.add_mutually_exclusive_group()
    history.add_argument('--previous', type=Path, help='specific previous run directory')
    history.add_argument('--baseline', action='store_true', help='start a fresh comparison series, retaining old reports')
    parser.add_argument('--repo', type=Path, default=REPO)
    parser.add_argument('--cache', type=Path, default=CACHE)
    parser.add_argument('--inventory', type=Path)
    parser.add_argument('--timeout', type=float, default=3600)
    parser.add_argument('--fail-on-loss', action='store_true')
    args = parser.parse_args(argv)
    args.repo, args.cache = args.repo.resolve(), args.cache.resolve()
    if args.prepare and (args.previous or args.baseline or args.fail_on_loss or args.positions):
        parser.error('仅建库时不能指定对照选项')
    if args.previous:
        args.previous = args.previous.resolve()
        if not args.previous.is_dir():
            parser.error('找不到指定的历史结果目录')
    groups = ORIGINALS if args.originals else GROUPS
    expected = {key for group in groups.values() for key in group.values()}
    catalog = args.cache / ('originals.json' if args.originals else 'catalog.json')
    if args.frozen and not args.inventory and catalog.is_file():
        cases = load_json(catalog)
        if set(cases) != expected or any(case['id'] != key for key, case in cases.items()):
            parser.error('固定清单不完整或标识不合法')
    elif args.frozen and not args.inventory:
        parser.error(f'缺少固定清单 {catalog.name}，请先用 --prepare 建库')
    else:
        paths = [args.inventory] if args.inventory else []
        cases = inventory(*paths, originals=args.originals)
    ids = list(dict.fromkeys(k for group in args.ids for k in group)) if args.ids else list(cases)
    if unknown := set(ids).difference(cases):
        parser.error(f'unknown cases: {sorted(unknown)}')
    if args.primary:
        ids = [key for key in ids if cases[key]['source'] in PRIMARY]
        if not ids:
            parser.error('所选用例中没有内置中文或精翻')
    if args.list:
        for key in ids:
            print(key, LABELS[cases[key]['source']], cases[key]['title'])
        return 0
    if not args.frozen:
        if any(args.cache.is_relative_to(Path(c['game_dir']).resolve()) for c in cases.values()):
            parser.error('报告目录必须位于游戏目录之外')
        if args.refresh or not catalog.exists():
            write_json(catalog, {key: {k: v for k, v in case.items() if k != 'game_dir'}
                                 for key, case in cases.items()})
    build = _build(args.repo)
    run = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%SZ-') + uuid.uuid4().hex[:6]
    folder = args.cache / 'runs' / run
    folder.mkdir(parents=True)
    print(folder, flush=True)
    records = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        tasks = [pool.submit(_evaluate, args, cases[key], folder, build) for key in ids]
        for number, task in enumerate(as_completed(tasks), 1):
            record = task.result()
            records.append(record)
            records.sort(key=lambda row: ids.index(row['id']))
            print(f"[{number}/{len(ids)}]", record['id'], record['status'], line(record), flush=True)
            save_summary(folder, records, build, len(ids))
    primary = aggregate(r for r in records if r['source'] in PRIMARY)
    totals = aggregate(records)
    if primary and primary != totals:
        print(f"内置中文与精翻 {primary['hit']:,}/{primary['total']:,}（{primary['recall']:.2%}）"
              f" · 补抓 {primary['gained']:,} · 新漏 {primary['lost']:,}")
    if totals:
        print(f"合计 {totals['hit']:,}/{totals['total']:,}（{totals['recall']:.2%}）"
              f" · 补抓 {totals['gained']:,} · 新漏 {totals['lost']:,}")
    print(folder / 'summary.md')
    if any(r['status'] == 'failed' for r in records):
        return 1
    if args.fail_on_loss and any(r.get('lost') for r in records):
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
