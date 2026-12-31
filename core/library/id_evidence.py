"""Local store references are search hints until independently verified."""


def evidence(meta):
    if 'id_evidence' in meta:
        return meta['id_evidence'] or []
    key = meta.get('active_installation_id')
    for row in meta.get('installations') or []:
        if row.get('id') == key and 'id_evidence' in row:
            return row['id_evidence'] or []
    if meta.get('game_dir') and (meta.get('steam_app_id') or meta.get('rj_code')):
        from core.library.local_anchors import store_evidence
        rows = store_evidence(meta['game_dir'])
        for site, field in [('steam', 'steam_app_id'), ('dlsite', 'rj_code')]:
            if meta.get(field) and not any(row['site'] == site and row['value'] == meta[field] for row in rows):
                rows.append(dict(site=site, value=str(meta[field]), kind='unknown', file='旧记录 · 出处未知', installation_id=key))
        return rows
    return []


def confirmed(meta, site):
    return (meta.get('confirmed_store_ids') or {}).get(site) or (meta.get('external_ids') or {}).get(site)


def conflicts(meta):
    rows = evidence(meta)
    for site, field in [('steam', 'steam_app_id'), ('dlsite', 'rj_code')]:
        values = {r['value'] for r in rows if r['site'] == site}
        if meta.get(field):
            values.add(str(meta[field]))
        trusted = confirmed(meta, site)
        if trusted and meta.get(field) and str(meta[field]) != str(trusted):
            return f'编号冲突：{site} {meta[field]} 与已确认的 {trusted}'
        if len(values) > 1 and not trusted:
            return '编号冲突，需确认：' + '；'.join(f"{r['site']} {r['value']}（{r['file']}）" for r in rows)
    return ''


def pending_sites(meta):
    return {r['site'] for r in evidence(meta) if not confirmed(meta, r['site'])}


def active_fields(meta, target):
    if 'id_evidence' not in target:
        from core.library.local_anchors import extract_local_game_anchors
        info = extract_local_game_anchors(target['game_dir'], target.get('engine', ''))
        target.update({key: info.get(key) for key in ('id_evidence', 'internal_title', 'developer')})
    fields = {'internal_title': target.get('internal_title', '')}
    for site, field in [('steam', 'steam_app_id'), ('dlsite', 'rj_code')]:
        values = {r['value'] for r in target.get('id_evidence') or [] if r['site'] == site}
        # A manually cleared number is also a decision. Keep it cleared on version changes.
        if site not in (meta.get('confirmed_store_ids') or {}) and not confirmed(meta, site) and (
            site in pending_sites(meta) or values
        ):
            fields[field] = next(iter(values)) if len(values) == 1 else ''
    return fields


def review_identity(proj, body, *, catalog=None):
    from .store_provenance import id_sources
    from adapters import installation_titles
    from .chinese_detector import extract_local_chinese_title
    from .project_cache import get_cache_lock
    from .metadata_selection import sync_edited_store_ids
    from .title_candidates import title_is_protected
    with get_cache_lock(proj.id):
        meta = proj.meta
        key = meta.get('active_installation_id', '')
        directory = meta.get('game_dir', '')
        engine = meta.get('engine', '')
        info = installation_titles(directory, engine)
        rows = evidence(meta)
        old = meta.get('title_zh', '')
        proposal = extract_local_chinese_title(directory, engine)
        allow = not title_is_protected(meta) and meta.get('title_zh_kind', '') in ('', 'local') and not conflicts(meta)
        repair = allow and old != proposal and (proposal or old in ('开始游戏', '开始遊戲', '新游戏', '設定'))
        previous = meta.get('title_review_undo', {})
        undo = (not title_is_protected(meta) and previous.get('installation') == key and previous.get('new') == old
                and meta.get('title_zh_source') == 'local_review')
        action = body.get('decision')
        if not action:
            return dict(installation=key, old=old, proposed=proposal, can_repair=bool(repair), can_undo=undo,
                        file=info.get('file', '目录'), reason=conflicts(meta) or info.get('reason', ''), evidence=rows,
                        id_sources=id_sources(meta), release_links=meta.get('release_links') or [])
        if key != body.get('installation') or old != body.get('old'):
            raise ValueError('资料或安装已变化，请重新核对')
        if action == 'confirm' and body.get('row') in rows:
            row = body['row']
            field = 'steam_app_id' if row['site'] == 'steam' else 'rj_code'
            update = {field: row['value'], 'confirmed_store_ids': {**meta.get('confirmed_store_ids', {}), row['site']: row['value']}}
            if 'id_sources' in body and body['id_sources'] != id_sources(meta):
                raise ValueError('编号已变化，请重新核对')
            sync_edited_store_ids(meta, update, hint=row)
            if catalog is not None:
                catalog.check_project_ids(meta | update)
            proj.save_meta(**update)
        elif action == 'repair' and repair and proposal == body.get('proposed'):
            fields = ('title_zh', 'title_zh_kind', 'title_zh_source', 'title_zh_evidence')
            backup = dict(installation=key, new=proposal, fields={f: meta.get(f, [] if f.endswith('evidence') else '') for f in fields})
            proj.save_meta(title_zh=proposal, title_zh_kind='local', title_zh_source='local_review',
                           title_zh_evidence=[{'source': info.get('file', '目录')}], title_review_undo=backup)
        elif action == 'undo' and undo:
            proj.save_meta(**previous['fields'], title_review_undo={})
        else:
            raise ValueError('核对结果已失效，请重新核对')
        return {'project': proj.stats()}
