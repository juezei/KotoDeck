"""Installation-scoped runtime observations and approved original text."""
import hashlib
import os
from pathlib import Path
import time
import unicodedata

from core.common import load_json, save_json, unique_source_texts
from .extraction import transaction
from .installations import _make_install_id
from .recovery import importing
from .text_structure import position


class RuntimeConflict(ValueError):
    """The installation or observation changed since the UI loaded it."""


def valid_observation_text(text):
    return (isinstance(text, str) and bool(text.strip())
            and not any('\ud800' <= char <= '\udfff' for char in text))


def installation_key(meta):
    return _make_install_id(meta.get('game_dir') or '')


def require_active_runtime(meta):
    if meta.get('trashed_at'):
        raise RuntimeConflict('项目已移入回收站，请恢复后重试')


def require_installation(meta, expected):
    require_active_runtime(meta)
    if not isinstance(expected, str) or not expected:
        raise ValueError('缺少 installation')
    if not meta.get('game_dir') or expected != installation_key(meta):
        raise RuntimeConflict('当前安装已切换，请刷新后重试')


def read_runtime(proj, *, key=None, path=None, ui_path=None):
    if key is None:
        key = installation_key(proj.meta)
    path = path or proj.runtime_path
    data = load_json(path, {'version': 1, 'installation': key, 'texts': {}, 'observations': {}})
    if data.get('version') != 1 or data.get('installation') != key:
        raise ValueError('运行期记录版本或安装不匹配')
    if not os.path.exists(path):
        for item in load_json(ui_path or proj.ui_path, {}).get('items', []):
            if item.get('type') in ('runtime', 'unity_txt') and item.get('text'):
                data['texts'][item['text']] = item.get('file', 'runtime_missed')
                if item.get('origin') == 'ocr' and item.get('ocr_region'):
                    data.setdefault('ocr_regions', {})[item['text']] = item['ocr_region']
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
                # The UI ordinal changes when static rows are added or removed on re-extraction.
                row = items[-1]
                row.update(origin='ocr', position_id=f"{data['installation']}:ocr:{_missed_hash(src)}")
                region = data.get('ocr_regions', {}).get(src)
                if region:
                    row['ocr_region'] = region
                    row['location']['region'] = row['source']['region'] = region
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


def _observe(data, texts, source, region='', *, once=False):
    now = time.time()
    events = data['observations'].setdefault(source, {}).setdefault(region, {})
    observed = 0
    for text in dict.fromkeys(t for t in texts if valid_observation_text(t)):
        if once and text in events:
            continue
        entry = events.setdefault(text, dict(first=now, count=0))
        entry.update(last=now, count=entry['count'] + 1)
        observed += 1
    return observed


def record(proj, texts, source, *, region='', installation=None, once=False):
    with importing(proj):
        meta = proj.meta
        require_active_runtime(meta)
        if installation is not None:
            require_installation(meta, installation)
        if not meta.get('game_dir'):
            return 0
        proj._bind_extraction_files(meta)
        data = read_runtime(proj)
        if data.get('paused'):
            return 0
        observed = _observe(data, texts, source, region, once=once)
        if observed:
            save_json(proj.runtime_path, data)
        return observed


def legacy_loopback_eligible(proj):
    # Unversioned loaders can outlive a switch or removal of their installation.
    meta = proj.meta
    return (len(proj.get_installations()) == 1
            and not meta.get('runtime_loopback_ambiguous'))


def _missed_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _missed_texts(directory):
    root = Path(directory).resolve()
    texts = {}
    found = False
    for folder in (root, root / 'game'):
        path = folder / 'nexttrans_missed.json'
        if not path.resolve().is_relative_to(root):
            raise ValueError('漏翻文件路径超出安装目录')
        try:
            data = load_json(path)
        except FileNotFoundError:
            continue
        except ValueError as e:
            raise ValueError(f'漏翻文件格式无效：{path.name}') from e
        if not isinstance(data, dict):
            raise ValueError(f'漏翻文件格式无效：{path.name}')
        found = True
        texts.update((text, None) for text in data if valid_observation_text(text))
    return texts, found


