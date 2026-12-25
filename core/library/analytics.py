"""专项 E：游戏库游玩时长统计、年度游玩热力图与批量多源元数据刮削引擎。"""
from datetime import date, datetime, timedelta
import time

from core.library.batch_scrape import (
    _save_batch_history,
    _snapshot_project_meta,
    compute_safe_meta_patch,
)
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.library.scrape_matcher import evaluate_scrape_candidates

_MAX_DAILY_DAYS = 400


def record_play_session(proj, elapsed_sec: int, ended_at: float | None = None) -> dict:
    """将本次游玩时长累加到项目 meta.play_seconds 与按日分布 play_daily 中。"""
    sec = max(0, int(elapsed_sec or 0))
    now_ts = int(ended_at if ended_at is not None else time.time())
    day_key = datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d")

    prev_sec = int(proj.meta.get("play_seconds") or 0)
    raw_daily = proj.meta.get("play_daily")
    daily = dict(raw_daily) if isinstance(raw_daily, dict) else {}
    if sec > 0:
        daily[day_key] = int(daily.get(day_key) or 0) + sec
        if len(daily) > _MAX_DAILY_DAYS:
            for old_k in sorted(daily.keys())[:-_MAX_DAILY_DAYS]:
                daily.pop(old_k, None)

    proj.save_meta(
        play_seconds=prev_sec + sec,
        last_played_at=now_ts,
        play_daily=daily,
    )
    return {"play_seconds": prev_sec + sec, "day": day_key, "day_seconds": int(daily.get(day_key) or 0)}


def _calc_streaks(day_seconds: dict[str, int]) -> tuple[int, int]:
    active_days = sorted(d for d, s in day_seconds.items() if s > 0)
    if not active_days:
        return 0, 0
    best = cur = 1
    prev_d = date.fromisoformat(active_days[0])
    for ds in active_days[1:]:
        d = date.fromisoformat(ds)
        if (d - prev_d).days == 1:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
        prev_d = d
    return len(active_days), best


