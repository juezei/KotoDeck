"""Compare installation snapshots before publishing their existing journaled files."""
from contextlib import contextmanager
from contextvars import ContextVar

from core.common import iter_source_texts, load_json
from .upgrade_diff import _match_changed_pairs


_upgrade_base = ContextVar('upgrade_base', default=None)


@contextmanager
def upgrading_from(proj, files):
    """Use the previous installation only for this synchronous upgrade extraction."""
    token = _upgrade_base.set((proj, files))
    try:
        yield
    finally:
        _upgrade_base.reset(token)


def _entries(contexts, ui):
    sources = {}
    for src, row in iter_source_texts(contexts, ui):
        if row.get('type') != 'runtime':
            sources.setdefault(src, row)
    return sources


def _paired_changes(added, removed, old, new, cached):
    # Structured localization IDs survive rewrites. Line numbers can shift on insert.
    def stable_key(row):
        key = row.get('table_key') or row.get('translation_key') or row.get('localization_id')
        if key is not None:
            return row.get('file'), str(key)
        return None

    keys = {}
    for src in removed:
        key = stable_key(old[src])
        if key:
            keys[key] = src if key not in keys else None
    changed = {}
    for src in added:
        previous = keys.pop(stable_key(new[src]), None)
        if previous:
            changed[src] = previous
    paired = set(changed.values())
    pairs, _, _ = _match_changed_pairs(
        [src for src in added if src not in changed], [src for src in removed if src not in paired], cached,
    )
    changed.update((pair['new_src'], pair['old_src']) for pair in pairs)
    return changed


def compare_snapshot(proj, contexts, ui, audit, coverage):
    """Repeating an extraction with identical text preserves the pending update queue."""
    baseline = _upgrade_base.get()
    paths = (proj.contexts_path, proj.ui_path)
    if baseline and baseline[0] is proj:
        paths = baseline[1]
    old_contexts, old_ui = (load_json(path, {}) for path in paths)
    previous_audit = load_json(proj.audit_path, {})
    archive = previous_audit.get('archived_sources', {})
    old = _entries(old_contexts, old_ui)
    new = _entries(contexts, ui)
    added = [src for src in new if src not in old]
    removed = [src for src in old if src not in new]
    same_installation = paths == (proj.contexts_path, proj.ui_path)
    if not old and not (old_contexts or old_ui):
        added = []
    cached = proj.get_cached_entries_page(removed) if removed else {}
    old_rows = {src: dict(dst=dst, status='locked' if locked else 'auto')
                for src, (dst, locked) in cached.items()}
    changed = _paired_changes(added, removed, old, new, old_rows)
    paired = set(changed.values())
    for src in removed:
        row = old[src]
        archive[src] = dict(dst=old_rows.get(src, {}).get('dst', row.get('dst', '')),
                            file=row.get('file'), position=row.get('position'), changed=src in paired)
    if archive:
        audit['archived_sources'] = archive
    added_set = set(added).difference(changed)
    for src, row in iter_source_texts(contexts, ui):
        if same_installation and src in old:
            for key in ('update_status', 'previous_src', 'previous_dst'):
                if key in old[src]:
                    row[key] = old[src][key]
        elif src in changed:
            previous = changed[src]
            row.update(update_status='changed', previous_src=previous, previous_dst=archive[previous]['dst'])
        elif src in added_set:
            row['update_status'] = 'added'
    removed_count = len(removed) - len(paired)
    if same_installation and not added and not removed:
        removed_count = previous_audit.get('update_removed', 0)
    audit['update_removed'] = removed_count
    coverage.update(update_added=sum(row.get('update_status') == 'added' for row in new.values()),
                    update_changed=sum(row.get('update_status') == 'changed' for row in new.values()),
                    update_removed=removed_count)