def import_missed(proj, directory, *, installation=None, allow_inactive=False):
    """Read cumulative Ren'Py files; each exact key supplies one detection only."""
    with importing(proj):
        meta = proj.meta
        require_active_runtime(meta)
        key = _make_install_id(directory) if directory else ''
        if installation is not None:
            require_installation(meta, installation)
        if key != installation_key(meta):
            if not allow_inactive or not any(
                row['game_dir'] and _make_install_id(row['game_dir']) == key and row.get('engine') == 'renpy'
                for row in proj.get_installations()
            ):
                raise RuntimeConflict('当前安装已切换，请刷新后重试')
        elif not directory or meta.get('engine') != 'renpy':
            raise ValueError('当前安装没有 Ren’Py 漏翻文件入口')
        _, ui_path, path, _ = proj.extraction_paths({**meta, 'game_dir': directory})
        data = read_runtime(proj, key=key, path=path, ui_path=ui_path)
        if data.get('paused'):
            return dict(imported=0, repeated=0, status='paused')
        texts, found = _missed_texts(directory)
        if not texts:
            return dict(imported=0, repeated=0, status='empty', note=(
                '漏翻文件中没有原文' if found else '未发现 nexttrans_missed.json'))
        consumed = set(data.get('missed_seen', []))
        pending = [text for text in texts if _missed_hash(text) not in consumed]
        imported = _observe(data, pending, 'runtime_missed', once=True) if pending else 0
        if imported:
            save_json(path, data)
        return dict(imported=imported, repeated=len(texts) - imported, status='refreshed')


def _ocr_key(text):
    return ''.join(unicodedata.normalize('NFKC', text).casefold().split())


def _ocr_candidates(queries, originals):
    """Index only pending OCR keys. A single substitution leaves one half intact."""
    keys = {_ocr_key(text) for text in queries}
    if not keys:
        return {}
    halves = {}
    for key in keys:
        if 8 <= len(key) <= 512:
            middle = len(key) // 2
            halves.setdefault((len(key), 0, key[:middle]), set()).add(key)
            halves.setdefault((len(key), 1, key[middle:]), set()).add(key)
    exact, near = {}, {}
    for text in originals:
        key = _ocr_key(text)
        if key in keys:
            exact[key] = text if key not in exact else ''
        if not 8 <= len(key) <= 512:
            continue
        middle = len(key) // 2
        for part, fragment in enumerate((key[:middle], key[middle:])):
            for candidate in halves.get((len(key), part, fragment), ()):
                if candidate in exact or near.get(candidate) == '':
                    continue
                if sum(a != b for a, b in zip(key, candidate)) == 1:
                    near[candidate] = text if candidate not in near else ''
    return near | exact


def _observation_rows(proj, data):
    events = [(source, region, text, info)
              for source, regions in data['observations'].items()
              for region, records in regions.items() for text, info in records.items()]
    if not events:
        return []
    original_sources = proj.extracted_sources()
    originals = set(original_sources)
    translated = proj.get_nonempty_cached_keys({item[2] for item in events})
    pending_ocr = {text for source, _, text, _ in events
                   if source == 'ocr' and text not in originals and text not in translated}
    normalized = _ocr_candidates(pending_ocr, original_sources)
    rows = []
    for source, region, text, info in events:
        if text in translated:
            status, action = 'check_mount', '已有译文，检查挂载'
        elif text in originals:
            status, action = ('confirmed', '已收录，待译') if text in data['texts'] else ('untranslated', '待译')
        elif source == 'ocr':
            status, action = 'ocr_review', 'OCR 待校对'
        else:
            status, action = 'missing_static', '静态未检出'
        review = status in ('ocr_review', 'missing_static')
        similar = normalized.get(_ocr_key(text), '') if status == 'ocr_review' else ''
        rows.append(dict(**{k: info[k] for k in ('first', 'last', 'count')},
                         installation=data['installation'], source=source, region=region, text=text,
                         status=status, action=action, similar=similar, review=review))
    return sorted(rows, key=lambda row: -row['last'])


