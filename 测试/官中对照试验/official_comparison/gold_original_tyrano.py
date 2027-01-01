"""Audit shipped TyranoBuilder text blocks, UI word tables and static ending cards."""
import ast
import json
import re
from html.parser import HTMLParser


class _Labels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'aria-label':
                self.values.append(value)

    def handle_data(self, data):
        if data.strip():
            self.values.append(data.strip())


def _wordless(scenario, others):
    scripts = re.findall(r'^\[loadjs storage="([^"]+)"\]', scenario, re.M)
    if 'eve/config.js' not in scripts or 'eve/game.js' not in scripts:
        raise ValueError('expected Wordless JS sources')
    config = (others / 'eve/config.js').read_text(encoding='utf-8-sig')
    game = (others / 'eve/game.js').read_text(encoding='utf-8-sig')
    # The template concatenates quoted HTML fragments and icon objects. Only read literal HTML.
    shell = game.split('shell.innerHTML=', 1)[1].split('document.body.append(shell)', 1)[0]
    labels = _Labels()
    labels.feed(''.join(re.findall(r"'([^']*)'", shell)))
    labels.close()
    labels.values.extend(re.findall(r'setAttribute\("aria-label","([^"]+)"\)', game))
    for i, value in enumerate(labels.values):
        yield f'eve/game.js:label:{i}', value
    # makeTone uses this finite table directly in button.setAttribute, not as dialogue.
    tone = re.search(r'button\.setAttribute\("aria-label",\(\{([^}]+)\}\)\[id\]\+("[^"]*")\)', game)
    if not tone:
        raise ValueError('missing audited tone accessibility labels')
    names = json.loads('{' + re.sub(r'(\w+):', r'"\1":', tone[1]) + '}')
    if set(names) != {'red', 'blue', 'green', 'yellow', 'purple', 'aqua'}:
        raise ValueError('tone palette changed; recheck makeTone callers')
    for key, name in names.items():
        yield f'eve/game.js:tone:{key}', name + json.loads(tone[2])
    cards = config.split('endingCredits:[', 1)[1].split('],\n', 1)[0]
    for i, line in enumerate(cards.strip().splitlines()):
        if 'heading:' in line:
            yield f'eve/config.js:{i}:heading', json.loads(line.split('heading:')[1].split(',lines:')[0])
        values = json.loads(line.split('lines:', 1)[1].split(',good:', 1)[0])
        for j, text in enumerate(values):
            yield f'eve/config.js:{i}:lines:{j}', text


def read(case, root):
    app = root / 'resources/app'
    language = app / 'tyrano/lang.js'
    raw = language.read_text(encoding='utf-8-sig')
    block = re.split(r'\bword\s*:\s*\{', raw, maxsplit=1)[1].split('},', 1)[0]
    # The two shipped tables contain literal string values with quoted or bare keys.
    words = ast.literal_eval('{' + re.sub(r'(?m)^\s*(\w+)\s*:', r'"\1":', block) + '}')
    rows = [dict(position=f'lang.js:word:{key}', src=src, dst='', kind='ui') for key, src in words.items()]
    folder = app / 'data/scenario'
    scripts = sorted(folder.glob('*.ks'))
    index = app / 'index.html'
    paths = [language, index, *scripts]
    body = re.search(r'<body\b[^>]*>(.*?)</body>', index.read_text(encoding='utf-8-sig'), re.S | re.I)
    if not body:
        raise ValueError('missing shipped HTML body')
    markup = re.sub(r'<(script|style|svg)\b[^>]*>.*?</\1>', '', body[1], flags=re.S | re.I)
    labels = _Labels()
    labels.feed(markup)
    labels.close()
    rows.extend(dict(position=f'index.html:label:{i}', src=value, dst='', kind='ui')
                for i, value in enumerate(labels.values))
    for script in scripts:
        content = script.read_text(encoding='utf-8-sig')
        blocks = re.findall(r'\[tb_start_text[^\]]*\](.*?)\[_tb_end_text\]', content, re.S)
        if len(blocks) != content.count('[tb_start_text'):
            raise ValueError(f'incomplete text block in {script.name}')
        for group, body in enumerate(blocks):
            for i, line in enumerate(body.splitlines()):
                src = line.removesuffix('[p]').strip()
                if src:
                    rows.append(dict(position=f'{script.name}:{group}:{i}', src=src, dst='', kind='dialogue'))
        for i, label in enumerate(re.findall(r'^\s*\[glink\s+[^\]]*?\btext="([^"]+)"', content, re.M)):
            rows.append(dict(position=f'{script.name}:link:{i}', src=label, dst='', kind='choice'))
        for i, label in enumerate(re.findall(r'\[ptext\s+[^\]]*?\btext="([^"]+)"', content)):
            rows.append(dict(position=f'{script.name}:ptext:{i}', src=label, dst='', kind='ui'))
        if script.name == 'config.ks':
            # Reviewed display edge: this assignment is rendered by the emb tag below.
            assignment = re.findall(r"(?m)^\s*tf\.text_sample\s*=\s*('(?:[^'\\]|\\.)*');", content)
            if len(assignment) != 1 or '[emb exp="tf.text_sample"]' not in content:
                raise ValueError('settings preview display evidence changed')
            rows.append(dict(position='config.ks:emb:tf.text_sample', src=ast.literal_eval(assignment[0]),
                             dst='', kind='ui'))
    if case['id'] == 'wordless':
        others = app / 'data/others'
        paths.extend([others / 'eve/config.js', others / 'eve/game.js'])
        scene = (folder / 'scene1.ks').read_text(encoding='utf-8-sig')
        for position, value in _wordless(scene, others):
            rows.append(dict(position=position, src=value, dst='', kind='ui'))
    return rows, paths
