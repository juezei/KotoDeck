"""Replay static source windows offline. Example (from the repository root):

    python scripts/audit_text.py --samples <authorized-copies> --wolf-data <W3-Data>
    python scripts/audit_text.py --replay-reports

Use the isolated layout from tests/test_story_sources.py. Each sample scores
all outputs within its audited scope, without source-text deduplication.
Only counts and fixed sample aliases leave the temporary project.
Structure scores use independently labelled source positions. Each position
is correct (hits), wrong, unknown (blank/conflicting) or missing. A pending
metric (待验) has no denominator. Unlabelled rows still count for text.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapters import get_adapter
from core.common import get_token_regex, load_json
from core.project import Project
from scripts.audit_kirikiri import KINDS
from scripts.text_audit_sources import SAMPLE_MAP, Position, annotations, report_windows, targets

# Names relative to the authorized test collection, never installation paths.
SAMPLES = {
    'butterfly': ('renpy', 'renpy-butterfly-soup/ButterflySoup-2.20-pc'),
    'charlie': ('renpy', 'renpy8-charlies-trial/TheCharliesTrial-1.0-linux'),
    'digital': ('renpy', 'renpy-old-digital/game'),
    'cube': ('rpgmaker', 'rpgmv-3dcube/game'),
    'witch': ('rpgmaker_rgss', 'rpgvx-witchhouse'),
    'sky': ('tyrano', 'tyrano-sky-above/The_Sky_Above_portuguese'),
    'wolf': ('wolf', None),
    'may_sky': ('nscripter', 'nscripter-maysky/game'),
}


def _position(entry, scene=None):
    scene = scene or {}
    source = entry.get('source')
    if not isinstance(source, dict):
        source = entry.get('location') or {}
    name = entry.get('file') or source.get('file') or scene['file']
    identifier = str(entry.get('id', ''))
    node = entry.get('node', source.get('node'))
    address = entry.get('position')
    if address is None:
        address = node if node is not None else entry.get('line', identifier)
    address = str(address)
    kind = entry.get('kind') or entry.get('type') or 'unknown'
    # RGSS retains the historical cache key in text. Score the reader's physical lines.
    text = entry['text']
    if name.endswith(('.rvdata', '.rvdata2', '.rxdata')) and kind == 'dialogue':
        text = entry.get('dialogue_text') or text
    speaker = entry.get('speaker_id') if entry.get('speaker_known', True) else None
    if speaker == '@anonymous':
        speaker = None
    branch = entry.get('branch', source.get('branch'))
    segment = entry.get('segment', entry.get('segment_id'))
    choice = re.search(r'#c(\d+)$', identifier)
    if name.endswith(('.rvdata', '.rvdata2', '.rxdata', '.json')) and node is not None:
        scene_id = entry.get('scene_id') or scene.get('scene_id') or scene.get('id')
        if scene_id:
            address = f'{scene_id}:{node}'
        if choice or kind == 'choice':
            ordinal = int(choice[1]) if choice else branch
            if ordinal is not None:
                address += f'#{ordinal}'
            if branch is None and name.endswith('.json'):
                branch = ordinal
        elif name.endswith('.rvdata') and kind == 'dialogue' and segment is None:
            # A VX 101 is followed by one 401 command per physical line.
            end = int(node) + text.count('\n') + 1
            segment = f'{node}:{end}'
    elif name.endswith(('.mps', 'CommonEvent.dat')):
        parameter = source.get('parameter')
        if choice or parameter is not None:
            address += '#' + (choice[1] if choice else str(parameter))
        if kind == 'choice' and branch is None:
            branch = parameter
        event, page = source.get('event_id'), source.get('page')
        if event is not None and page is not None:
            segment = f'ev{event}_p{page}'
            if scene.get('event_id', event) != event or scene.get('page', page) != page:
                segment = None
    elif name.endswith('.js') and name.startswith('tyrano/'):
        address = identifier.partition(':')[2].partition(':')[0] or address
    elif name.endswith('.rpy'):
        if '#' in identifier:
            address += '#' + identifier.rsplit('#', 1)[1]
        if kind == 'dialogue' and address.isdecimal() and segment is None:
            end = entry.get('end_line', int(address) + entry['text'].count('\n'))
            segment = f'{address}:{end}'
    if source.get('branch') is not None and source['branch'] != branch:
        branch = None
    return Position(name, address, kind, text, speaker, segment, branch)


def preview_positions(preview):
    starts = {}
    for segment in preview.get('segments', []):
        for line in range(segment['line'], segment['end_line'] + 1):
            if line in starts:
                raise ValueError('overlapping preview segments')
            starts[line] = str(segment['line'])
    for row in preview['rows']:
        speaker = 'name:' + row['speaker'] if row.get('speaker') else None
        kind = 'dialogue' if speaker else 'narration'
        yield Position(row['file'], str(row['line']), kind, row['text'], speaker, starts.get(row['line']))


def outputs(sample, game, scratch):
    engine, _ = SAMPLES[sample]
    if sample == 'may_sky':
        yield from preview_positions(get_adapter(engine).preview(game))
        return
    if sample == 'wolf':
        names = [SAMPLE_MAP] if game.is_file() else annotations('wolf').keys()
        for name in names:
            copy = scratch / 'sample' / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            source = game if game.is_file() else game / name.removeprefix('Data/')
            shutil.copyfile(source, copy)
        game = scratch / 'sample'
    yield from extracted_positions(engine, game, scratch)


def extracted_positions(engine, game, scratch):
    project = Project('audit', projects_dir=scratch / 'projects')
    project.save_meta(engine=engine, game_dir=str(game))
    get_adapter(engine).extract(project, str(game))
    for scene in load_json(project.contexts_path)['scenes']:
        for entry in scene['entries']:
            yield _position(entry, scene)
        # Reading-only numeric choices also have positions. Their original
        # command and option index identify them independently of output order.
        for entry in scene.get('literal_choices', []):
            yield _position(dict(entry, kind='choice'), scene)
    for entry in load_json(project.ui_path)['items']:
        yield _position(entry)


def ratio(hits, total, threshold):
    rate = hits / total if total else None
    passed = rate >= threshold if total else None
    status = 'pending' if not total else ('passed' if passed else 'failed')
    return {'hits': hits, 'total': total, 'rate': rate, 'passed': passed, 'status': status}


def metrics_for(hits, targets_by_kind, outputs_by_kind):
    metrics = {}
    for kind in sorted(set(KINDS) | targets_by_kind.keys() | outputs_by_kind.keys()):
        metrics[kind] = {
            'precision': ratio(hits[kind], outputs_by_kind[kind], .98),
            'recall': ratio(hits[kind], targets_by_kind[kind], .95),
        }
    return metrics


STRUCTURE_THRESHOLDS = {'speaker_id': .98, 'segment': 1, 'branch': 1}


def structure_metrics(counts):
    result = {}
    for field, threshold in STRUCTURE_THRESHOLDS.items():
        values = counts[field]
        result[field] = {
            **ratio(values['hits'], values['total'], threshold),
            'wrong': values['wrong'], 'unknown': values['unknown'], 'missing': values['missing'],
        }
    return result


def structure_label(row, field):
    value = getattr(row, field)
    if isinstance(value, str) and not value.strip():
        return None
    return value


def score_structure(gold, produced):
    counts = defaultdict(Counter)
    for key, source in gold.items():
        rows = produced.get(key)
        for field in STRUCTURE_THRESHOLDS:
            label = structure_label(source, field)
            if label is None:
                continue
            values = counts[field]
            values['total'] += 1
            if not rows:
                values['missing'] += 1
                continue
            # A duplicate cannot vote twice or resolve conflicting evidence.
            observed = {structure_label(row, field) for row in rows}
            if len(observed) != 1 or None in observed:
                values['unknown'] += 1
            elif label in observed:
                values['hits'] += 1
            else:
                values['wrong'] += 1
    return structure_metrics(counts)


def score(expected, actual, engine):
    # Match exact occurrences before diagnosing unmatched rows. A duplicate
    # cannot hide a missing occurrence of the same text on another branch.
    expected = list(expected)
    gold = {p[:2]: p for p in expected}
    if not gold or len(gold) != len(expected):
        raise ValueError('empty or ambiguous reference window')
    produced = defaultdict(list)
    outputs_by_kind = Counter()
    for row in actual:
        produced[row[:2]].append(row)
        outputs_by_kind[row.kind] += 1
    errors = {'duplicates': 0, 'extra': 0, 'wrong_kind': 0, 'wrong_text': 0,
              'control_damage': 0, 'line_join': 0, 'ocr': None}
    hits = Counter()
    rx = get_token_regex('rpgmaker' if engine == 'rpgmaker_rgss' else engine)
    for key, rows in produced.items():
        errors['duplicates'] += len(rows) - 1
        source = gold.get(key)
        if source is None:
            errors['extra'] += 1
            continue
        controls = rx.findall(source.text)
        errors['control_damage'] += sum(rx.findall(p.text) != controls for p in rows)
        if any(row.kind == source.kind and row.text == source.text for row in rows):
            hits[source.kind] += 1
        else:
            candidate = next((p for p in rows if p.text == source.text), rows[0])
            errors['wrong_kind'] += candidate.kind != source.kind
            errors['wrong_text'] += candidate.text != source.text
            if source.text != candidate.text and ('\n' in source.text or '\n' in candidate.text):
                errors['line_join'] += source.text.replace('\n', '') == candidate.text.replace('\n', '')
    missing = gold.keys() - produced.keys()
    errors['missing'] = len(missing)
    errors['controls_missing'] = sum(bool(rx.search(gold[key].text)) for key in missing)
    errors['multiline_missing'] = sum('\n' in gold[key].text for key in missing)
    targets_by_kind = Counter(p.kind for p in expected)
    return {
        'metrics': metrics_for(hits, targets_by_kind, outputs_by_kind),
        'structure': score_structure(gold, produced),
        'errors': errors,
        'control_positions': sum(bool(rx.search(p.text)) for p in expected),
    }


def audit(sample, game):
    engine, _ = SAMPLES[sample]
    expected = targets(sample, game)
    with TemporaryDirectory() as temp:
        rows = list(outputs(sample, game, Path(temp)))
    result = {'engine': engine, 'mode': 'preview' if sample == 'may_sky' else 'static'}
    if sample == 'digital':
        # Only message/last_message commands have independent labels. Include
        # any misclassified output on those lines, as well as extra messages.
        locations = {p[:2] for p in expected}
        selected = [p for p in rows if p.kind == 'system' or p[:2] in locations]
        result['outside_window'] = len(rows) - len(selected)
        rows = selected
    if sample == 'wolf':
        commands = [p for p in expected if p.kind != 'ui']
        command_rows = [p for p in rows if p.file.endswith(('.mps', 'CommonEvent.dat'))]
        result['all_commands'] = score(commands, command_rows, engine)['metrics']
        result['scope'] = 'SampleMapA' if game.is_file() else 'W3'
        nonlexical = {(name, address) for name, window in annotations(sample).items()
                      if game.is_dir() or name == SAMPLE_MAP for address in window.get('nonlexical', [])}
        result['nonlexical'] = len(nonlexical)
        expected = [p for p in expected if p[:2] not in nonlexical]
        if game.is_dir():
            result['ui_location'] = 'file + first distinct ordinal or repeated byte offset'
            ui = [p.text for p in expected if p.kind == 'ui']
            result['ui_repeated_positions'] = len(ui) - len(set(ui))
    return {**result, **score(expected, rows, engine)}


def by_engine(report):
    grouped = defaultdict(list)
    for sample, result in report.items():
        grouped[result['engine']].append(sample)
    summary = {}
    for engine, samples in grouped.items():
        hits, sources, outputs = Counter(), Counter(), Counter()
        structure = defaultdict(Counter)
        missing = []
        for sample in samples:
            if 'status' in report[sample]:
                missing.append(sample)
                continue
            for field, metric in report[sample].get('structure', {}).items():
                for count in ('total', 'hits', 'wrong', 'unknown', 'missing'):
                    structure[field][count] += metric[count]
            for kind, pair in report[sample]['metrics'].items():
                hits[kind] += pair['precision']['hits']
                outputs[kind] += pair['precision']['total']
                sources[kind] += pair['recall']['total']
        mode = 'preview' if engine == 'nscripter' else 'static'
        summary[engine] = {
            'mode': report[samples[0]].get('mode', mode),
            'unscored': missing,
            'metrics': metrics_for(hits, sources, outputs),
            'structure': structure_metrics(structure),
        }
    return summary


def replay_report(engine, files, expected):
    with TemporaryDirectory() as temp:
        scratch = Path(temp)
        game = scratch / 'sample'
        for name, content in files.items():
            path = game / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        window = {row.file for row in expected}
        rows = (row for row in extracted_positions(engine, game, scratch) if row.file in window)
        return {'engine': engine, 'mode': 'report_excerpt', **score(expected, rows, engine)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay-reports', action='store_true',
                        help='Only replay embedded #164/#165 excerpts in temporary projects')
    parser.add_argument('--samples', type=Path, default=os.getenv('KOTODECK_REAL_SAMPLES') or None)
    wolf = parser.add_mutually_exclusive_group()
    wolf.add_argument('--wolf-map', type=Path, help='Official SampleMapA.mps only')
    wolf.add_argument('--wolf-data', type=Path, help='Official 3.739 Data directory')
    args = parser.parse_args()
    report = {}
    windows = report_windows() if args.replay_reports else SAMPLES
    for sample, spec in windows.items():
        engine = spec[0]
        try:
            with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):
                if args.replay_reports:
                    report[sample] = replay_report(*spec)
                    continue
                folder = spec[1]
                game = args.wolf_data or args.wolf_map
                if folder:
                    game = args.samples / folder if args.samples else None
                if game is None or not game.exists():
                    report[sample] = {'engine': engine, 'status': 'missing_sample'}
                else:
                    report[sample] = audit(sample, game)
        except Exception as exc:  # noqa: BLE001 - redact adapter failures at the CLI boundary
            # Paths and source fragments can be present in exception messages.
            report[sample] = {'engine': engine, 'status': 'invalid_replay', 'error': type(exc).__name__}
    print(json.dumps({'review': 'AI static', 'engines': by_engine(report), 'samples': report}, indent=2))
    return int(any('status' in result for result in report.values()))


if __name__ == '__main__':
    sys.exit(main())
