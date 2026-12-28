"""Opt-in runtime observations, keyed by exact source and active installation."""
import os
import time

from core.common import load_json, save_json, unique_source_texts
from .extraction import transaction
from .installations import _make_install_id
from .recovery import importing
from .text_structure import position


def read_runtime(proj):
    key = _make_install_id(proj.meta.get('game_dir') or '')
    data = load_json(proj.runtime_path, {'version': 1, 'installation': key, 'texts': {}, 'observations': {}})
    if data.get('version') != 1 or data.get('installation') != key:
        raise ValueError('运行期记录版本或安装不匹配')
    if not os.path.exists(proj.runtime_path):
        for item in load_json(proj.ui_path, {}).get('items', []):
            if item.get('type') in ('runtime', 'unity_txt') and item.get('text'):
                data['texts'][item['text']] = item.get('file', 'runtime_missed')
    return data


def merge_runtime(contexts, ui, data):
    seen = set(unique_source_texts(contexts, ui))
    items = ui.setdefault('items', [])
    base = sum(len(s['entries']) for s in contexts.get('scenes', []))
    for src, origin in data['texts'].items():
        if src not in seen:
            number = len(items) + 1
            items.append(dict(id=f'runtime:{number}', file=origin, type='runtime', role='运行期',
                              sequence=number, position=number, scene_id=origin + '::UI', label='运行期', text=src, dst=''))
            position(items[-1], data['installation'], contexts.get('engine', ''), items[-1],
                     base + number, number, ui=True)
            if origin == 'ocr':
                items[-1]['origin'] = 'ocr'
    ui['count'] = len(items)
    if contexts.get('schema_version') == 2:
        ui.update(schema_version=2, installation_id=data['installation'])


def merge_snapshot_runtime(contexts, ui, coverage, data):
    before = len(ui.get('items', []))
    merge_runtime(contexts, ui, data)
    appended = ui['items'][before:]
    coverage['total_positions'] += len(appended)
    for row in appended:
        for field, key in (('by_kind', row['kind']), ('source_counts', row['file'])):
            counts = coverage[field]
            counts[key] = counts.get(key, 0) + 1
    contexts['stats']['by_kind'] = coverage['by_kind']


def record(proj, texts, source, *, region='', collect=False, directory=None):
    with importing(proj):
        meta = proj.meta
        if directory and _make_install_id(directory) != _make_install_id(meta.get('game_dir') or directory):
            raise ValueError('当前安装已切换，请刷新后重试')
        proj._bind_extraction_files(meta)
        data = read_runtime(proj)
        originals = set(proj.extracted_sources())
        texts = list(dict.fromkeys(t for t in texts if isinstance(t, str) and t.strip()))
        translated = proj.get_nonempty_cached_keys(texts) if texts else set()
        now = time.time()
        counts = dict(imported=0, known_positions=0, translated=0, repeated=0)
        locations = data['observations'].setdefault(source, {}).setdefault(region, {})
        for text in texts:
            if text in locations:
                counts['repeated'] += 1
            elif text in translated:
                counts['translated'] += 1
            elif text in originals:
                counts['known_positions'] += 1
            elif collect:
                counts['imported'] += 1
            entry = locations.setdefault(text, dict(first=now, count=0))
            if text in translated:
                status = 'check_mount'
            elif text in originals and text not in data['texts']:
                status = 'untranslated'
            else:
                status = 'ocr_review' if source == 'ocr' else 'missing_static'
            entry.update(last=now, count=entry['count'] + 1, status=status)
            if collect and text not in originals:
                data['texts'].setdefault(text, source)
        if collect and any(t not in originals for t in texts):
            ui = load_json(proj.ui_path, {'items': []})
            merge_runtime(load_json(proj.contexts_path, {}), ui, data)
            with transaction(proj, [proj.runtime_path, proj.ui_path]):
                save_json(proj.runtime_path, data)
                save_json(proj.ui_path, ui)
        else:
            save_json(proj.runtime_path, data)
        return counts


def import_missed(proj, directory):
    sources = {}
    for base in (directory, os.path.join(directory, 'game')):
        path = os.path.join(base, 'nexttrans_missed.json')
        if os.path.isfile(path):
            for text in load_json(path, {}):
                sources[text] = None
    if not sources:
        return dict(imported=0, note='未发现 nexttrans_missed.json 或其中无漏句')
    return record(proj, sources, 'runtime_missed', collect=True, directory=directory)


def review_observations(proj, body):
    from .project_cache import get_cache_lock
    with get_cache_lock(proj.id):
        meta = proj.meta
        proj._bind_extraction_files(meta)
        data = read_runtime(proj)
        if body.get('confirm'):
            if body.get('installation') != data['installation']:
                raise ValueError('当前安装已切换，请刷新')
            region, src = body.get('region', ''), body.get('confirm')
            if src not in data['observations'].get('ocr', {}).get(region, {}):
                raise ValueError('未找到待确认的 OCR 记录')
            data['texts'][src] = 'ocr'
            ui = load_json(proj.ui_path, {'items': []})
            merge_runtime(load_json(proj.contexts_path, {}), ui, data)
            with importing(proj), transaction(proj, [proj.runtime_path, proj.ui_path]):
                save_json(proj.runtime_path, data)
                save_json(proj.ui_path, ui)
        originals = set(proj.extracted_sources())
        translated = proj.get_nonempty_cached_keys()
        normalized = {}
        for text in originals:
            normalized.setdefault(''.join(text.casefold().split()), text)
        rows = []
        for source, regions in data['observations'].items():
            for region, events in regions.items():
                for text, info in events.items():
                    similar = ''
                    if text in translated:
                        status = '已有译文，检查挂载'
                    elif text in originals:
                        status = '待译' if text not in data['texts'] else '已收录，待译'
                    elif source == 'ocr':
                        status = 'OCR 待校对'
                        similar = normalized.get(''.join(text.casefold().split()), '')
                    else:
                        status = '静态未检出'
                    rows.append(dict(**info, source=source, region=region, text=text, action=status,
                                     similar=similar, review=source == 'ocr' and text not in originals))
        rows.sort(key=lambda row: -row['last'])
        offset = max(0, int(body.get('offset', 0)))
        return dict(installation=data['installation'], total=len(rows), items=rows[offset:offset+50],
                    project=proj.stats() if body.get('confirm') else None)