def compute_library_analytics(projects, year: int | None = None) -> dict:
    """汇总整个游戏库的游玩时长排行、状态/引擎分布与年度每日热力图。"""
    target_year = int(year or datetime.now().year)
    year_prefix = f"{target_year}-"

    total_games = len(projects)
    total_play_seconds = 0
    total_launches = 0
    translated_games = 0
    official_zh_games = 0
    mounted_games = 0
    dict_translated_games = 0
    covered_games = 0
    missing_meta_games = 0

    status_counts = {"unplayed": 0, "playing": 0, "completed": 0, "dropped": 0}
    engine_counts: dict[str, int] = {}
    daily_map: dict[str, int] = {}
    ranking_rows = []
    available_years = {target_year}

    for p in projects:
        m = p.meta
        psec = int(m.get("play_seconds") or 0)
        lcnt = int(m.get("launch_count") or 0)
        total_play_seconds += psec
        total_launches += lcnt

        has_cov = bool(p.cover_path())
        if has_cov:
            covered_games += 1
        if not (m.get("title_zh") or "").strip() or not has_cov:
            missing_meta_games += 1

        is_official = m.get("translation_mode") == "official_zh"
        is_mounted = bool(m.get("hook_installed"))
        has_dict = p.count_cache() > 0
        if is_official:
            official_zh_games += 1
        elif is_mounted:
            mounted_games += 1
        elif has_dict:
            dict_translated_games += 1
        if is_official or is_mounted or has_dict:
            translated_games += 1

        st = m.get("play_status") or ("playing" if (psec > 0 or lcnt > 0) else "unplayed")
        if st not in status_counts:
            st = "unplayed"
        status_counts[st] += 1

        eng = (m.get("engine") or "unknown").lower()
        eng_group = "rpgmaker" if eng.startswith("rpgmaker") else eng
        engine_counts[eng_group] = engine_counts.get(eng_group, 0) + 1

        raw_daily = m.get("play_daily")
        if isinstance(raw_daily, dict) and raw_daily:
            for ds, sec in raw_daily.items():
                try:
                    s_val = int(sec or 0)
                    y_val = int(str(ds)[:4])
                except (ValueError, TypeError):
                    continue
                if s_val <= 0:
                    continue
                available_years.add(y_val)
                if str(ds).startswith(year_prefix):
                    daily_map[str(ds)] = daily_map.get(str(ds), 0) + s_val
        elif psec > 0:
            # 兼容历史版本未记录 play_daily 的项目：按最后游玩时间兜底映射
            fallback_ts = int(m.get("last_played_at") or m.get("last_launched_at") or 0)
            if fallback_ts > 0:
                dt = datetime.fromtimestamp(fallback_ts)
                available_years.add(dt.year)
                ds = dt.strftime("%Y-%m-%d")
                if ds.startswith(year_prefix):
                    daily_map[ds] = daily_map.get(ds, 0) + psec

        disp = (m.get("title_zh") or m.get("name") or p.id).strip()
        if psec > 0 or lcnt > 0:
            ranking_rows.append({
                "id": p.id,
                "title": disp,
                "original_title": m.get("original_title", ""),
                "engine": eng,
                "play_seconds": psec,
                "launch_count": lcnt,
                "play_status": st,
                "last_played_at": int(m.get("last_played_at") or m.get("last_launched_at") or 0),
                "has_cover": has_cov,
                "cover_url": f"/api/projects/{p.id}/cover?t={int(m.get('updated_at') or 0)}" if has_cov else "",
            })

    ranking_rows.sort(key=lambda x: (x["play_seconds"], x["launch_count"]), reverse=True)

    # 生成完整年度每日网格（供前端直接渲染 52/53 周热力图）
    start_day = date(target_year, 1, 1)
    end_day = date(target_year, 12, 31)
    max_day_sec = max(daily_map.values(), default=0)
    heatmap_days = []
    cur_d = start_day
    while cur_d <= end_day:
        ds = cur_d.isoformat()
        sec = daily_map.get(ds, 0)
        if sec <= 0:
            lvl = 0
        elif max_day_sec <= 1800:
            lvl = 2 if sec >= 600 else 1
        else:
            ratio = sec / max_day_sec
            lvl = 4 if ratio >= 0.75 else (3 if ratio >= 0.45 else (2 if ratio >= 0.2 else 1))
        heatmap_days.append({"date": ds, "seconds": sec, "level": lvl})
        cur_d += timedelta(days=1)

    active_days, longest_streak = _calc_streaks(daily_map)
    peak_day = max(daily_map.items(), key=lambda kv: kv[1])[0] if daily_map else ""

    return {
        "year": target_year,
        "available_years": sorted(available_years, reverse=True),
        "overview": {
            "total_games": total_games,
            "total_play_seconds": total_play_seconds,
            "total_launches": total_launches,
            "translated_games": translated_games,
            "official_zh_games": official_zh_games,
            "mounted_games": mounted_games,
            "dict_translated_games": dict_translated_games,
            "covered_games": covered_games,
            "missing_meta_games": missing_meta_games,
            "active_days": active_days,
            "longest_streak": longest_streak,
            "peak_day": peak_day,
            "peak_day_seconds": daily_map.get(peak_day, 0) if peak_day else 0,
        },
        "status_counts": status_counts,
        "engine_counts": engine_counts,
        "top_played": ranking_rows[:15],
        "heatmap": heatmap_days,
    }


def _pick_best_candidate(results: list[dict], *, has_rj: bool, target_meta: dict | None = None) -> dict | None:
    ev = evaluate_scrape_candidates(target_meta, results, has_rj=has_rj)
    return ev.get("best")


