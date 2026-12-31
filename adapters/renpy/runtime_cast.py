"""Match signed observations to a single compiled dialogue position on this installation."""
from collections import Counter, defaultdict
import re

from core.library.runtime_sources import installation_key, read_runtime
from core.library.text_evidence import signed_message
from .cast import name_key


_SIGNATURE = re.compile(r'([^:\n：]{1,32})(?:: |：|\r?\n)(.+)', re.S)


def _signed_lines(data):
    # A missed file contains an unordered set. Bare names and adjacent keys
    # never identify a speaker. OCR is eligible only after explicit inclusion.
    texts = {text for text, source in data['texts'].items() if source in ('runtime_missed', 'ocr')}
    for records in data['observations'].get('runtime_missed', {}).values():
        texts.update(records)
    for text in texts:
        signed = signed_message(text)
        if signed:
            yield signed['speaker'], signed['dialogue_text']
        elif match := _SIGNATURE.fullmatch(text):
            yield match[1], match[2]


def apply_runtime_cast(stage, directory, result, compiled):
    project = getattr(stage, 'project', stage)
    if not hasattr(project, 'extraction_paths'):
        return
    meta = stage.meta
    key = installation_key(meta)
    if meta.get('engine') != 'renpy' or key != installation_key({'game_dir': directory}):
        return
    _, ui_path, path, _ = project.extraction_paths(meta)
    data = read_runtime(project, key=key, path=path, ui_path=ui_path)
    signatures = defaultdict(set)
    for name, text in _signed_lines(data):
        signatures[text].add(name_key(name))
    if not signatures:
        return

    # Check duplicates across *all* original positions, including UI, other
    # branches and source-backed scripts. Never promote one hit to a global alias.
    counts = Counter(row['text'] for scene in result['contexts']['scenes'] for row in scene['entries'])
    counts.update(row['text'] for row in result['ui']['items'])
    actors = {}
    declared = set()
    for card in result['glossary']:
        actors.setdefault(name_key(card['name']), card['var'])
        declared.add(card['var'])
        declared.update(card['aliases'])
    for scene in compiled['contexts']['scenes']:
        for row in scene['entries']:
            if row['type'] != 'dialogue' or row['speaker'] or not row['speaker_var']:
                continue
            if row['speaker_var'] in declared:
                continue
            names = signatures.get(row['text'])
            if not names or len(names) != 1 or counts[row['text']] != 1:
                continue
            observed_name = next(iter(names))
            options = compiled['cast_candidates'].get(row['speaker_var'])
            if options:
                matches = [name for name in options if name_key(name) == observed_name]
                if len(matches) != 1:
                    continue
                row.update(_cast_target='', speaker=matches[0])
            elif observed_name in actors:
                row['_cast_target'] = actors[observed_name]
            else:
                continue
            row.setdefault('context_speaker', '未知人物')
            row['speaker_evidence'] = 'runtime_signed'
