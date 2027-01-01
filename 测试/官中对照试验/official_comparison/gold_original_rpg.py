"""Independent RPG Maker sources for the original-language comparison."""

import json
import re
from io import BytesIO
from pathlib import Path


class _Marshal:
    """Read the VX data subset as plain containers, never instantiate Ruby classes."""

    def __init__(self, data):
        self.stream = BytesIO(data)
        self.symbols = []
        self.objects = []

    def take(self, count):
        if count < 0 or count > self.stream.getbuffer().nbytes - self.stream.tell():
            raise ValueError('invalid Marshal length')
        return self.stream.read(count)

    def number(self):
        n = int.from_bytes(self.take(1), 'little', signed=True)
        if n > 4:
            return n - 5
        if n < -4:
            return n + 5
        value = int.from_bytes(self.take(abs(n)), 'little')
        return value if n >= 0 else value - (1 << (-8 * n))

    def pairs(self, result):
        for _ in range(self.number()):
            key = self.value()
            result[key] = self.value()
        return result

    def value(self):
        tag = self.take(1)
        if tag in (b'0', b'T', b'F'):
            return {b'0': None, b'T': True, b'F': False}[tag]
        if tag == b'i':
            return self.number()
        if tag == b':':
            symbol = self.take(self.number()).decode('utf-8')
            self.symbols.append(symbol)
            return symbol
        if tag in (b';', b'@'):
            table = self.symbols if tag == b';' else self.objects
            index = self.number()
            if not 0 <= index < len(table):
                raise ValueError('invalid Marshal reference')
            return table[index]
        if tag == b'I':
            value = self.value()
            self.pairs({})
            return value
        if tag == b'[':
            items = []
            self.objects.append(items)
            items.extend(self.value() for _ in range(self.number()))
            return items
        if tag in (b'{', b'o'):
            obj = {}
            self.objects.append(obj)
            if tag == b'o':
                obj['class'] = self.value()
            return self.pairs(obj)
        if tag == b'u':  # Table, Color and Tone have opaque binary payloads.
            self.value()
            self.take(self.number())
            value = None
        elif tag in (b'"', b'f'):
            raw = self.take(self.number())
            value = raw.decode('utf-8') if tag == b'"' else float(raw)
        else:
            raise ValueError(f'unsupported VX Marshal tag {tag!r}')
        self.objects.append(value)
        return value

    def load(self):
        if self.take(2) != b'\x04\x08':
            raise ValueError('expected Marshal 4.8')
        value = self.value()
        if self.stream.read(1):
            raise ValueError('trailing Marshal data')
        return value


def _vx_data(path):
    """Walk the standard v1 directory in order. Skip graphics and executable scripts."""
    state = 0xDEADCAFE

    def advance():
        nonlocal state
        old = state
        state = (state * 7 + 3) & 0xFFFFFFFF
        return old

    end = path.stat().st_size
    with path.open('rb') as stream:
        if stream.read(8) != b'RGSSAD\0\1':
            raise ValueError('expected standard RGSSAD v1')
        while stream.tell() < end:
            length = int.from_bytes(stream.read(4), 'little') ^ advance()
            if not 0 < length <= 4096 or stream.tell() + length + 4 > end:
                raise ValueError('invalid archive name length')
            name = bytes(b ^ (advance() & 255) for b in stream.read(length))
            name = name.decode('utf-8').replace('\\', '/')
            size = int.from_bytes(stream.read(4), 'little') ^ advance()
            if stream.tell() + size > end:
                raise ValueError(f'truncated archive member {name}')
            if not re.fullmatch(r'Data/\w+\.rvdata', name) or name == 'Data/Scripts.rvdata':
                stream.seek(size, 1)
                continue
            data = bytearray(stream.read(size))
            word = state
            for i in range(0, size, 4):
                for j, byte in enumerate(word.to_bytes(4, 'little')[:size - i]):
                    data[i + j] ^= byte
                word = (word * 7 + 3) & 0xFFFFFFFF
            yield name, _Marshal(data).load()


def _row(file, pointer, src, kind, group):
    return {'position': f'{file}#/{pointer}', 'file': file, 'src': src, 'dst': '',
            'kind': kind, 'reference_group': group}


def _events(file, prefix, commands):
    for index, cmd in enumerate(commands):
        code, args = cmd['@code'], cmd['@parameters']
        address = f'{prefix}/@list/{index}'
        if code == 101:
            lines = []
            for next_index in range(index + 1, len(commands)):
                line = commands[next_index]
                if line['@code'] != 401:
                    break
                lines.append(line['@parameters'][0])
            text = '\n'.join(lines)
            # Exclude windows consisting solely of timing or formatting instructions.
            if re.sub(r'\\(?:[.!|^<>]|B|size\[\d+\])', '', text).strip():
                yield _row(file, address, text, 'dialogue', 'events')
        elif code == 320 and args[1].strip():
            yield _row(file, address, args[1], 'ui', 'events')
        elif code in (102, 108, 408):
            if code == 102:
                choices = args[0]
            else:
                # Witch House uses a named, pipe-separated choice directive in comments.
                match = re.fullmatch(r'選択肢\[\d+\](?:\(\*\))?[:：](.+\|.+)', args[0])
                if not match:
                    continue
                choices = match[1].split('|')
            for n, label in enumerate(choices):
                if label.strip():
                    group = 'choice' if code == 102 else 'comment_choice'
                    yield _row(file, f'{address}/choice/{n}', label, 'choice', group)


