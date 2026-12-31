"""Prepare a read-only retry quote, then re-check its targets on confirmation."""
from adapters import get_adapter
from core.library.runtime_sources import RuntimeConflict, installation_key, runtime_selection
from core.translation.budget import estimate_project_translation
from core.translation.translation_scope import (
    approved_selection, digest, failed_map, installation_revision, protected_sources, quote_token, retry_targets, snapshot,
    validate_selection,
)


def retry_preview(proj, body, cfg, store):
    task_id = body.get('retry_task_id', '')
    queue_id = body.get('retry_queue_id', '')
    item = None
    if 'retry_queue_id' in body or 'retry_task_id' in body:
        item = store.get(queue_id)
        if not task_id or not item:
            raise RuntimeConflict('找不到原任务，请单独预览项目失败项')
    texts, reasons, token = retry_targets(proj, item, task_id)
    estimate = estimate_project_translation(proj, cfg, sources=texts)
    return {
        'scope': 'task' if item else 'project',
        'preview_token': digest(token, estimate['estimated'], estimate['pricing']),
        'installation': installation_key(proj.meta),
        'texts': texts,
        'reasons': reasons,
        'estimated': estimate['estimated'],
    }


def prepare_payload(proj, action, body, cfg, store, *, resume):
    """Only the server can create a retry selection. Persist the approved list for restart."""
    payload = dict(body)
    if 'translation_scope' in body:
        from core.translation.comparison import check_scope
        check_scope(body['translation_scope'])
        if action not in ('translate', 'auto-pipeline') or 'runtime_selection' in body or body.get('polish_all'):
            raise ValueError('请选择一种送译范围')
    if action == 'translate' and any(key in body for key in ('texts', 'selection_token', 'confirmed', 'scope_sources')):
        raise ValueError('选句和确认信息必须放在 runtime_selection 内')
    if not resume and any(key in body for key in ('retry_task_id', 'retry_queue_id', 'preview_token', 'preview')):
        if action != 'retranslate' or body.get('source') != 'failed':
            raise ValueError('重试请求必须指定失败项来源')
    if body.get('source') == 'failed' and action != 'retranslate':
        raise ValueError('请从失败项预览确认重试')
    if action != 'translate' and 'runtime_selection' in payload:
        raise ValueError('运行期选句仅适用于选句翻译')
    if not resume:
        if 'retry_selection' in payload or ('selection_kind' in payload and 'runtime_selection' not in payload):
            raise ValueError('请从任务或项目预览确认重试目标')
        payload.pop('selection_kind', None)
        payload.pop('translation_snapshot', None)
    if resume and 'selection_kind' in payload:
        kind = payload['selection_kind']
        if kind not in ('runtime_selection', 'retry_selection') or not payload.get(kind):
            raise RuntimeConflict('原任务的确认目标不完整，请重新预览')
    previous = payload.get('translation_snapshot')
    if resume and not previous:
        raise RuntimeConflict('旧任务缺少安装或原文快照，请重新预览并确认')
    revision = snapshot(proj, previous, allow_stale=action == 'auto-pipeline' and not resume)
    payload['translation_snapshot'] = revision
    if action == 'translate' and 'runtime_selection' in payload:
        selection = payload['runtime_selection']
        if not isinstance(selection, dict) or selection.get('confirmed') is not True:
            raise ValueError('送译运行期原文需要明确确认')
        if resume:
            validate_selection(proj, selection, revision)
        texts = runtime_selection(proj, selection, require_observed=not resume)
        if not resume and 'selection_token' in selection:
            estimate = estimate_project_translation(proj, cfg, sources=texts)
            if selection['selection_token'] != quote_token(proj, revision, texts, estimate):
                raise RuntimeConflict('安装已切换、选句或估价已变更，请重新预览并确认')
        payload['selection_kind'] = 'runtime_selection'
        payload['runtime_selection'] = approved_selection(proj, revision, texts)
        if not resume:
            payload['runtime_selection']['reused'] = sorted(protected_sources(proj, texts))
        elif 'reused' in selection:
            payload['runtime_selection']['reused'] = selection['reused']
    elif action == 'retranslate' and payload.get('source') == 'failed':
        payload['selection_kind'] = 'retry_selection'
        if resume:
            validate_selection(proj, payload.get('retry_selection'), revision)
        else:
            if body.get('confirmed') is not True or not body.get('preview_token'):
                raise ValueError('请先预览并确认失败项')
            preview = retry_preview(proj, body, cfg, store)
            if not preview['texts'] or body['preview_token'] != preview['preview_token']:
                raise RuntimeConflict('失败目标或估价已变化，请重新预览')
            payload['retry_selection'] = approved_selection(proj, revision, preview['texts'])
    return payload


def scoped_config(proj, payload, cfg, completed):
    revision = snapshot(proj, payload['translation_snapshot'])
    cfg['translation_snapshot'] = revision
    kind = payload.get('selection_kind')
    if not kind:
        return None
    selection = payload.get(kind)
    texts = validate_selection(proj, selection, revision)
    failures = failed_map(proj)
    completed.update(selection.get('reused', []))
    completed.update(protected_sources(proj, texts))
    cfg.update(scope_sources=texts, runtime_installation=selection['installation'],
               scope_completed=completed, polish_all=False, reset_polish=False)
    remaining = set(texts).difference(completed)
    if kind == 'retry_selection':
        cfg['_retry_failed_only'] = True
        remaining.intersection_update(failures)
        cfg['scope_completed'] = completed | set(texts).difference(remaining)
    return estimate_project_translation(proj, cfg, sources=remaining)['estimated']


def pipeline_guard(proj, body, persist_snapshot, *, resume):
    """Bind a pipeline to its starting install and checkpoint its own extraction."""
    with proj.write_scope():
        meta = proj.meta
        revision = installation_revision(proj, meta)
        adapter = get_adapter(meta.get('engine', 'renpy'))
        directory = meta.get('game_dir', '')

    def validate(stage):
        with proj.write_scope():
            if installation_revision(proj, proj.meta) != revision:
                raise RuntimeConflict('流水线安装已切换，请重新确认原文')
            if stage == 'extract' and resume:
                raise RuntimeConflict('当前原文需要重新提取，请核对后发起新任务')
            if stage == 'extracted':
                body['translation_snapshot'] = snapshot(proj)
                persist_snapshot()
            else:
                allow_stale = stage in ('start', 'extract') and not resume
                snapshot(proj, body['translation_snapshot'], allow_stale=allow_stale)
            return body['translation_snapshot']

    return adapter, directory, validate
