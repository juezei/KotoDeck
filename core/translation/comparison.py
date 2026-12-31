"""Use the same exact set of lines for estimates, dispatch, and resumption."""
from core.common import iter_source_texts
from core.library.translation_sources import ignores_mtool, mtool_mode_updates
from .translation_scope import checked_scope, drop_blank_auto_entries


SCOPES = {'missing': '查漏补缺', 'full': '全量重译', 'added': '仅翻译更新新增', 'changed': '重翻改句'}


def check_scope(value):
    if not isinstance(value, str) or value not in SCOPES:
        raise ValueError('翻译范围须为 missing、full、added 或 changed')
    return value


def translation_inputs(proj, dc, ui, sources, cfg, *, estimate=False):
    """Remove old drafts from the in-memory prompt only. Keep successful edits in SQLite."""
    mode = check_scope(cfg.get('translation_scope', 'missing'))
    with checked_scope(proj, cfg):
        meta = proj.meta
        reuse = mode == 'missing' and 'translation_scope' in cfg
        if not estimate and (reuse or mode == 'full') and hasattr(proj, 'cache_store'):
            disabled = ignores_mtool(meta)
            if (reuse and disabled) or (mode == 'full' and not disabled and proj.stats().get('has_mtool')):
                proj.save_meta(**mtool_mode_updates(meta, reuse))
        if estimate and reuse and ignores_mtool(meta):
            cache = proj.load_cache(include_inactive=True)
        else:
            cache = proj.load_cache()
        drop_blank_auto_entries(proj, cache, sources)
        if mode in ('added', 'changed'):
            eligible = {src for src, item in iter_source_texts(dc, ui) if item.get('update_status') == mode}
            sources = [src for src in sources if src in eligible]
        if mode in ('full', 'changed'):
            protected = proj.get_locked_keys().union(cfg.get('scope_completed') or ())
            # A blank explicit lock is still excluded from a full run.
            for src in sources:
                if src in protected:
                    cache.setdefault(src, '')
                else:
                    cache.pop(src, None)
    return cache, sources