def batch_scrape_projects(
    projects,
    *,
    only_missing: bool = True,
    apply_cover: bool = True,
    sources: list[str] | None = None,
    progress_cb=None,
    stop_event=None,
    timeout: float = 8.0,
) -> dict:
    """批量为游戏库补全中文译名、原名、社团与高清封面，疑似冲突交由用户确认并记录可撤销批次。"""
    targets = []
    for p in projects:
        m = p.meta
        cur_zh = str(m.get("title_zh") or "").strip()
        need_zh = not is_real_chinese_title(cur_zh) or is_polluted_dir_title(cur_zh, str(m.get("game_dir") or ""))
        need_cov = apply_cover and (not bool(p.cover_path()) or bool(m.get("cover_is_icon", False)))
        if not only_missing or need_zh or need_cov:
            targets.append(p)

    total = len(targets)
    updated = skipped = failed = needs_confirm = 0
    details = []
    undo_records = []
    catalog = get_default_catalog()

    if progress_cb:
        progress_cb({
            "phase": "scraping",
            "done": 0,
            "total": total,
            "percent": 100 if total == 0 else 0,
            "updated": 0,
            "skipped": 0,
            "failed": 0,
            "needs_confirm": 0,
        })

    for idx, proj in enumerate(targets, start=1):
        if stop_event and stop_event.is_set():
            break
        m = proj.meta
        from core.library.batch_scrape import _clean_scrape_query
        q, rj = _clean_scrape_query(m)
        pname = (m.get("title_zh") or m.get("name") or proj.id).strip()

        try:
            agg = search_metadata(query=q, rj_code=rj, sources=sources, catalog=catalog, timeout=timeout)
            ev = evaluate_scrape_candidates(m, agg.get("results") or [], has_rj=bool(rj))
            if ev["status"] == "empty":
                skipped += 1
                details.append({"project_id": proj.id, "name": pname, "status": "skipped", "reason": "未找到候选"})
            elif ev["status"] == "needs_confirm":
                needs_confirm += 1
                top_reasons = (ev["candidates"][0].get("reasons") or []) if ev["candidates"] else []
                details.append({
                    "project_id": proj.id,
                    "name": pname,
                    "status": "needs_confirm",
                    "reason": "；".join(top_reasons[:2]) if top_reasons else "低置信度或疑似续作/开发商冲突，已转入待确认队列",
                    "proposed": {},
                    "cover_url": "",
                    "candidates": ev["candidates"],
                    "conflicts": ev["conflicts"],
                })
            else:
                best = ev["best"]
                patch = compute_safe_meta_patch(proj, best, apply_cover=apply_cover)
                upd = patch["meta_updates"]
                cov_url = patch["cover_url"]
                before = _snapshot_project_meta(proj) if (upd or cov_url) else None

                if upd:
                    proj.save_meta(**upd)

                added_cover = ""
                if cov_url:
                    cov_src = str(best.get("source") or "").strip().lower()
                    try:
                        added_cover = str(
                            download_cover_to_project(
                                proj, cov_url, timeout=timeout, reject_low_quality=True, cover_source=cov_src
                            )
                            or ""
                        )
                    except TypeError:
                        try:
                            added_cover = str(download_cover_to_project(proj, cov_url, timeout=timeout) or "")
                        except Exception:
                            added_cover = ""
                    except Exception:
                        added_cover = ""

                if upd or added_cover:
                    updated += 1
                    undo_records.append({
                        "project_id": proj.id,
                        "before": before,
                        "added_cover": added_cover,
                        "applied_fields": list(upd.keys()) + (["cover"] if added_cover else []),
                    })
                    try:
                        catalog.record_from_project(proj)
                    except Exception:
                        pass
                    details.append({
                        "project_id": proj.id,
                        "name": proj.meta.get("title_zh") or pname,
                        "status": "updated",
                        "fields": list(upd.keys()) + (["cover"] if added_cover else []),
                    })
                else:
                    skipped += 1
                    details.append({"project_id": proj.id, "name": pname, "status": "skipped", "reason": "无需更新"})
        except Exception as e:
            failed += 1
            details.append({"project_id": proj.id, "name": pname, "status": "failed", "reason": str(e)})

        if progress_cb:
            pct = int(round(idx / total * 100)) if total > 0 else 100
            progress_cb({
                "phase": "scraping",
                "done": idx,
                "total": total,
                "percent": pct,
                "current_name": pname,
                "updated": updated,
                "skipped": skipped,
                "failed": failed,
                "needs_confirm": needs_confirm,
            })

    batch_id = _save_batch_history(undo_records)
    return {
        "batch_id": batch_id,
        "total": total,
        "updated": updated,
        "needs_confirm": needs_confirm,
        "skipped": skipped,
        "failed": failed,
        "cancelled": bool(stop_event and stop_event.is_set()),
        "details": details[:100],
    }
