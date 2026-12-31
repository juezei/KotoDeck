"""Generate synthetic Fallen and Ria game trees from the historical CSV exports.

Use a fresh output directory, for example:
    python -B replay_unity.py --study PATH_TO_STUDY --output PATH_TO_FIXTURES

Produces inputs for API tests. No game executables or original Unity assets are included.
"""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory


_FALLEN_CSV = Path('Fallen-Brand-New-World/Fallen-中英对照标准答案.csv')
_RIA_CSV = Path('Ria-game/标准答案清单.csv')
_RIA_LOCALES = ('ja', 'en', 'ko', 'zhCN', 'zhTW')
_JSON_SEGMENT = re.compile(r'([^/\[\]]+)((?:\[\d+\])*)')
_VERSION = b'2021.3.0f1\0'


def _rows(source, required):
    with source.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not set(required) <= set(reader.fieldnames or ()):
            raise ValueError(f'{source}: missing expected CSV columns {required}')
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'{source}:{reader.line_num}: malformed CSV row')
            yield row


def _string(value):
    raw = value.encode('utf-8')
    return struct.pack('<i', len(raw)) + raw + bytes(-len(raw) % 4)


def _string_table(name, locale, entries):
    header = bytes(12) + b'\1\0\0\0' + struct.pack('<iq', 1, -115)
    header += _string(name) + _string(locale) + struct.pack('<iqii', 2, -111, 0, len(entries))
    rows = b''.join(struct.pack('<q', key) + _string(text) + bytes(4) for key, text in entries)
    return header + rows + struct.pack('<ii', 2, 0)


def _unityfs(objects):
    """Encode one uncompressed v22 SerializedFile with stripped MonoBehaviour type trees."""
    # Format adapted from the existing scratch binary regression fixture.
    metadata = bytearray(_VERSION + struct.pack('<i?ii?h', 19, False, 1, 114, False, -1))
    metadata += bytes(32) + struct.pack('<i', len(objects))
    data = bytearray()
    for index, raw in enumerate(objects, 1):
        metadata += bytes(-len(metadata) % 4) + struct.pack('<qqIi', index, len(data), len(raw), 0)
        data += raw + bytes(-len(raw) % 8)
    metadata += struct.pack('<ii', 0, 2)
    for name in (b'CAB-script', b'CAB-shared'):
        metadata += bytes(21) + b'archive:/cab/' + name + b'\0'
    metadata += bytes(5)  # No reference type trees and empty user info.
    offset = 48 + len(metadata)
    offset += -offset % 16
    size = offset + len(data)
    header = struct.pack('>IIII4xIQQQ', 0, 0, 22, 0, len(metadata), size, offset, 0)
    asset = header + metadata + bytes(offset - len(header) - len(metadata)) + data
    directory = bytes(16) + struct.pack('>IIIHIQQI', 1, size, size, 0, 1, 0, size, 4) + b'CAB-replay\0'
    bundle = b'UnityFS\0' + struct.pack('>I', 6) + b'5.x.x\0' + _VERSION
    length = len(bundle) + 20 + len(directory) + len(asset)
    return bundle + struct.pack('>QIII', length, len(directory), len(directory), 64) + directory + asset


def _build_fallen(study, output):
    source = study / _FALLEN_CSV
    groups = defaultdict(dict)
    for row in _rows(source, ('table', 'id', 'src_en', 'dst_zh')):
        table = row['table']
        key = int(row['id'])
        if not table.strip() or not key or not -(1 << 63) <= key < 1 << 63 or key in groups[table]:
            raise ValueError(f'{source}: invalid table or duplicate/out-of-range key {table}[{key}]')
        groups[table][key] = (row['src_en'], row['dst_zh'])
    if not groups:
        raise ValueError(f'{source}: no Fallen rows')
    game = output / 'Fallen'
    directory = game / 'Fallen_Data/StreamingAssets/aa/StandaloneWindows64'
    directory.mkdir(parents=True)
    for column, (label, locale) in enumerate((('english(en)', 'en'), ('chinese(simplified)(zh-hans)', 'zh-Hans'))):
        objects = [_string_table(f'{table}_{locale}', locale, [(key, pair[column]) for key, pair in entries.items()])
                   for table, entries in groups.items()]
        (directory / f'localization-string-tables-{label}_assets_all.bundle').write_bytes(_unityfs(objects))
    (game / 'UnityPlayer.dll').touch()  # Empty Unity detector marker used by API tests.
    return dict(game=game.name, csv_rows=sum(map(len, groups.values())), tables_per_locale=len(groups))


