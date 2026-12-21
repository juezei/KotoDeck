"""游戏中文显示名智能补全器：
按 本地代码提取 -> 多源权威库（Steam/DLsite/Bangumi/VNDB） -> 大模型玩家圈公认译名 -> 免 Key 在线直译 四层梯队，
将生肉日文/英文游戏标题补全为大家熟知或自然好读的中文译名（原名完整保留在副标题）。
"""
import json
import re

from core.common import google_translate
from core.library.batch_scrape import _clean_scrape_query
from core.library.catalog import get_default_catalog
from core.library.game_inspector import extract_local_chinese_title, is_real_chinese_title
from core.library.metadata_scraper import search_metadata
from core.library.scrape_matcher import evaluate_scrape_candidates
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


def _upgrade_cover_from_online(proj, raw_title: str, rj: str, catalog, timeout: float) -> bool:
    """当项目无封面或仅有 EXE 图标时，尝试从多源数据库精确匹配并补齐高清封面与元数据。"""
    from core.library.batch_scrape import compute_safe_meta_patch
    from core.library.metadata_scraper import download_cover_to_project

    if not raw_title and not rj:
        return False
    need_cover = not proj.cover_path() or bool(proj.meta.get("cover_is_icon", False))
    if not need_cover:
        return False
    try:
        agg = search_metadata(query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout)
        ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
        if ev.get("status") != "matched" or not ev.get("best"):
            return False
        patch = compute_safe_meta_patch(proj, ev["best"], apply_cover=True)
        if patch["meta_updates"]:
            proj.save_meta(**patch["meta_updates"])
        if patch["cover_url"]:
            download_cover_to_project(proj, patch["cover_url"], timeout=8.0)
            catalog.record_from_project(proj)
            return True
    except Exception:
        pass
    return False


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    force: bool = False,
    use_online_db: bool = True,
    allow_machine_translate: bool = False,
    timeout: float = 5.0,
) -> dict:
    """为一组项目并发补全权威中文显示标题与缺失/图标封面（默认不做机翻，未命中权威库则保留原名）。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from core.library.batch_scrape import compute_safe_meta_patch
    from core.library.extra_scrapers import decircle_censored_jp, lookup_known_chinese_title
    from core.library.metadata_scraper import download_cover_to_project

    catalog = get_default_catalog()
    updated_items: list[dict] = []
    skipped = 0
    covers_updated = 0
    l2_queue: list[tuple[object, str, str]] = []
    l1_cover_queue: list[tuple[object, str, str]] = []
    pending_ai: list[tuple[object, dict]] = []

    # 1. 本地零耗时层（L1：本地文件提取 / 社区公认译名词典）
    for proj in projects:
        m = proj.meta
        cur_zh = str(m.get("title_zh") or "").strip()
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        need_cover = not proj.cover_path() or bool(m.get("cover_is_icon", False))

        if not force and is_real_chinese_title(cur_zh):
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            skipped += 1
            continue

        known_zh = lookup_known_chinese_title(raw_title, m.get("original_title", ""), m.get("name", ""))
        if known_zh:
            proj.save_meta(title_zh=known_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": known_zh, "source": "community_dict"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        if is_real_chinese_title(raw_title) and not force:
            proj.save_meta(title_zh=raw_title)
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        local_zh = extract_local_chinese_title(m.get("game_dir", ""), m.get("engine", ""))
        if is_real_chinese_title(local_zh):
            proj.save_meta(title_zh=local_zh)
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

    # 2. 并发 L2 多源公开数据库检索（同时保留高清封面、开发商与 RJ 号，不再丢弃封面）
    def _run_l2(item: tuple[object, str, str]):
        proj, raw_title, rj = item
        try:
            agg = search_metadata(query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout)
            ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
            if ev.get("status") == "matched" and ev.get("best"):
                best = ev["best"]
                patch = compute_safe_meta_patch(proj, best, apply_cover=True)
                cov_ok = False
                if patch["meta_updates"]:
                    proj.save_meta(**patch["meta_updates"])
                if patch["cover_url"]:
                    try:
                        download_cover_to_project(proj, patch["cover_url"], timeout=8.0)
                        cov_ok = True
                    except Exception:
                        pass
                cand_zh = str(best.get("title_zh") or "").strip()
                if is_real_chinese_title(cand_zh):
                    if proj.meta.get("title_zh") != cand_zh:
                        proj.save_meta(title_zh=cand_zh)
                    catalog.record_from_project(proj)
                    return ("matched", proj, raw_title, rj, cand_zh, str(best.get("source") or "online_db"), cov_ok)
                if cov_ok:
                    catalog.record_from_project(proj)
                return ("cover_only", proj, raw_title, rj, "", "", cov_ok)
        except Exception:
            pass
        return ("miss", proj, raw_title, rj, "", "", False)

    if l2_queue or l1_cover_queue:
        workers = min(6, max(1, len(l2_queue) + len(l1_cover_queue)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            l2_futs = [pool.submit(_run_l2, it) for it in l2_queue]
            cov_futs = [pool.submit(_upgrade_cover_from_online, p, rt, rj, catalog, timeout) for p, rt, rj in l1_cover_queue]
            for fut in as_completed(l2_futs):
                kind, proj, raw_title, rj, cand_zh, src, cov_ok = fut.result()
                if cov_ok:
                    covers_updated += 1
                if kind == "matched":
                    updated_items.append({"project_id": proj.id, "title_zh": cand_zh, "source": src})
                else:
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
                if fut.result():
                    covers_updated += 1

    # 3. L3/L4 机翻回退默认关闭：仅当调用方显式传 allow_machine_translate=True 时才启用
    failed = 0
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
            if is_real_chinese_title(zh):
                proj.save_meta(title_zh=zh)
                catalog.record_from_project(proj)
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
                    if is_real_chinese_title(gt):
                        proj.save_meta(title_zh=gt)
                        updated_items.append({"project_id": proj.id, "title_zh": gt, "source": "google_fallback"})
                    else:
                        failed += 1

    return {
        "total": len(projects),
        "updated": len(updated_items),
        "covers_updated": covers_updated,
        "skipped": skipped,
        "failed": failed,
        "items": updated_items,
    }
