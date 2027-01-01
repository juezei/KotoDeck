"""Locate an isolated, frozen input, never an installed game or the live library."""
import json
import os
from pathlib import Path
import re
from unittest import SkipTest


def original_sample(name):
    override = os.environ.get('KD_ORIGINAL_SAMPLES')
    if override:
        folder = Path(override) / name
    else:
        sets = Path(__file__).resolve().parents[1] / 'cache/official-comparison/library/sets'
        case = sets / name
        active = case / 'active.json'
        if not active.is_file():
            raise SkipTest(f'{name} needs a frozen original-language snapshot')
        identity = json.loads(active.read_text(encoding='utf-8'))['reference_id']
        if not re.fullmatch('[a-f0-9]{64}', identity):
            raise ValueError(f'invalid {name} reference ID')
        folder = case / identity[:16]
    path = folder / 'game-input'
    if not path.is_dir():
        raise FileNotFoundError(path)
    return path