def _tokens(path):
    if not path.startswith('/') or path == '/':
        raise ValueError(f'unsupported historical Ria path {path!r}')
    for part in path[1:].split('/'):
        match = _JSON_SEGMENT.fullmatch(part)
        if match is None:
            raise ValueError(f'unsupported historical Ria path {path!r}')
        yield match[1]
        for index in re.findall(r'\[(\d+)\]', match[2]):
            if len(index) > 5:
                raise ValueError(f'out-of-range index in Ria path {path!r}')
            yield int(index)


def _put(node, tokens, payload, label):
    token, *tail = tokens
    if isinstance(token, int) and isinstance(node, list):
        node.extend([None] * max(0, token + 1 - len(node)))
        item = node[token]
    elif isinstance(token, str) and isinstance(node, dict):
        item = node.get(token)
    else:
        raise ValueError(f'{label}: incompatible JSON path components')
    if tail:
        if item is None:
            item = [] if isinstance(tail[0], int) else {}
        _put(item, tail, payload, label)
        node[token] = item
    elif item is None:
        node[token] = payload
    else:
        raise ValueError(f'{label}: duplicate historical position')


def _build_ria(study, output):
    source = study / _RIA_CSV
    files = defaultdict(dict)
    total = 0
    for row in _rows(source, ('file', 'path', 'id', *_RIA_LOCALES)):
        file, path = row['file'], row['path']
        if not re.fullmatch(r'[a-zA-Z0-9_-]+\.json', file):
            raise ValueError(f'{source}: unsupported file name {file!r}')
        payload = {field: row[field] for field in _RIA_LOCALES}
        if row['id']:
            payload['id'] = row['id']
        _put(files[file], list(_tokens(path)), payload, f'{file}:{path}')
        total += 1
    if not total:
        raise ValueError(f'{source}: no Ria rows')
    game = output / 'Ria'
    content = game / 'Ria_Data/StreamingAssets/Content'
    content.mkdir(parents=True)
    for file, tree in files.items():
        (content / file).write_text(json.dumps(tree, ensure_ascii=False), encoding='utf-8')
    (game / 'UnityPlayer.dll').touch()
    return dict(game=game.name, csv_rows=total, json_files=len(files))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, required=True, help='Local 官中对照试验 directory')
    parser.add_argument('--output', type=Path, required=True, help='New directory for synthetic game trees')
    parser.add_argument('--case', choices=('fallen', 'ria', 'all'), default='all')
    args = parser.parse_args()
    study = args.study.resolve(strict=True)
    destination = args.output.absolute()
    if destination.exists() or destination.is_symlink():
        parser.error('--output must be a new directory')
    builders = {'fallen': _build_fallen, 'ria': _build_ria}
    try:
        with TemporaryDirectory(prefix='unity-replay-', dir=destination.parent) as temporary:
            stage = Path(temporary) / 'fixtures'
            stage.mkdir()
            cases = {key: build(study, stage) for key, build in builders.items() if args.case in (key, 'all')}
            inventory = {path.relative_to(stage).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in sorted(stage.rglob('*')) if path.is_file()}
            stage.rename(destination)
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f'{exc}\n')
    print(json.dumps(dict(synthetic=True, output=str(destination), cases=cases, sha256=inventory), ensure_ascii=True))


if __name__ == '__main__':
    main()
