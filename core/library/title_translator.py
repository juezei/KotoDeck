"""游戏中文显示名智能补全器：
按 本地代码提取 -> 多源权威库（Steam/DLsite/Bangumi/VNDB） -> 大模型玩家圈公认译名 -> 免 Key 在线直译 四层梯队，
将生肉日文/英文游戏标题补全为大家熟知或自然好读的中文译名（原名完整保留在副标题）。
"""
import json
import re
import time

from core.common import google_translate
from core.library.batch_scrape_helpers import (
    _clean_scrape_query, apply_safe_meta_patch, has_display_title, save_missing_display_title,
)
from core.library.catalog import get_default_catalog
from core.library.game_inspector import (
    extract_local_chinese_title,
    is_confirmed_local_chinese_title,
    is_real_chinese_title,
)
from core.library.metadata_scraper import search_metadata
from core.library.metadata_lookup import transient
from core.library.metadata_selection import is_anchored_store_image, verified_cover_rows
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.search_title_helper import (
    fill_hidden_search_title_zh as fill_hidden_search_title_zh,
    fill_hidden_search_titles_batch as _fill_hidden_search_titles_batch,
)
from core.translation.llm import call_llm


def _has_usable_llm(cfg: dict | None) -> bool:
    if not isinstance(cfg, dict):
        return False
    key = str(cfg.get("api_key") or "").strip()
    base = str(cfg.get("api_base") or "").strip()
    protocol = str(cfg.get("protocol") or "openai").strip().lower()
    if protocol == "ollama":
        return bool(base or cfg.get("model"))
    return bool(key and "*" not in key)


def _clean_translated_title(raw: str) -> str:
    s = str(raw or "").strip().strip("《》「」『』\"' \t\r\n")
    s = re.sub(r"\s+", " ", s)
    return s[:80]


