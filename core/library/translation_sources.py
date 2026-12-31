"""Merge aligned translations by original text, independently of manual game labels."""
from collections import defaultdict
from pathlib import Path

from core.common import iter_source_texts, validate
from .dict_preview import _classify_raw_entries, parse_dict_file
from .installations import _make_install_id


def ignores_mtool(meta):
    disabled = meta.get('mtool_excluded_installations') or []
    return bool(disabled and _make_install_id(meta.get('game_dir', '')) in disabled)


def mtool_mode_updates(meta, reuse):
    disabled = set(meta.get('mtool_excluded_installations') or [])
    key = _make_install_id(meta.get('game_dir', ''))
    if reuse:
        disabled.discard(key)
    else:
        disabled.add(key)
    return {'mtool_excluded_installations': sorted(disabled)}


def mtool_paths(directory):
    """Only auto-read named dictionaries inside the current installation."""
    if not directory:
        return []
    root = Path(directory)
    paths = []
    for folder in (root, root / 'www', root / 'game', root / 'MTool', root / 'www' / 'MTool'):
        if folder.is_dir() and folder.resolve().is_relative_to(root.resolve()):
            paths.extend(path for path in sorted(folder.glob('ManualTransFile*.json'), key=lambda p: (len(p.name), p.name))
                         if path.is_file() and not path.is_symlink())
    return paths


def comparison_summary(meta, extraction, total, existing, hint):
    from .chinese_localization import active_localization, with_comparison
    local = active_localization(meta)
    coverage = extraction.get('coverage_summary') or {}
    attempted = extraction.get('last_extract_at', meta.get('last_extract_at'))
    unknown = bool((coverage.get('scan') or {}).get('sealed') or
                   (extraction.get('extraction_summary') or {}).get('sealed') or
                   coverage.get('unread') or coverage.get('failed') or (attempted and not total))
    if extraction.get('snapshot_stale'):
        unknown = True
        total = 0
    has_mtool = bool(coverage.get('has_mtool') or meta.get('mtool_imported') or 'MTool' in hint or 'ManualTransFile' in hint)
    if not has_mtool:
        has_mtool = bool(mtool_paths(meta.get('game_dir')))
    return dict(chinese_localization=with_comparison(local, existing, total, sealed=unknown),
                existing_chinese=existing, has_mtool=has_mtool, mtool_excluded=ignores_mtool(meta),
                update_added=coverage.get('update_added', 0), update_changed=coverage.get('update_changed', 0),
                update_removed=coverage.get('update_removed', 0))


def read_mtool(paths, sources, meta, audit):
    pairs = {}
    for path in paths:
        try:
            data = parse_dict_file(str(path))['raw_dict']
        except (OSError, ValueError) as exc:
            audit.setdefault('dictionary_errors', []).append({'file': path.name, 'reason': str(exc)})
            continue
        _, candidates, _, _, invalid = _classify_raw_entries(
            data, sources, True, meta.get('engine'), meta.get('source_lang') or 'auto', reuse_mtool=True,
        )
        if invalid:
            audit.setdefault('dictionary_errors', []).append({'file': path.name, 'invalid': invalid})
        for src, row in candidates.items():
            if row['matched']:
                pairs.setdefault(src, row['dst'])
    return pairs


def _candidates(contexts, ui, stage, cached, mtool):
    engine = stage.meta.get('engine')
    builtin, dictionary = {}, {}
    pools = {'builtin': builtin, 'dictionary': dictionary, 'mtool': mtool}
    for src, item in iter_source_texts(contexts, ui):
        dst = item.get('dst')
        if not dst or validate(src, dst, engine=engine):
            continue
        pool = pools.get(item.get('translation_source') or item.get('dst_source'), builtin)
        pool.setdefault(src, dst)
    # Legacy adapters stage the entire cache, including pre-existing manual edits.
    for src, dst in stage.additions.items():
        if src not in cached and src not in mtool and not validate(src, dst, engine=engine):
            dictionary.setdefault(src, dst)
    return pools


def prepare_translations(proj, contexts, ui, audit, stage, directory):
    """Fill both extraction files and plan the cache writes for the same transaction."""
    sources = {src for src, _ in iter_source_texts(contexts, ui)}
    paths = mtool_paths(directory)
    mtool = read_mtool(paths, sources, stage.meta, audit)
    cached = proj.cache_store.translation_rows(sources)
    pools = _candidates(contexts, ui, stage, cached, mtool)
    winners = {}
    writes = defaultdict(dict)
    excluded = ignores_mtool(stage.meta)
    for src in sources:
        current, origin, locked = cached.get(src, ('', '', False))
        if locked:
            winners[src] = current
            continue
        # Recover provenance for legacy automatic imports only on exact agreement.
        if origin == 'imported' and current and any(current == pool.get(src) for pool in pools.values()):
            origin = ''
        if origin and origin not in pools and current.strip():
            winners[src] = current
            continue
        for tag, pool in pools.items():
            if tag == 'mtool' and excluded:
                continue
            dst = pool.get(src, current if origin == tag else '')
            if dst.strip():
                winners[src] = dst
                if dst != current or tag != origin:
                    writes[tag][src] = dst
                break
    for src, item in iter_source_texts(contexts, ui):
        origin = item.get('translation_source') or item.get('dst_source') or 'builtin'
        if origin == 'mtool' and excluded:
            item['dst'] = ''
        elif item.get('dst') and validate(src, item['dst'], engine=stage.meta.get('engine')):
            item['dst'] = ''
        elif not item.get('dst') and src in mtool and winners.get(src) == mtool[src]:
            item.update(dst=mtool[src], translation_source='mtool')
    covered = {src for src, dst in winners.items() if dst.strip()}
    audit['existing_chinese'] = len(covered)
    audit['missing'] = len(sources - covered)
    audit['has_mtool'] = bool(paths or mtool)
    return writes, covered
