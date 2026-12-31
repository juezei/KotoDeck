"""Replay static source windows offline. Example (from the repository root):

    python scripts/audit_text.py --samples <authorized-copies> --wolf-data <W3-Data>

Use the isolated layout from tests/test_story_sources.py. Each sample scores
all outputs within its audited scope, without source-text deduplication.
Only counts and fixed sample aliases leave the temporary project.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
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
from scripts.text_audit_sources import SAMPLE_MAP, Position, annotations, targets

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


def _position(entry):
    name = entry['file']
    address = str(entry['position'])
    if name.endswith('.rvdata') and 'node' in entry:
        address = f"{entry['scene_id']}:{entry['node']}"
        if entry.get('branch') is not None:
            address += f"#{entry['branch']}"
    elif name.endswith(('.mps', 'CommonEvent.dat')):
        address += f"#{entry['source']['parameter']}"
    elif name.endswith('.js') and name.startswith('tyrano/'):
        address = entry['id'].split(':')[1]
    elif name.endswith('.rpy') and '#' in entry['id']:
        address += '#' + entry['id'].rsplit('#', 1)[1]
    return Position(name, address, entry['kind'], entry['text'])


def outputs(sample, game, scratch):
    engine, _ = SAMPLES[sample]
    adapter = get_adapter(engine)
    if sample == 'may_sky':
        for row in adapter.preview(game)['rows']:
            kind = 'dialogue' if row['speaker'] else 'narration'
            yield Position(row['file'], str(row['line']), kind, row['text'])
        return
    if sample == 'wolf':
        names = [SAMPLE_MAP] if game.is_file() else annotations('wolf').keys()
        for name in names:
            copy = scratch / 'sample' / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            source = game if game.is_file() else game / name.removeprefix('Data/')
            shutil.copyfile(source, copy)
        game = scratch / 'sample'
    project = Project('audit', projects_dir=scratch / 'projects')
    project.save_meta(engine=engine, game_dir=str(game))
    adapter.extract(project, str(game))
    for scene in load_json(project.contexts_path)['scenes']:
        for entry in scene['entries']:
            yield _position(entry)
    for entry in load_json(project.ui_path)['items']:
        yield _position(entry)


def ratio(hits, total, threshold):
    rate = hits / total if total else None
    return {'hits': hits, 'total': total, 'rate': rate, 'passed': rate >= threshold if total else None}


def metrics_for(hits, targets_by_kind, outputs_by_kind):
    metrics = {}
    for kind in sorted(set(KINDS) | targets_by_kind.keys() | outputs_by_kind.keys()):
        metrics[kind] = {
            'precision': ratio(hits[kind], outputs_by_kind[kind], .98),
            'recall': ratio(hits[kind], targets_by_kind[kind], .95),
        }
    return metrics


def score(expected, actual, engine):
    # Match exact occurrences before diagnosing unmatched rows. A duplicate
    # cannot hide a missing occurrence of the same text on another branch.
    gold = {p[:2]: p for p in expected}
    if not gold or len(gold) != len(expected):
        raise ValueError('empty or ambiguous reference window')
    produced = defaultdict(list)
    for row in actual:
        produced[row[:2]].append(row)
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
        if source in rows:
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
    outputs_by_kind = Counter(p.kind for p in actual)
    return {
        'metrics': metrics_for(hits, targets_by_kind, outputs_by_kind),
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
            result['ui_location'] = 'file + first distinct ordinal'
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
        missing = []
        for sample in samples:
            if 'status' in report[sample]:
                missing.append(sample)
                continue
            for kind, pair in report[sample]['metrics'].items():
                hits[kind] += pair['precision']['hits']
                outputs[kind] += pair['precision']['total']
                sources[kind] += pair['recall']['total']
        summary[engine] = {
            'mode': 'preview' if engine == 'nscripter' else 'static',
            'unscored': missing,
            'metrics': metrics_for(hits, sources, outputs),
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=Path, default=os.getenv('KOTODECK_REAL_SAMPLES') or None)
    wolf = parser.add_mutually_exclusive_group()
    wolf.add_argument('--wolf-map', type=Path, help='Official SampleMapA.mps only')
    wolf.add_argument('--wolf-data', type=Path, help='Official 3.739 Data directory')
    args = parser.parse_args()
    report = {}
    for sample, (engine, folder) in SAMPLES.items():
        game = args.wolf_data or args.wolf_map
        if folder:
            game = args.samples / folder if args.samples else None
        try:
            if game is None or not game.exists():
                report[sample] = {'engine': engine, 'status': 'missing_sample'}
                continue
            with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):
                report[sample] = audit(sample, game)
        except Exception as exc:  # noqa: BLE001 - redact adapter failures at the CLI boundary
            # Paths and source fragments can be present in exception messages.
            report[sample] = {'engine': engine, 'status': 'invalid_replay', 'error': type(exc).__name__}
    print(json.dumps({'review': 'AI static', 'engines': by_engine(report), 'samples': report}, indent=2))
    return int(any('status' in result for result in report.values()))


if __name__ == '__main__':
    sys.exit(main())
