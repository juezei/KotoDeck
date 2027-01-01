"""Summaries for exact, per-installation source recall."""
from collections import Counter
import csv

from reference import write_json

LABELS = {'official': '内置', 'human_translation': '精翻', 'localized': '改版', 'script': '仅原文',
          'mtool': 'MTool', 'original': '无中文'}
PRIMARY = ('official', 'human_translation')
STATUS = {'ok': '已对照', 'failed': '执行失败', 'pending': '待核分母', 'prepared': '已建库'}
COLUMNS = {
    'id': '用例', 'title': '游戏', 'engine': '引擎', 'source': '来源', 'status': '状态', 'total': '参考原文',
    'hit': '命中', 'recall': '抓取率', 'before': '上轮命中', 'before_recall': '上轮抓取率',
    'change_pp': '变化(百分点)', 'gained': '补抓',
    'lost': '新漏', 'missed': '未抓', 'extracted': '后端唯一原文', 'outside': '参考范围外',
    'translated': '有参考译文的原文', 'paired_hit': '其中原文命中', 'exact': '参考译文命中', 'target_only': '仅译文位置',
    'mtool_hit': 'MTool 键命中', 'mtool_total': 'MTool 键总数', 'mtool_recall': 'MTool 词典覆盖率', 'note': '参考范围',
    'error': '说明', 'reference_id': '参考集指纹', 'previous': '比较轮次',
    'api_version': '后端版本', 'before_version': '上轮后端版本',
}


def line(record):
    if record['status'] == 'prepared':
        return f"已建库 {record['rows']} 个位置 / {record['total']} 条唯一原文"
    if record['status'] != 'ok':
        return record['error']
    change = f"{record['change_pp']:+.3f} pp" if 'change_pp' in record else '首测'
    return f"{record['hit']}/{record['total']} ({record['recall']:.2%}) {change} +{record['gained']} -{record['lost']}"


def aggregate(rows):
    batch = [r for r in rows if r['status'] == 'ok']
    if not batch:
        return {}
    totals = {field: sum(r[field] for r in batch) for field in ('total', 'hit', 'missed', 'gained', 'lost')}
    totals.update(count=len(batch), recall=totals['hit'] / totals['total'])
    paired = sum(r.get('translated', 0) for r in batch)
    if paired:
        paired_hit = sum(r['paired_hit'] for r in batch)
        totals.update(paired_total=paired, paired_hit=paired_hit, paired_recall=paired_hit / paired)
    matched = [r for r in batch if 'before' in r]
    if matched:
        total = sum(r['total'] for r in matched)
        prior = sum(r['before'] for r in matched)
        current = sum(r['hit'] for r in matched)
        totals.update(compared=len(matched), compared_total=total, before=prior, before_recall=prior / total,
                      compared_recall=current / total,
                      change_pp=100 * (current - prior) / total)
    return totals


def _rate(stats):
    text = f"{stats['hit']:,}/{stats['total']:,}（{stats['recall']:.2%}）"
    if 'change_pp' in stats:
        text += (f" · 同分母 {stats['compared']} 款 {stats['before_recall']:.2%} → {stats['compared_recall']:.2%}，"
                 f"{stats['change_pp']:+.3f} 个百分点"
                 f" · 补抓 {stats['gained']:,} · 新漏 {stats['lost']:,}")
    return text


def dictionary_stats(records):
    batch = [r for r in records if r.get('mtool_total')]
    if not batch:
        return {}
    total = sum(r['mtool_total'] for r in batch)
    hit = sum(r['mtool_hit'] for r in batch)
    return dict(count=len(batch), total=total, hit=hit, recall=hit / total)


def primary_engines(records):
    rows = [r for r in records if r['source'] in PRIMARY and r['status'] == 'ok']
    return {engine: aggregate(r for r in rows if r['engine'] == engine)
            for engine in sorted({r['engine'] for r in rows})}