def _llm_translate_titles_batch(items: list[dict], cfg: dict) -> dict[str, str]:
    """一次请求批量请大模型给出玩家圈公认中文译名（无公认名则给出简洁信达雅中文标题）。"""
    if not items:
        return {}
    payload_lines = []
    for it in items:
        dev_hint = f"（开发商/社团：{it['developer']}）" if it.get("developer") else ""
        rj_hint = f" [{it['rj_code']}]" if it.get("rj_code") else ""
        payload_lines.append({"id": it["id"], "title": f"{it['raw_title']}{dev_hint}{rj_hint}"})

    sys_prompt = (
        "你是资深 Galgame、Steam 与 DLsite 游戏本地化命名顾问。\n"
        "请为输入的每款日文/英文游戏返回简体中文显示名称，严格遵守以下规则：\n"
        "1. 若当前接口支持联网搜索（如 Google Search），请主动检索「<游戏原名> 中文译名」，优先采用豆瓣游戏、Steam、Bangumi 或国内玩家社区普遍认可的通用中文译名（例如 Fallen / Brand New World -> 堕落 / 崭新世界，Winter Memories -> 冬日狂想曲）。\n"
        "2. 若无现成公认译名，请将日文/英文原名准确、自然、信达雅地翻译为简洁的简体中文游戏标题（例如 Self Defense Dojo -> 防身术道场）。\n"
        "3. 输出必须包含中文汉字，不得原样返回纯英文或带日文假名的字符串，不要加书名号《》，不要附加社团名或版本号。\n"
        "4. 仅输出严格的 JSON 对象，格式为 {\"<id>\": \"<中文译名>\"}，不要输出任何解释。"
    )
    user_prompt = json.dumps(payload_lines, ensure_ascii=False)
    search_cfg = {**cfg, "enable_web_search": True}
    text = call_llm(
        search_cfg,
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    s = str(text or "").strip()
    m = re.search(r"\{[\s\S]*\}", s)
    if not m:
        return {}
    parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in parsed.items():
        cleaned = _clean_translated_title(str(v or ""))
        if is_real_chinese_title(cleaned):
            out[str(k)] = cleaned
    return out


from core.library.dlsite_cover_upgrader import (
    cover_upgrade_flags as _cover_upgrade_flags,
    upgrade_jp_covers_from_dlsite as upgrade_jp_covers_from_dlsite,
)

def _download_best_cover(proj, primary_url: str, ev: dict, timeout: float = 8.0) -> bool:
    """按三轨权威封面源优先级尝试同作品候选的高清封面，并写入显式 cover_source。"""
    from core.library.metadata_scraper import download_cover_to_project

    if not primary_url or ev.get("status") != "matched":
        return False
    seen_urls: set[str] = set()
    for row in verified_cover_rows(proj.meta, ev["accepted"]):
        url = row["cover_url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        try:
            download_cover_to_project(proj, url, timeout=timeout, reject_low_quality=True, cover_source=row["source"], candidate=row)
            return True
        except ValueError as exc:
            ev.setdefault('invalid_images', []).append(str(exc))
        except OSError as exc:
            ev.setdefault('network_errors', []).append(str(exc))
    return False


def _fallback_bing_cover(
    proj,
    raw_title: str,
    timeout: float = 8.0,
) -> bool:
    """通过搜图补找已知发行编号所指向的商店主图。"""
    from core.library.extra_scrapers import scrape_bing_images
    from core.library.http_client import source_circuit
    from core.library.metadata_scraper import download_cover_to_project

    q = str(raw_title or "").strip()
    if not q or not (proj.meta.get("rj_code") or proj.meta.get("steam_app_id")) or source_circuit.is_open("bing_img"):
        return False
    try:
        items = scrape_bing_images(q, timeout=min(timeout, 8.0), limit=6) or []
        source_circuit.record_success("bing_img")
    except Exception:
        source_circuit.record_failure("bing_img")
        return False
    for it in items:
        if not isinstance(it, dict):
            continue
        url = str(it.get("cover_url") or "").strip()
        if not url or not is_anchored_store_image(proj.meta, url):
            continue
        try:
            download_cover_to_project(proj, url, timeout=8.0, reject_low_quality=True, cover_source="bing_cdn")
            return True
        except Exception:
            continue
    return False



def _try_bing_layered(proj, raw_title: str, timeout: float = 8.0) -> bool:
    """仅无图/图标/低信息量本地图允许高置信度 Bing 兜底；严禁任何 Bing 搜图覆盖正常本地图。"""
    _, _, need_general_bing = _cover_upgrade_flags(proj)
    if need_general_bing:
        return _fallback_bing_cover(proj, raw_title, timeout=timeout)
    return False


def _upgrade_cover_from_online(
    proj,
    raw_title: str,
    rj: str,
    catalog,
    timeout: float,
    *,
    bing_cover_fallback: bool = False,
    ignore_cooldown: bool = False,
) -> tuple[bool, bool]:
    """按 手动 > 权威库 > 正常本地图 > 高置信度Bing 优先级补齐或升级封面；返回 (updated, transient_err)。"""

    if not raw_title and not rj:
        return False, False
    need_auth, is_local_cover, _ = _cover_upgrade_flags(proj, ignore_cooldown=ignore_cooldown)
    if not need_auth:
        return False, False
    try:
        agg = search_metadata(
            query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=proj.meta, tiered=True
        )
        errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
        ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
        best_cand = ev.get("best")
        if ev["status"] == "needs_confirm":
            return False, transient(errs)
        if best_cand:
            patch, _ = apply_safe_meta_patch(proj, best_cand, apply_cover=True, allow_upgrade_local=True)
            downloaded = patch["cover_url"] and _download_best_cover(proj, patch["cover_url"], ev, timeout=8.0)
            if downloaded or patch["meta_updates"]:
                catalog.record_from_project(proj)
            if downloaded:
                return True, False
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        if is_local_cover and not errs:
            proj.save_meta(auth_cover_checked_at=time.time())
        return False, transient(errs)
    except Exception:
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        return False, True


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    force: bool = False,
    use_online_db: bool = True,
    allow_machine_translate: bool = False,
    bing_cover_fallback: bool = False,
    fill_search_title_zh: bool = False,
    timeout: float = 8.0,
) -> dict:
    """为一组项目并发补全权威中文显示标题与封面（优先级：权威库 > 权威CDN型Bing > 正常本地图 > 高置信度Bing）。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from core.library.extra_scrapers import decircle_censored_jp

    catalog = get_default_catalog()
    updated_items: list[dict] = []
    needs_confirm_items: list[dict] = []
    skipped = 0
    covers_updated = 0
    outcomes = dict(matched=0, cover_only=0, needs_confirm=0, empty=0, network=0, invalid_image=0, error=0)
    retryable_ids: list[str] = []
    l2_queue: list[tuple[object, str, str]] = []
    l1_cover_queue: list[tuple[object, str, str]] = []
    pending_ai: list[tuple[object, dict]] = []

    # 1. 本地文件中的中文标题
    for proj in projects:
        m = proj.meta
        from .id_evidence import conflicts
        if conflicts(m):
            skipped += 1
            outcomes['needs_confirm'] += 1
            needs_confirm_items.append(dict(project_id=proj.id, name=m.get("name"), reason=conflicts(m),
                                           status="needs_confirm", candidates=[], conflicts=[], proposed={}, cover_url=""))
            continue
        gdir = str(m.get("game_dir") or "").strip()
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        need_cover, _, _ = _cover_upgrade_flags(proj, ignore_cooldown=force)

        if has_display_title(m):
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            skipped += 1
            continue

        if not m.get("internal_title") and is_confirmed_local_chinese_title(raw_title) and save_missing_display_title(
            proj, raw_title, source="local_name", kind="local"
        ):
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        local_zh = extract_local_chinese_title(gdir, m.get("engine", ""))
        if save_missing_display_title(proj, local_zh, source="game_files", kind="local"):
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": local_zh, "source": "game_files"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        if use_online_db and (raw_title or rj):
            l2_queue.append((proj, raw_title, rj))
        else:
            pending_ai.append(
                (
                    proj,
                    {
                        "id": proj.id,
                        "raw_title": raw_title,
                        "developer": str(m.get("developer") or "").strip(),
                        "rj_code": rj,
                    },
                )
            )

    # 2. 并发 L2 多源公开数据库检索（限制并发避免 TLS 握手风暴，并透传可重试项目 ID）
    def _run_l2(item: tuple[object, str, str]):
        proj, raw_title, rj = item
        try:
            agg = search_metadata(
                query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=proj.meta, tiered=True
            )
            errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
            ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
            best = ev.get("best")
            if best:
                patch, _ = apply_safe_meta_patch(proj, best, apply_cover=True, allow_upgrade_local=True)
                cov_from_auth = bool(patch["cover_url"]) and _download_best_cover(proj, patch["cover_url"], ev)
                if ev.get('invalid_images'):
                    outcomes['invalid_image'] += len(ev['invalid_images'])
                if ev.get('network_errors'):
                    errs['cover'] = str(ev['network_errors'])
                cov_ok = cov_from_auth
                if not cov_ok and bing_cover_fallback:
                    cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout)
                cand_zh = patch["meta_updates"].get("title_zh")
                if patch["meta_updates"] or cov_from_auth:
                    catalog.record_from_project(proj)
                if cand_zh:
                    return ("matched", proj, raw_title, rj, cand_zh, best["title_zh_source"], cov_ok, False, None)
                if not cov_from_auth and not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                    proj.save_meta(auth_cover_checked_at=time.time())
                return ("cover_only", proj, raw_title, rj, "", "", cov_ok, transient(errs), None)
            if ev.get("status") == "needs_confirm" and ev.get("candidates"):
                top_reasons = (ev["candidates"][0].get("reasons") or []) if ev["candidates"] else []
                nc_entry = {
                    "project_id": proj.id,
                    "name": (proj.meta.get("name") or raw_title or proj.id).strip(),
                    "status": "needs_confirm",
                    "reason": "；".join(top_reasons[:2]) if top_reasons else "低置信度或疑似冲突，请人工确认",
                    "proposed": {},
                    "cover_url": "",
                    "candidates": ev["candidates"],
                    "conflicts": ev.get("conflicts") or [],
                }
                return ("needs_confirm", proj, raw_title, rj, "", "", False, transient(errs), nc_entry)
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            if not cov_ok and not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                proj.save_meta(auth_cover_checked_at=time.time())
            return ("miss", proj, raw_title, rj, "", "", cov_ok, transient(errs), None)
        except Exception as exc:
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            return ("error", proj, raw_title, rj, "", "", cov_ok, transient({"source": exc}), None)

    if l2_queue or l1_cover_queue:
        workers = min(3, max(1, len(l2_queue) + len(l1_cover_queue)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            l2_futs = [pool.submit(_run_l2, it) for it in l2_queue]
            cov_futs = {
                pool.submit(
                    _upgrade_cover_from_online,
                    p,
                    rt,
                    rj,
                    catalog,
                    timeout,
                    bing_cover_fallback=bing_cover_fallback,
                    ignore_cooldown=force,
                ): p.id
                for p, rt, rj in l1_cover_queue
            }
            for fut in as_completed(l2_futs):
                kind, proj, raw_title, rj, cand_zh, src, cov_ok, has_err, nc_entry = fut.result()
                outcomes['network' if has_err else ('empty' if kind == 'miss' else kind)] += 1
                if cov_ok:
                    covers_updated += 1
                if kind == "matched":
                    updated_items.append({"project_id": proj.id, "title_zh": cand_zh, "source": src})
                else:
                    if kind == "needs_confirm" and nc_entry:
                        needs_confirm_items.append(nc_entry)
                    if has_err and proj.id not in retryable_ids:
                        retryable_ids.append(proj.id)
                    if kind == "needs_confirm" and allow_machine_translate:
                        continue
                    pending_ai.append(
                        (
                            proj,
                            {
                                "id": proj.id,
                                "raw_title": raw_title,
                                "developer": str(proj.meta.get("developer") or "").strip(),
                                "rj_code": rj,
                            },
                        )
                    )
            for fut in as_completed(cov_futs):
                pid = cov_futs[fut]
                cov_updated, cov_err = fut.result()
                if cov_updated:
                    covers_updated += 1
                elif cov_err and pid not in retryable_ids:
                    retryable_ids.append(pid)

    # 3. L3/L4 机翻回退默认关闭；关闭时按需生成隐藏式 search_title_zh 专供中文检索（绝不展示）
    failed = 0
    search_titles_updated = 0
    if allow_machine_translate and pending_ai:
        ai_map: dict[str, str] = {}
        if _has_usable_llm(settings_cfg):
            try:
                ai_map = _llm_translate_titles_batch([info for _, info in pending_ai], settings_cfg or {})
            except Exception:
                ai_map = {}

        gt_queue: list[tuple[object, dict]] = []
        for proj, info in pending_ai:
            zh = ai_map.get(proj.id, "")
            if save_missing_display_title(proj, zh, source="llm", kind="machine"):
                updated_items.append({"project_id": proj.id, "title_zh": zh, "source": "llm"})
            else:
                gt_queue.append((proj, info))

        def _run_gt(item: tuple[object, dict]):
            proj, info = item
            try:
                gt_input = decircle_censored_jp(info["raw_title"])
                gt = _clean_translated_title(google_translate(gt_input, target="zh-CN", timeout=8))
                if is_real_chinese_title(gt):
                    return proj, gt
            except Exception:
                pass
            return proj, ""

        if gt_queue:
            with ThreadPoolExecutor(max_workers=min(6, len(gt_queue))) as pool:
                for fut in as_completed([pool.submit(_run_gt, it) for it in gt_queue]):
                    proj, gt = fut.result()
                    if save_missing_display_title(proj, gt, source="google_fallback", kind="machine"):
                        updated_items.append({"project_id": proj.id, "title_zh": gt, "source": "google_fallback"})
                    else:
                        failed += 1
    elif fill_search_title_zh and pending_ai:
        search_titles_updated = _fill_hidden_search_titles_batch(
            pending_ai,
            settings_cfg,
            timeout=min(timeout, 4.0),
            call_llm_fn=call_llm,
            google_translate_fn=google_translate,
        )

    return {
        "total": len(projects),
        "updated": len(updated_items),
        "covers_updated": covers_updated,
        "search_titles_updated": search_titles_updated,
        "needs_confirm": len(needs_confirm_items),
        "needs_confirm_items": needs_confirm_items,
        "skipped": skipped,
        "failed": failed,
        "items": updated_items,
        "retryable_ids": retryable_ids, "outcomes": outcomes,
    }

