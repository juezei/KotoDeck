"""Measure the installed script independently of secondary dictionary coverage."""
from collections import defaultdict
import re


def _scenario(files, root):
    for path in files:
        filename = path.relative_to(root).as_posix()
        skipping = False
        for line, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
            text = raw.strip()
            if text.startswith(('[iscript', '[html', '@iscript', '@html', '/*')):
                skipping = True
            if skipping:
                if re.search(r'\[end(?:script|html)\]|@end(?:script|html)|\*/', text):
                    skipping = False
                continue
            if not text or text.startswith((';', '*', '#', '//')):
                continue
            for n, match in enumerate(re.finditer(r'(?:\[|@)(?:glink|ptext|button)\s+[^\]]*?\btext="([^"]+)"', text)):
                if match[1].strip() and not match[1].startswith('&'):
                    yield dict(position=f'{filename}:{line}:label:{n}', src=match[1], dst='', kind='choice')
            if text.startswith('@'):
                continue
            value = re.sub(r'\[[^\]]+\]', '', text).strip()
            if value and re.search('[ぁ-ヺ一-龥「」！？…]', value):
                yield dict(position=f'{filename}:{line}', src=value, dst='', file=filename, api_position=line)


def script_reference(case, root, dictionary):
    if case['engine'] == 'rpgmaker':
        from gold_events import _standard
        data = next(p for p in [root / 'data', root / 'www/data'] if (p / 'System.json').is_file())
        rows, files = list(_standard(data, None)), list(data.glob('*.json'))
    elif case['engine'] == 'renpy':
        from gold_scripts import read
        rows, files = read(dict(case, reader='script'), root)
    elif case['engine'] == 'tyrano':
        files = sorted((root / 'data/scenario').rglob('*.ks'))
        rows = list(_scenario(files, root))
    else:
        raise ValueError('没有该引擎的独立正文读取器')
    translations = defaultdict(set)
    for item in dictionary:
        if item['dst']:
            translations[item['src']].add(item['dst'])
    for row in rows:
        variants = sorted(translations.get(row['src'], ()))
        row['dst'] = variants[0] if variants else ''
        row['dst_variants'] = variants[1:]
    return rows, files
