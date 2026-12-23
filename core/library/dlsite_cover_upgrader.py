"""三轨权威封面源优先级、标题源选举与日文作品 DLsite 高清封面二次升级通道。"""
import os
import re
import threading
import time

from core.library.batch_scrape import _clean_scrape_query
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_likely_japanese_title, is_real_chinese_title
from core.library.scrape_matcher import evaluate_scrape_candidates

_DLSITE_QUEUE_LOCK = threading.Lock()
_DLSITE_PENDING_QUEUE: list[tuple[object, bool, float]] = []
_DLSITE_PENDING_KEYS: dict[tuple[str, str], int] = {}
_DLSITE_WORKER_RUNNING = False

_COVER_SOURCE_PRIORITY_JP = {
    "dlsite": 1, "steam": 2, "bangumi": 3, "vndb": 4, "ymgal": 5, "booth": 6, "itchio": 7,
}
_COVER_SOURCE_PRIORITY_EN = {
    "steam": 1, "itchio": 2, "vndb": 3, "dlsite": 4, "bangumi": 5, "ymgal": 6, "booth": 7,
}
_COVER_SOURCE_PRIORITY_DEFAULT = {
    "steam": 1, "dlsite": 2, "bangumi": 3, "vndb": 4, "itchio": 5, "ymgal": 6, "booth": 7,
}
_ZH_TITLE_SOURCE_PRIORITY = {
    "steam": 1, "dlsite": 2, "bangumi": 3, "vndb": 4, "ymgal": 5, "booth": 6, "itchio": 7,
}


def select_cover_priority(meta: dict) -> dict[str, int]:
    """按语种/作品特征选择三轨权威封面源优先级（与中文标题源解耦）。"""
    rj = str(meta.get("rj_code") or "").strip()
    orig_txt = f"{meta.get('original_title') or ''} {meta.get('name') or ''}".strip()
    if is_likely_japanese_title(orig_txt, rj_code=rj):
        return _COVER_SOURCE_PRIORITY_JP
    has_cjk = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", orig_txt))
    has_latin = bool(re.search(r"[A-Za-z]", orig_txt))
    if has_latin and not has_cjk:
        return _COVER_SOURCE_PRIORITY_EN
    return _COVER_SOURCE_PRIORITY_DEFAULT


def pick_best_zh_title(ev: dict, fallback_best: dict | None = None) -> tuple[str, str]:
    """按独立中文标题源优先级，从同作品候选中选出最权威的中文译名。"""
    zh_cands: list[tuple[int, int, str, str]] = []
    for idx, c in enumerate(ev.get("candidates") or []):
        if not isinstance(c, dict) or c.get("relation") != "same":
            continue
        t = str(c.get("title_zh") or "").strip()
        if not is_real_chinese_title(t):
            continue
        src = str(c.get("source") or "").strip().lower()
        zh_cands.append((_ZH_TITLE_SOURCE_PRIORITY.get(src, 9), idx, t, src))
    if zh_cands:
        zh_cands.sort(key=lambda x: (x[0], x[1]))
        return zh_cands[0][2], zh_cands[0][3]
    if isinstance(fallback_best, dict):
        t = str(fallback_best.get("title_zh") or "").strip()
        if is_real_chinese_title(t):
            return t, str(fallback_best.get("source") or "online_db").strip().lower()
    return "", ""


AUTH_COVER_COOLDOWN_SECONDS = 7 * 86400


def cover_upgrade_flags(
    proj,
    *,
    ignore_cooldown: bool = False,
    cooldown_seconds: float = AUTH_COVER_COOLDOWN_SECONDS,
) -> tuple[bool, bool, bool]:
    """返回 (need_auth_cover, is_local_cover, need_general_bing)。"""
    from core.library.import_hygiene import is_low_info_local_cover

    m = proj.meta
    cov_path = proj.cover_path()
    has_cov = bool(cov_path)
    cur_src = str(m.get("cover_source") or "").strip().lower()
    if has_cov and cur_src == "manual":
        return False, False, False
    is_icon = bool(m.get("cover_is_icon", False))
    has_remote = bool(str(m.get("cover_url_remote") or "").strip())
    is_local_cover = has_cov and (not is_icon) and (not has_remote)
    low_info_local = is_local_cover and is_low_info_local_cover(cov_path)
    need_general_bing = (not has_cov) or is_icon or low_info_local
    need_auth = (not has_cov) or is_icon or is_local_cover
    if need_auth and is_local_cover and not low_info_local and not ignore_cooldown and cooldown_seconds > 0:
        try:
            checked_at = float(m.get("auth_cover_checked_at") or 0.0)
        except (TypeError, ValueError):
            checked_at = 0.0
        if checked_at > 0 and (time.time() - checked_at) < cooldown_seconds:
            need_auth = False
    return need_auth, is_local_cover, need_general_bing