def _vx_rows(file, data):
    table = Path(file).stem
    if re.fullmatch(r'Map\d+', table):
        for event_id, event in data['@events'].items():
            for i, page in enumerate(event['@pages']):
                yield from _events(file, f'@events/{event_id}/@pages/{i}', page['@list'])
    elif table == 'CommonEvents':
        for i, event in enumerate(data):
            if event:
                yield from _events(file, str(i), event['@list'])
    elif table == 'Troops':
        for i, troop in enumerate(data):
            if troop:
                for n, page in enumerate(troop['@pages']):
                    yield from _events(file, f'{i}/@pages/{n}', page['@list'])
    elif table == 'System':
        if data['@game_title'].strip():
            yield _row(file, '@game_title', data['@game_title'], 'ui', 'database')
        for key, text in data['@terms'].items():
            if key.startswith('@') and isinstance(text, str) and text.strip():
                yield _row(file, f'@terms/{key}', text, 'ui', 'database')
        for i, text in enumerate(data['@elements']):
            if text and text.strip():
                yield _row(file, f'@elements/{i}', text, 'ui', 'database')
    elif table in ('Actors', 'Classes', 'Armors', 'Weapons', 'Items', 'Enemies', 'Skills', 'States'):
        for i, record in enumerate(data):
            if not record:
                continue
            for key in ('@name', '@description', '@message1', '@message2', '@message3', '@message4'):
                text = record.get(key)
                if isinstance(text, str) and text.strip():
                    yield _row(file, f'{i}/{key}', text, 'ui', 'database')
            if record.get('@skill_name_valid') and record['@skill_name'].strip():
                yield _row(file, f'{i}/@skill_name', record['@skill_name'], 'ui', 'database')


def _visu_rows(index, params, script):
    # Use the shipped editor schema as evidence for the in-game vocabulary.
    declared = set(re.findall(r'@param\s+([\w:]+)', script.read_text(encoding='utf-8-sig')))
    fields = {
        'KeyboardInput:struct': ['NameInputMessage:eval', 'Keyboard:str', 'Manual:str'],
        'Gold:struct': ['GoldOverlap:str'],
        'ButtonAssist:struct': ['OkText:str', 'CancelText:str', 'SwitchActorText:str'],
        'MenuLayout:struct/Title:struct': ['Subtitle:str', 'DocumentTitleFmt:str'],
        'Param:struct': [f'{family}ParamVocab{n}:str' for family in 'XS' for n in range(10)],
        'CustomParam:arraystruct': ['ParamName:str'],
    }
    for section, keys in fields.items():
        obj = params
        for part in section.split('/'):
            obj = json.loads(obj[part])
        records = [json.loads(entry) for entry in obj] if isinstance(obj, list) else [obj]
        for ordinal, record in enumerate(records):
            for key in keys:
                if key not in declared:
                    raise ValueError(f'missing VisuMZ parameter declaration {key}')
                text = record[key]
                if key == 'NameInputMessage:eval':
                    text = json.loads(text)
                if text.strip():
                    yield _row('js/plugins.js', f'{index}/parameters/{section}/{ordinal}/{key}', text,
                               'ui', 'VisuMZ_0_CoreEngine')


def _nothing(root):
    paths = sorted((root / 'data').glob('*.json'))
    rows = []
    for path in paths:
        from gold_events import _fields

        doc = json.loads(path.read_text(encoding='utf-8-sig'))
        for pointer, text, kind, speaker in _fields(path.stem, doc):
            row = _row(f'data/{path.name}', pointer, text, kind, 'data')
            if speaker:
                row['speaker'] = speaker
            rows.append(row)

    # With no loose data only verifiable enabled plugin vocabulary can be scored.
    registry = root / 'js/plugins.js'
    if registry.is_file():
        paths.append(registry)
        source = registry.read_text(encoding='utf-8-sig')
        assignment = re.search(r'\bvar\s+\$plugins\s*=\s*', source)
        if not assignment:
            raise ValueError('missing MZ plugin registry')
        plugins, _ = json.JSONDecoder().raw_decode(source, assignment.end())
        for i, plugin in enumerate(plugins):
            if plugin['status'] is not True:
                continue
            if plugin['name'] == 'VisuMZ_0_CoreEngine':
                script = root / 'js/plugins/VisuMZ_0_CoreEngine.js'
                paths.append(script)
                rows.extend(_visu_rows(i, plugin['parameters'], script))
            if plugin['name'] != 'TinyGetInfoWndMZ':
                continue
            script = root / 'js/plugins/TinyGetInfoWndMZ.js'
            paths.append(script)
            code = script.read_text(encoding='utf-8-sig')
            params = plugin['parameters']
            for key in ('textGainItem', 'textLoseItem', 'wordMoney'):
                if key == 'textLoseItem' and params.get('Display Loss') == 'false':
                    continue
                if key == 'wordMoney' and params.get('Display Money') == 'false':
                    continue
                use = '.format(wordMoney)' if key == 'wordMoney' else f'{key}.format('
                if f"parameters['{key}']" not in code or use not in code or 'drawText(text,' not in code:
                    raise ValueError(f'unverified TinyGetInfoWndMZ parameter {key}')
                if params.get(key, '').strip():
                    rows.append(_row('js/plugins.js', f'{i}/parameters/{key}', params[key],
                                     'ui', 'TinyGetInfoWndMZ'))
    if not rows:
        raise ValueError('no MZ data or verified plugin text')
    return rows, paths


def read(case: dict, root: Path) -> tuple[list[dict], list[Path]]:
    if case['id'] == 'nothing':
        return _nothing(root)
    if case['id'] == 'witchhouse':
        archive = root / 'Game.rgss2a'
        rows = [row for name, doc in _vx_data(archive) for row in _vx_rows(name, doc)]
        if not rows:
            raise ValueError('no VX event or database text')
        return rows, [archive]
    raise ValueError(f"unknown RPG Maker case {case['id']}")
