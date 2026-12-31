"""Bind an approved set of sources to an installation and its extraction files."""
from contextlib import contextmanager
import hashlib
import json
import os

from core.common import load_json, unique_source_texts
from core.library.installations import EXTRACTION_PREFIX
from core.library.runtime_sources import RuntimeConflict, installation_key, require_installation
from core.library.wolf_extraction import translation_ui


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def installation_revision(proj, meta):
    return digest(proj.id, meta.get('lifecycle_generation', 0), meta.get('engine'), meta.get('game_dir'),
                  meta.get('active_installation_id'), meta.get('installation_revision', 0), meta.get('fingerprint'))


def snapshot(proj, expected=None, *, allow_stale=False, reuse_files=False):
    """Caller holds write_scope. A switch away and back invalidates pending work too."""
    meta = proj.meta
    info = proj.extraction_info(meta)
    prefix = EXTRACTION_PREFIX.get(meta.get('engine'), 'text')
    report = (meta.get(f'{prefix}_extractions') or {}).get(installation_key(meta), {})
    if not allow_stale and (info.get('snapshot_stale') or report.get('stale') or report.get('retained')):
        raise RuntimeConflict(info.get('last_extract_reason') or '当前保留了旧快照，请重新提取')
    # Only reuse digests within the running worker. A restored file can have the same
    # timestamp and size, so every preview, confirmation and resume reads both files.
    previous = getattr(proj, '_translation_files', {}) if reuse_files else {}
    files = {}
    signatures = []
    for path in proj.extraction_paths(meta)[:2]:
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            signatures.append(None)
            continue
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if previous.get(path, (None,))[0] == stamp:
            files[path] = previous[path]
        else:
            with open(path, 'rb') as stream:
                files[path] = (stamp, hashlib.file_digest(stream, 'sha256').hexdigest())
        signatures.append(files[path])
    proj._translation_files = files
    current = digest(installation_revision(proj, meta), report.get('fingerprint'),
                     report.get('at', meta.get('last_extract_at')), signatures)
    if expected is not None and current != expected:
        raise RuntimeConflict('当前安装已切换或原文快照已变更，请重新预览并确认')
    return current


@contextmanager
def checked_scope(proj, cfg):
    expected = cfg.get('translation_snapshot')
    installation = cfg.get('runtime_installation')
    if not expected and not installation:
        yield
        return
    with proj.write_scope():
        if installation:
            require_installation(proj.meta, installation)
        if expected:
            snapshot(proj, expected, reuse_files=True)
        yield


def selection_token(proj, revision, texts):
    return digest(proj.id, revision, texts)


def quote_token(proj, revision, texts, estimate):
    protected = sorted(protected_sources(proj, texts))
    return digest(selection_token(proj, revision, texts), protected, estimate['estimated'], estimate['pricing'])


def drop_blank_auto_entries(proj, cache, sources):
    """A blank automatic cache row is pending. An explicit manual clear stays protected."""
    blank = [src for src in sources if src in cache and not (cache[src] or '').strip()]
    if blank:
        locked = proj.get_locked_keys()
        for src in blank:
            if src not in locked:
                del cache[src]


def protected_sources(proj, texts):
    entries = proj.get_cached_entries_page(texts)
    return {src for src, (dst, locked) in entries.items() if locked or dst.strip()}


def queue_binding(item):
    """Keep the queue's original action and selection independently of its mutable resume options."""
    payload = item['payload']
    return digest(item['id'], item['project_id'], item['action'], payload.get('source'),
                  payload.get('selection_kind'), payload.get('runtime_selection'), payload.get('retry_selection'),
                  payload.get('retry_queue_id'), payload.get('retry_task_id'), payload.get('translation_snapshot'),
                  *([payload['translation_scope']] if 'translation_scope' in payload else []))


def require_queue_binding(item):
    payload = item.get('payload')
    if (not isinstance(payload, dict) or not payload.get('translation_snapshot')
            or not item.get('scope_binding') or item['scope_binding'] != queue_binding(item)):
        raise RuntimeConflict('原任务缺少可核对的安装、快照或确认目标，请重新预览后发起任务')


def failed_map(proj):
    try:
        data = load_json(proj.failed_path, {})
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise ValueError('失败清单格式无效，已保留原文件')
    return data


def retry_targets(proj, item, task_id):
    """Project retries use the legacy map. Task retries require persisted provenance."""
    revision = snapshot(proj)
    failed = failed_map(proj)
    candidates = failed
    if item is not None:
        require_queue_binding(item)
        payload = item['payload']
        if (item.get('project_id') != proj.id or not task_id or item.get('task_id') != task_id
                or item.get('status') not in ('done', 'cancelled', 'paused_budget', 'error')
                or payload.get('translation_snapshot') != revision
                or not isinstance(item.get('failed_sources'), list)):
            raise RuntimeConflict('原任务、安装或快照不匹配，请核对任务或预览项目失败项')
        completed = set(item.get('completed_sources') or [])
        candidates = [src for src in item['failed_sources'] if isinstance(src, str) and src not in completed]
        if payload.get('selection_kind'):
            selection = payload.get(payload['selection_kind'])
            allowed = set(validate_selection(proj, selection, revision))
            candidates = [src for src in candidates if src in allowed]
    sources = proj.extracted_sources()
    if proj.meta.get('engine') == 'wolf':
        sources = unique_source_texts(load_json(proj.contexts_path, {}), translation_ui(load_json(proj.ui_path, {})))
    current = set(sources)
    eligible = [src for src in candidates if src in failed and src in current]
    completed = protected_sources(proj, eligible)
    texts = [src for src in eligible if src not in completed]
    reasons = {src: str(failed[src]) for src in texts}
    token = digest(revision, task_id, item['id'] if item else '', texts, reasons)
    return texts, reasons, token


def validate_selection(proj, selection, revision):
    if not isinstance(selection, dict) or selection.get('confirmed') is not True:
        raise ValueError('送译所选原文需要明确确认')
    require_installation(proj.meta, selection.get('installation'))
    texts = selection.get('texts')
    if (not isinstance(texts, list) or not texts or any(not isinstance(text, str) or not text for text in texts)
            or selection.get('selection_token') != selection_token(proj, revision, texts)):
        raise RuntimeConflict('原任务缺少可核对的选句快照或目标已变更，请重新预览并确认')
    return texts


def approved_selection(proj, revision, texts):
    return dict(installation=installation_key(proj.meta), confirmed=True, texts=texts,
                selection_token=selection_token(proj, revision, texts))
