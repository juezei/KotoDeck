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


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    force: bool = False,
    use_online_db: bool = True,
    timeout: float = 5.0,
) -> dict:
    """为一组项目补全真实中文显示标题（保留 original_title 不变）。"""
    catalog = get_default_catalog()
    updated_items: list[dict] = []
    skipped = 0
    pending_ai: list[tuple[object, dict]] = []

    for proj in projects:
        m = proj.meta
        cur_zh = str(m.get("title_zh") or "").strip()
        if not force and is_real_chinese_title(cur_zh):
            skipped += 1
            continue

        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        if is_real_chinese_title(raw_title) and not force:
            proj.save_meta(title_zh=raw_title)
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            continue

        # L1: 本地游戏内部配置提取 + 社区高频公认译名表（0ms 命中，避免机翻失真）
        local_zh = extract_local_chinese_title(m.get("game_dir", ""), m.get("engine", ""))
        if is_real_chinese_title(local_zh):
            proj.save_meta(title_zh=local_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": local_zh, "source": "game_files"})
            continue

        from core.library.extra_scrapers import lookup_known_chinese_title
        known_zh = lookup_known_chinese_title(raw_title, m.get("original_title", ""), m.get("name", ""))
        if known_zh:
            proj.save_meta(title_zh=known_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": known_zh, "source": "community_dict"})
            continue

        # L2: 多源公开数据库（Steam 简中 / 本地库 / DLsite zh_CN / Bangumi / VNDB）同作品精确匹配
        found_db_zh = ""
        found_src = ""
        if use_online_db and (raw_title or rj):
            try:
                agg = search_metadata(query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout)
                ev = evaluate_scrape_candidates(m, agg.get("results") or [], has_rj=bool(rj))
                if ev.get("status") == "matched" and ev.get("best"):
                    cand_zh = str(ev["best"].get("title_zh") or "").strip()
                    if is_real_chinese_title(cand_zh):
                        found_db_zh = cand_zh
                        found_src = str(ev["best"].get("source") or "online_db")
            except Exception:
                pass

        if found_db_zh:
            proj.save_meta(title_zh=found_db_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": found_db_zh, "source": found_src})
            continue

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

    # L3: 大模型（优先社区公认译名）
    ai_map: dict[str, str] = {}
    if pending_ai and _has_usable_llm(settings_cfg):
        try:
            ai_map = _llm_translate_titles_batch([info for _, info in pending_ai], settings_cfg or {})
        except Exception:
            ai_map = {}

    # L4: 写入 LLM 结果，未命中的降级使用免 Key 在线翻译兜底
    failed = 0
    for proj, info in pending_ai:
        pid = proj.id
        zh = ai_map.get(pid, "")
        src_used = "llm"
        if not is_real_chinese_title(zh):
            try:
                from core.library.extra_scrapers import decircle_censored_jp
                gt_input = decircle_censored_jp(info["raw_title"])
                gt = _clean_translated_title(google_translate(gt_input, target="zh-CN", timeout=6))
                if is_real_chinese_title(gt):
                    zh = gt
                    src_used = "google_fallback"
            except Exception:
                pass
        if is_real_chinese_title(zh):
            proj.save_meta(title_zh=zh)
            # 严禁将低质 Google 机翻兜底结果沉淀回本地 game_catalog.db，避免永久自污染
            if src_used != "google_fallback":
                catalog.record_from_project(proj)
            updated_items.append({"project_id": pid, "title_zh": zh, "source": src_used})
        else:
            failed += 1

    return {
        "total": len(projects),
        "updated": len(updated_items),
        "skipped": skipped,
        "failed": failed,
        "items": updated_items,
    }