def upgrade_jp_covers_from_dlsite(
    projects: list,
    *,
    timeout: float = 10.0,
    cooldown_seconds: float = 7 * 86400,
    force: bool = False,
) -> dict:
    """二次升级通道：对日文/RJ 作品补充查询 DLsite，命中精确 same 匹配即换用 DLsite 高清封面（跳过手动封面，7 天冷却）。"""
    from core.library.metadata_scraper import download_cover_to_project, scrape_dlsite, search_dlsite_by_keyword

    catalog = get_default_catalog()
    checked = upgraded = skipped_manual = skipped_cooldown = 0
    upgraded_ids: list[str] = []
    now_ts = time.time()

    for proj in projects:
        m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
        cur_src = str(m.get("cover_source") or "").strip().lower()
        if cur_src == "manual":
            skipped_manual += 1
            continue
        if cur_src == "dlsite":
            continue
        if not force and cooldown_seconds > 0:
            try:
                last_checked = float(m.get("dlsite_upgrade_checked_at") or 0.0)
            except (TypeError, ValueError):
                last_checked = 0.0
            if last_checked > 0 and (now_ts - last_checked) < cooldown_seconds:
                skipped_cooldown += 1
                continue
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or "").strip()
        jp_txt = f"{raw_title} {m.get('original_title') or ''} {m.get('name') or ''}".strip()
        if not is_likely_japanese_title(jp_txt, rj_code=rj):
            continue
        checked += 1
        try:
            dl_items = scrape_dlsite(rj, timeout=timeout) if rj else search_dlsite_by_keyword(raw_title, timeout=timeout)
        except Exception:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        if not dl_items:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        ev = evaluate_scrape_candidates(m, dl_items, has_rj=bool(rj))
        best_dl = next(
            (c for c in (ev.get("candidates") or []) if isinstance(c, dict) and c.get("source") == "dlsite" and c.get("relation") == "same" and c.get("cover_url")),
            None,
        )
        if not best_dl:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        try:
            download_cover_to_project(proj, str(best_dl["cover_url"]), timeout=timeout, reject_low_quality=True, cover_source="dlsite")
            updates = {"dlsite_upgrade_checked_at": now_ts}
            rj_new = str(best_dl.get("rj_code") or "").strip().upper()
            if rj_new and not str(m.get("rj_code") or "").strip():
                updates["rj_code"] = rj_new
            if not is_real_chinese_title(str(m.get("title_zh") or "")):
                t_zh = str(best_dl.get("title_zh") or "").strip()
                if is_real_chinese_title(t_zh):
                    updates["title_zh"] = t_zh
            proj.save_meta(**updates)
            catalog.record_from_project(proj)
            upgraded += 1
            upgraded_ids.append(proj.id)
        except Exception:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue

    return {
        "checked": checked,
        "upgraded": upgraded,
        "skipped_manual": skipped_manual,
        "skipped_cooldown": skipped_cooldown,
        "upgraded_ids": upgraded_ids,
    }


_DLSITE_IDLE_EVENT = threading.Event()
_DLSITE_IDLE_EVENT.set()


def _is_dlsite_upgrade_candidate(proj) -> bool:
    m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
    cur_src = str(m.get("cover_source") or "").strip().lower()
    if cur_src in ("manual", "dlsite"):
        return False
    raw_title, rj = _clean_scrape_query(m)
    if not raw_title:
        raw_title = str(m.get("original_title") or m.get("name") or "").strip()
    jp_txt = f"{raw_title} {m.get('original_title') or ''} {m.get('name') or ''}".strip()
    return is_likely_japanese_title(jp_txt, rj_code=rj)


def _dlsite_bg_worker() -> None:
    global _DLSITE_WORKER_RUNNING
    try:
        while True:
            with _DLSITE_QUEUE_LOCK:
                if not _DLSITE_PENDING_QUEUE:
                    _DLSITE_WORKER_RUNNING = False
                    _DLSITE_IDLE_EVENT.set()
                    return
                batch = list(_DLSITE_PENDING_QUEUE)
                _DLSITE_PENDING_QUEUE.clear()
                _DLSITE_PENDING_KEYS.clear()
            for proj, item_force, item_to in batch:
                try:
                    upgrade_jp_covers_from_dlsite([proj], timeout=item_to, force=item_force)
                except Exception:
                    continue
    except Exception:
        with _DLSITE_QUEUE_LOCK:
            _DLSITE_WORKER_RUNNING = False
            _DLSITE_IDLE_EVENT.set()


def enqueue_dlsite_bg_upgrade(
    projects: list,
    *,
    timeout: float = 10.0,
    force: bool = False,
) -> bool:
    """将日文/RJ 作品加入单一去重后台队列执行 DLsite 高清封面升级（分片请求不再丢弃）。"""
    global _DLSITE_WORKER_RUNNING
    cands = [p for p in (projects or []) if _is_dlsite_upgrade_candidate(p)]
    if not cands:
        return False
    start_worker = False
    with _DLSITE_QUEUE_LOCK:
        for proj in cands:
            key = (str(getattr(proj, "id", "")), os.path.normcase(os.path.abspath(str(getattr(proj, "dir", "")))))
            idx = _DLSITE_PENDING_KEYS.get(key)
            if idx is not None and idx < len(_DLSITE_PENDING_QUEUE):
                old_p, old_f, old_to = _DLSITE_PENDING_QUEUE[idx]
                _DLSITE_PENDING_QUEUE[idx] = (old_p, bool(old_f or force), max(old_to, float(timeout)))
            else:
                _DLSITE_PENDING_KEYS[key] = len(_DLSITE_PENDING_QUEUE)
                _DLSITE_PENDING_QUEUE.append((proj, bool(force), float(timeout)))
        if not _DLSITE_WORKER_RUNNING and _DLSITE_PENDING_QUEUE:
            _DLSITE_WORKER_RUNNING = True
            _DLSITE_IDLE_EVENT.clear()
            start_worker = True
    if start_worker:
        threading.Thread(target=_dlsite_bg_worker, name="kotodeck-dlsite-upgrade", daemon=True).start()
    return True
