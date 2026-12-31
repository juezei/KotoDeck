"""Project API for local runtime observations."""
from core.library.project_cache import get_cache_lock
from core.library.runtime_sources import (
    RuntimeConflict, import_missed, require_installation, review_observations, runtime_selection,
)
from core.ocr.runtime_observer import start_runtime_ocr, stop_runtime_ocr, tick_runtime_ocr
from core.translation.budget import estimate_project_translation
from core.translation.translation_scope import quote_token, snapshot
from server.routes_queue import build_translate_cfg


def handle_project_runtime_records(handler, proj, action, body, *, load_settings_fn):
    if action not in ('runtime-observations', 'import-missed'):
        return False
    try:
        op = body.get('op')
        if action == 'import-missed' or op == 'refresh':
            offset = body.get('offset', 0)
            if type(offset) is not int or offset < 0:
                raise ValueError('offset 必须为非负整数')
            with get_cache_lock(proj.id):
                meta = proj.meta
                if action != 'import-missed' or 'installation' in body:
                    require_installation(meta, body.get('installation'))
                result = import_missed(proj, meta.get('game_dir'))
                response = review_observations(proj, {'offset': offset})
                response.update(result=result, project=proj.stats())
        elif op == 'ocr-start':
            response = start_runtime_ocr(proj, body)
        elif op == 'ocr-stop':
            response = stop_runtime_ocr(proj, body)
        elif op == 'ocr-tick':
            response = tick_runtime_ocr(proj, body)
        elif op == 'estimate':
            with get_cache_lock(proj.id):
                sources = runtime_selection(proj, body)
                revision = snapshot(proj)
                cfg = build_translate_cfg(proj, {}, load_settings_fn())
                response = estimate_project_translation(proj, cfg, sources=sources)
                response['selection_token'] = quote_token(proj, revision, sources, response)
        else:
            response = review_observations(proj, body)
    except RuntimeConflict as exc:
        handler._send_json(409, {'error': str(exc)})
    except ValueError as exc:
        handler._send_json(400, {'error': str(exc)})
    else:
        handler._send_json(200, response)
    return True