def report_text(records, build, folder, planned):
    counts = Counter(x['status'] for x in records)
    versions = sorted({r['api_version'] for r in records if r.get('api_version')})
    version = ', '.join(versions)
    title = '无中文样本' if all(r['source'] == 'original' for r in records) else '中文'
    lines = [f'# KotoDeck {title}抓取率', '',
             f"{folder.name} · 后端 {version} {build.get('git_head') or '本地源码'} · 源码指纹 {build['python_source_sha256'][:12]}", '',
             f"进度 {len(records)}/{planned}，已对照 {counts['ok']}，待核 {counts['pending']}，"
             f"执行失败 {counts['failed']}，仅建库 {counts['prepared']}。", '']
    overall = aggregate(records)
    primary = aggregate(r for r in records if r['source'] in PRIMARY)
    if primary:
        lines.extend([f"**内置中文与精翻 · {primary['count']} 款**　{_rate(primary)}", ''])
        if 'paired_total' in primary:
            lines.extend([f"其中有参考译文的原文命中 {primary['paired_hit']:,}/{primary['paired_total']:,}"
                          f"（{primary['paired_recall']:.2%}）。", ''])
    prior = {r['previous'] for r in records if 'previous' in r}
    if prior:
        baseline = next(iter(prior)) if len(prior) == 1 else '各安装上轮成功结果，轮次见 summary.csv'
        versions = sorted({r['before_version'] for r in records if r.get('before_version')})
        lines.extend([f"比较基准为 {', '.join(versions)} {baseline}。", ''])
    if overall:
        if overall != primary:
            lines.extend([f"**全部可对照样本 · {overall['count']} 款**　{_rate(overall)}", ''])
        lines.extend([
            '抓取率 = 后端词典精确命中的参考原文数 ÷ 独立参考原文数。按安装去重，按句数加权。',
            '每款只统计已列明的资源。仅有译文的位置、分母待核与执行失败的项目均不计入。',
            '点击游戏名可查看漏抓、补抓与范围外明细。变化单位为百分点。',
            '控制符、空白、分行及过滤规则变化均可能引起精确命中变化。', '',
        ])
    engines = primary_engines(records)
    if len(engines) > 1:
        lines.extend(['## 内置中文与精翻按后端引擎统计', '',
                      '| 引擎 | 款数 | 命中/分母 | 抓取率 | 变化 | 补抓 | 新漏 | 未抓 |',
                      '|---|---:|---:|---:|---:|---:|---:|---:|'])
        for engine, stats in sorted(engines.items(), key=lambda item: -item[1]['missed']):
            change = f"{stats['change_pp']:+.3f}" if 'change_pp' in stats else '首测'
            lines.append(f"| {engine} | {stats['count']} | {stats['hit']:,}/{stats['total']:,} | "
                         f"{stats['recall']:.2%} | {change} | {stats['gained']:,} | {stats['lost']:,} | "
                         f"{stats['missed']:,} |")
        lines.append('')
    for group, label in LABELS.items():
        batch = [r for r in records if r['status'] == 'ok' and r['source'] == group]
        if not batch:
            continue
        lines.extend([f'## {label} · {len(batch)} 款 · {_rate(aggregate(batch))}', '',
                      '| 游戏与明细 | 参考范围 | 命中/分母 | 上轮 | 抓取率 | 变化 | 补抓 | 新漏 | 未抓 | 范围外 |',
                      '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|'])
        for r in sorted(batch, key=lambda r: (r['recall'], r['id'])):
            change = f"{r['change_pp']:+.3f}" if 'change_pp' in r else '首测'
            before = f"{r['before_recall']:.2%}" if 'before_recall' in r else '—'
            title = r['title'].replace('|', r'\|')
            if r['id'].startswith('scarlet-'):
                title += ' ' + r['id'].split('-')[-1]
            lines.append(f"| [{title}]({r['id']}.csv) | {r['note']} | {r['hit']}/{r['total']} | "
                         f"{before} | {r['recall']:.2%} | {change} | {r['gained']} | {r['lost']} | "
                         f"{r['missed']} | {r['outside']} |")
        lines.append('')
    dictionaries = dictionary_stats(records)
    if dictionaries:
        lines.extend([f"## MTool 词典键覆盖 · {dictionaries['count']} 款 · {_rate(dictionaries)}", '',
                      '同一次 API 提取，单独对照外部词典。部分安装已将原文替换成中文。', '',
                      '| 用例 | 词典命中/分母 | 覆盖率 |', '|---|---:|---:|'])
        for r in records:
            if r.get('mtool_total'):
                lines.append(f"| {r['id']} | {r['mtool_hit']}/{r['mtool_total']} | {r['mtool_recall']:.2%} |")
        lines.append('')
    for status in ('pending', 'failed', 'prepared'):
        subset = [r for r in records if r['status'] == status]
        if subset:
            lines.extend([f'## {STATUS[status]}', ''])
            lines.extend(f"- {r['title']}（{r['id']}） · {line(r)}" for r in subset)
            lines.append('')
    return '\n'.join(lines)


def save_summary(folder, records, build, planned):
    data = dict(build=build, planned=planned, records=records, overall=aggregate(records),
                primary=aggregate(r for r in records if r['source'] in PRIMARY),
                primary_engines=primary_engines(records),
                dictionaries=dictionary_stats(records),
                groups={k: aggregate(r for r in records if r['source'] == k) for k in LABELS})
    write_json(folder / 'summary.json', data)
    (folder / 'summary.md').write_text(report_text(records, build, folder, planned), encoding='utf-8')
    with (folder / 'summary.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(COLUMNS.values())
        for record in records:
            row = dict(record, source=LABELS[record['source']], status=STATUS[record['status']])
            for key in ('recall', 'before_recall', 'mtool_recall'):
                if key in row:
                    row[key] = f"{row[key]:.4%}"
            writer.writerow(row.get(field, '') for field in COLUMNS)
