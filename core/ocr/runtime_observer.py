"""Opt-in, native-only runtime OCR. Sessions never enter the live translation path."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from core.library.project_cache import get_cache_lock
from core.library.runtime_sources import (
    RuntimeConflict, read_runtime, record, require_installation,
)
from core.ocr.live_ocr import compute_frame_dhash, hamming_distance
from core.ocr.live_ocr_storage import normalize_box
from core.ocr.native_bridge import native_capture_screen_box, native_ocr_bytes
from core.ocr.screen_ocr import get_foreground_process_info
from core.process_manager import GAME_PROCESSES


@dataclass
class _Session:
    id: str
    installation: str
    box: dict[str, int]
    region: str
    assert_active: Callable[[], dict]
    busy: bool = False
    candidate: int | None = None
    processed: int | None = None
    last_text: str = ''


# Access to a project's session is serialized by the project cache lock.
_sessions: dict[str, _Session] = {}


def reset_runtime_ocr(project_dir):
    _sessions.pop(project_dir, None)


def _session_for(proj, body):
    session = _sessions.get(proj.dir)
    if not session or body.get('session') != session.id or body['installation'] != session.installation:
        raise RuntimeConflict('OCR 采集会话已结束，请重新开启')
    # Validate the project that started capture, even if a new project now has the same ID.
    session.assert_active()
    return session


def start_runtime_ocr(proj, body):
    box = body.get('box')
    if isinstance(box, dict):
        coords = [box.get(key) for key in ('x1', 'y1', 'x2', 'y2')]
    else:
        coords = box if isinstance(box, list) else []
    if len(coords) != 4 or any(type(value) is not int for value in coords):
        raise ValueError('识别区域需提供四个整数坐标 x1、y1、x2、y2')
    box = normalize_box(coords)
    installation = body.get('installation')
    with get_cache_lock(proj.id):
        meta = proj.meta
        require_installation(meta, installation)
        proj._bind_extraction_files(meta)
        if read_runtime(proj).get('paused'):
            raise RuntimeConflict('当前安装已暂停观察，请先恢复')
        region = ','.join(str(box[key]) for key in ('x1', 'y1', 'x2', 'y2'))
        session = _Session(uuid4().hex, installation, box, region, proj.assert_active)
        _sessions[proj.dir] = session
        return dict(installation=installation, session=session.id, region=region, status='started')


def stop_runtime_ocr(proj, body):
    with get_cache_lock(proj.id):
        meta = proj.meta
        require_installation(meta, body.get('installation'))
        session = _session_for(proj, body)
        reset_runtime_ocr(proj.dir)
        return dict(installation=session.installation, session=session.id, status='stopped')


def _focused(proj, meta):
    foreground = get_foreground_process_info()
    active_dir = Path(meta['game_dir']).resolve()
    executable = foreground.get('exe_path')
    if executable:
        return Path(executable).resolve().is_relative_to(active_dir)
    running = GAME_PROCESSES.list_running().get(proj.id)
    return bool(running and running['pid'] == foreground.get('pid') and running['exe_path']
                and Path(running['exe_path']).resolve().is_relative_to(active_dir))


def tick_runtime_ocr(proj, body):
    with get_cache_lock(proj.id):
        meta = proj.meta
        require_installation(meta, body.get('installation'))
        session = _session_for(proj, body)
        base = dict(installation=session.installation, session=session.id, region=session.region)
        if session.busy:
            return dict(base, status='busy')
        if not _focused(proj, meta):
            session.candidate = None
            return dict(base, status='paused_unfocused')
        session.busy = True
    try:
        image = native_capture_screen_box(**session.box)
        if not image:
            return dict(base, status='native_unavailable', warning='原生截屏不可用，请检查桌面端连接')
        frame = compute_frame_dhash(image)
        with get_cache_lock(proj.id):
            current = proj.meta
            require_installation(current, session.installation)
            _session_for(proj, body)
            if session.candidate is None or hamming_distance(frame, session.candidate) > 4:
                session.candidate = frame
                return dict(base, status='stabilizing')
            if session.processed is not None and hamming_distance(frame, session.processed) <= 4:
                return dict(base, status='unchanged')
        recognized = native_ocr_bytes(image, preferred_lang=meta.get('source_lang') or 'auto')
        if not recognized:
            return dict(base, status='native_unavailable', warning='本地 WinRT OCR 不可用')
        if recognized.get('error'):
            return dict(base, status='error', warning=recognized['error'])
        text = recognized['text'].strip()
        normalized = ' '.join(text.split())
        with get_cache_lock(proj.id):
            current = proj.meta
            require_installation(current, session.installation)
            _session_for(proj, body)
            if not _focused(proj, current):
                session.candidate = None
                return dict(base, status='paused_unfocused')
            if normalized and normalized != session.last_text:
                observed = record(proj, [text], 'ocr', region=session.region, installation=session.installation)
            else:
                observed = 0
            session.processed, session.last_text = frame, normalized
            if observed:
                return dict(base, status='recorded', text=text)
            return dict(base, status='unchanged' if normalized else 'empty')
    finally:
        with get_cache_lock(proj.id):
            session.busy = False