def _confirm(proj, data, body):
    text = body['confirm']
    source, region = body.get('source'), body.get('region', '')
    if not isinstance(text, str) or not text.strip() or not isinstance(region, str):
        raise ValueError('待确认的来源、区域或原文无效')
    if source is None:
        matches = [name for name, regions in data['observations'].items() if text in regions.get(region, {})]
        if len(matches) > 1:
            raise RuntimeConflict('原文有多个观察来源，请指定来源后重试')
        source = matches[0] if matches else ''
    if not isinstance(source, str):
        raise ValueError('待确认的来源无效')
    if text not in data['observations'].get(source, {}).get(region, {}):
        raise RuntimeConflict('待确认的观察记录已不存在，请刷新')
    if text in proj.extracted_sources() or proj.get_nonempty_cached_keys([text]):
        return
    data['texts'].setdefault(text, source)
    if source == 'ocr' and region:
        data.setdefault('ocr_regions', {})[text] = region
    ui = load_json(proj.ui_path, {'items': []})
    merge_runtime(load_json(proj.contexts_path, {}), ui, data)
    with transaction(proj, [proj.runtime_path, proj.ui_path]):
        save_json(proj.runtime_path, data)
        save_json(proj.ui_path, ui)


def runtime_selection(proj, body, *, require_observed=True):
    if not isinstance(body, dict):
        raise ValueError('运行期选句格式无效')
    texts = body.get('texts')
    if not isinstance(texts, list) or not texts or any(not isinstance(s, str) or not s.strip() for s in texts):
        raise ValueError('texts 必须包含至少一条有效原文')
    with importing(proj):
        meta = proj.meta
        require_installation(meta, body.get('installation'))
        originals = set(proj.extracted_sources())
        if require_observed:
            data = read_runtime(proj)
            observed = {text for regions in data['observations'].values()
                        for records in regions.values() for text in records}
            originals.intersection_update(observed)
        if any(text not in originals for text in texts):
            raise RuntimeConflict('所选原文尚未收录或已变更，请刷新')
        return list(dict.fromkeys(texts))


def review_observations(proj, body):
    op = body.get('op', 'list')
    if op not in ('list', 'pause', 'clear', 'export'):
        raise ValueError('未知的运行期记录操作')
    offset = body.get('offset', 0)
    if type(offset) is not int or offset < 0:
        raise ValueError('offset 必须为非负整数')
    confirming = op == 'list' and 'confirm' in body
    with importing(proj):
        meta = proj.meta
        require_active_runtime(meta)
        if op != 'list' or confirming or body.get('installation') is not None:
            require_installation(meta, body.get('installation'))
        proj._bind_extraction_files(meta)
        data = read_runtime(proj)
        if op in ('pause', 'clear'):
            from core.ocr.runtime_observer import reset_runtime_ocr
            if op == 'pause':
                if type(body.get('paused')) is not bool:
                    raise ValueError('paused 必须为布尔值')
                data['paused'] = body['paused']
            else:
                if body.get('confirm') is not True:
                    raise ValueError('清空观察记录需要确认')
                seen = set(data.get('missed_seen', []))
                for records in data['observations'].get('runtime_missed', {}).values():
                    seen.update(_missed_hash(text) for text in records)
                data.update(observations={}, missed_seen=sorted(seen))
            save_json(proj.runtime_path, data)
            reset_runtime_ocr(proj.dir)
        if confirming:
            _confirm(proj, data, body)
        rows = _observation_rows(proj, data)
        pending = {row['text'] for row in rows if row['status'] in ('confirmed', 'untranslated')}
        response = dict(installation=data['installation'], total=len(rows), items=rows[offset:offset + 50],
                        paused=bool(data.get('paused')), pending_count=len(pending),
                        pending_characters=sum(map(len, pending)),
                        renpy_refresh_available=bool(meta.get('game_dir')) and meta.get('engine') == 'renpy',
                        loopback_available=bool(meta.get('game_dir')) and meta.get('engine') in ('rpgmaker', 'tyrano'),
                        project=proj.stats() if confirming else None)
        if op == 'export':
            response['export'] = dict(version=1, project_id=proj.id, installation=data['installation'], items=rows)
        return response
