"""Source-only oracles for the authorized copies in test_story_sources and test_adapter_wolf.

AI static annotations, not human review. Only container decoding is shared with
adapters. No extracted entries, project caches or production classifiers here.
The manifest pins source windows and stores coordinates / field selections only.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import NamedTuple

from adapters.renpy.rpyc_reader import read_rpa_archive
from adapters.rpgmaker_rgss.marshal_reader import load_ruby_marshal, to_text
from adapters.rpgmaker_rgss.rgss_archive import read_rgss_data_files
from adapters.wolf.binary_reader import maybe_decompress_wolf_binary

MANIFEST = Path(__file__).resolve().parents[1] / 'tests/fixtures/text_audit.json'
SAMPLE_MAP = 'Data/MapData/SampleMapA.mps'


class Position(NamedTuple):
    file: str
    address: str
    kind: str
    text: str


def source_files(sample, game, labels):
    if sample == 'butterfly':
        return {name: data for name, data in read_rpa_archive(game / 'game/archive.rpa') if name in labels}
    if sample in ('charlie', 'digital'):
        return {name: (game / 'game' / name).read_bytes() for name in labels}
    if sample == 'sky':
        app = game / 'resources/app'
        scripts = app / 'data/scenario'
        return {name: ((app if name.startswith('tyrano/') else scripts) / name).read_bytes() for name in labels}
    if sample == 'cube':
        data = game / 'www/data'
        return {f'{name}.json': (data / f'{name}.json').read_bytes()
                for name in [*labels['database'], 'MapInfos', 'System']}
    if sample == 'witch':
        return read_rgss_data_files(game / 'Game.rgss2a')
    if sample == 'wolf':
        if game.is_file():
            return {SAMPLE_MAP: game.read_bytes()}
        return {name: (game / name.removeprefix('Data/')).read_bytes() for name in labels}
    if sample == 'may_sky':
        return {'0.txt': (game / '0.txt').read_bytes()}
    raise ValueError('unknown sample')


def fingerprint(files):
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode('utf-8') + b'\0' + hashlib.sha256(data).digest())
    return digest.hexdigest()


_QUOTE = re.compile(r'"((?:\\.|[^"\\])*)"', re.DOTALL)
_ESCAPES = {'n': '\n', 't': '\t', '"': '"', "'": "'", '\\': '\\'}


def script_literals(files, labels):
    # One-based lines. UI includes language/menu navigation and literal hover
    # hints. Numeric and symbolic menu branches are actionable choices too.
    for name, groups in labels.items():
        lines = files[name].decode('utf-8-sig').splitlines()
        for group, locations in groups.items():
            for location in locations:
                if group == 'multiline':
                    start, end = location
                    line = '\n'.join(lines[start - 1:end])
                    kind = 'dialogue'
                else:
                    start = location
                    line = lines[start - 1]
                    kind = group
                quotes = _QUOTE.findall(line)
                if name.endswith('.ks'):
                    if '[glink ' in line:
                        value = re.search(r'\btext="([^"]+)"', line)[1]
                    else:
                        value = line.strip().removesuffix('[p]').strip()
                    yield Position(name, str(start), kind, value)
                elif name.endswith('.js'):
                    # Word table only. The second object contains image paths.
                    yield Position(name, quotes[0], kind, quotes[1])
                else:
                    if '_(' in line and kind == 'ui':
                        quotes = re.findall(r'_\("((?:\\.|[^"\\])*)"\)', line)
                    else:
                        quotes = [quotes[0]]
                    for index, value in enumerate(quotes):
                        text = re.sub(r'\\(.)', lambda m: _ESCAPES.get(m[1], m[0]), value)
                        address = str(start) if not index else f'{start}#{index}'
                        yield Position(name, address, kind, text)


def cube_ui(files, labels):
    for table in labels['database']:
        name = table + '.json'
        for item in json.loads(files[name]):
            for field in labels['fields']:
                if item and item.get(field):
                    yield Position(name, f"{name}:{item['id']}:{field}", 'ui', item[field])
    name = 'System.json'
    system = json.loads(files[name])
    terms = system['terms']
    for field in ('gameTitle', 'currencyUnit'):
        yield Position(name, f'{name}:{field}', 'ui', system[field])
    for key, text in terms['messages'].items():
        yield Position(name, f'{name}:msg:{key}', 'ui', text)
    for field in labels['system'] + labels['terms']:
        values = terms[field] if field in terms else system[field]
        for index, text in enumerate(values):
            if text:
                yield Position(name, f'{name}:{field}:{index}', 'ui', text)
    # MapInfos holds editor names. A player-facing map name uses displayName.


def event_commands(name, scene, commands, labels):
    message, choice = labels['events']
    for index, cmd in enumerate(commands):
        address = f'{name}::{scene}:{index}'
        if cmd.get('@code') == choice:
            for branch, value in enumerate(cmd.get('@parameters')[0]):
                yield Position(name, f'{address}#{branch}', 'choice', to_text(value))
        if cmd.get('@code') == message:
            lines = []
            for offset in range(index + 1, len(commands)):
                part = commands[offset]
                if part.get('@code') != labels['continuation']:
                    break
                lines.append(to_text(part.get('@parameters')[0]))
            # The 101 message window includes explicit empty 401 rows.
            # Punctuation-only pauses have no lexical text to translate.
            text = '\n'.join(lines)
            if any(c.isalpha() for c in text):
                yield Position(name, address, 'dialogue', text)


def witch(files, labels):
    for name, data in files.items():
        if re.fullmatch(r'Map\d+\.rvdata', name):
            for event, obj in load_ruby_marshal(data).get('@events').items():
                for index, page in enumerate(obj.get('@pages')):
                    yield from event_commands(name, f'ev{event}_p{index}', page.get('@list'), labels)
        elif name == 'CommonEvents.rvdata':
            for obj in load_ruby_marshal(data):
                if obj:
                    yield from event_commands(name, f"ce{obj.get('@id')}", obj.get('@list'), labels)
        elif Path(name).stem in labels['database']:
            for obj in load_ruby_marshal(data):
                for key in labels['fields']:
                    if obj and (text := to_text(obj.get('@' + key))):
                        yield Position(name, f"{name}:{obj.get('@id')}:{key}", 'ui', text)
    name = 'System.rvdata'
    system = load_ruby_marshal(files[name])
    yield Position(name, name + ':game_title', 'ui', to_text(system.get('@game_title')))
    for key, value in system.get('@terms').ivars.items():
        yield Position(name, name + ':terms:' + key[1:], 'ui', to_text(value))


def wolf_commands(name, data, labels):
    # W3 uses 1 integer for messages and 2 for choices. Coordinates refer to
    # the uncompressed stream, independent of output order and scene IDs.
    for kind in ('dialogue', 'choice'):
        offsets = labels[kind]
        header = b'\x01e\0\0\0' if kind == 'dialogue' else b'\x02f\0\0\0'
        for offset in offsets:
            if not data.startswith(header, offset):
                raise ValueError('invalid map coordinate')
            pos = offset + 2 + 4 * header[0]
            count = data[pos]
            pos += 1
            for index in range(count):
                end = pos + 4 + int.from_bytes(data[pos:pos + 4], 'little')
                if data[end - 1] != 0:
                    raise ValueError('invalid map field')
                text = data[pos + 4:end - 1].decode('utf-8').strip()
                address = f'{offset}#{index}'
                # Icon grids and variable-only branches have a structural
                # position but no literal prose. Keep them for a separate tally.
                yield Position(name, address, kind, text)
                pos = end


def wolf_windows(files, labels):
    for name, raw in files.items():
        data, _ = maybe_decompress_wolf_binary(raw, is_map=name.endswith('.mps'))
        if 'ui' not in labels[name]:
            yield from wolf_commands(name, data, labels[name])
            continue
        # UI exposes a file-local ordinal per distinct string, no byte offset.
        # Assign each first occurrence its independent source ordinal. Repeats
        # still contribute to recall, including the cross-file duplicate.
        ordinals = {}
        for offset in labels[name]['ui']:
            size = int.from_bytes(data[offset:offset + 4], 'little')
            end = offset + 4 + size
            if size < 2 or data[end - 1] != 0:
                raise ValueError('invalid database coordinate')
            text = data[offset + 4:end - 1].decode('utf-8').replace('\r\n', '\n').strip()
            if text in ordinals:
                address = f'offset:{offset}'
            else:
                address = f'{name}:{len(ordinals) + 1}'
                ordinals[text] = address
            yield Position(name, address, 'ui', text)


def preview_lines(files, labels):
    # Preview only. Count physical English lines, separately from extraction.
    # A bracketed name scopes speech up to a page break. Ignore JP comments.
    speaker = False
    marker = bytes([96])
    for index, line in enumerate(files['0.txt'].splitlines(), 1):
        # May Sky 19000 is a timed continuation ending in a page break,
        # outside the English backtick line subset. 19008 is narration.
        if index in labels['page_breaks_in_commands']:
            speaker = False
        if index <= labels['start'] or not line.startswith(marker):
            continue
        text = line[1:].decode('ascii')
        if text.startswith('[') and text.endswith(']'):
            speaker = index not in labels['ambiguous']
            continue
        yield Position('0.txt', str(index), 'dialogue' if speaker else 'narration', text)
        if text.endswith('\\'):
            speaker = False


READERS = {'cube': cube_ui, 'witch': witch, 'wolf': wolf_windows, 'may_sky': preview_lines}


def annotations(sample):
    return json.loads(MANIFEST.read_bytes())[sample]


def targets(sample, game):
    manifest = json.loads(MANIFEST.read_bytes())
    labels = manifest[sample]
    files = source_files(sample, game, labels)
    key = 'wolf_map' if sample == 'wolf' and game.is_file() else sample
    if fingerprint(files) != manifest['sha256'][key]:
        raise ValueError('source window changed')
    return list(READERS.get(sample, script_literals)(files, labels))
