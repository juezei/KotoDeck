"""隐藏式中文检索名（search_title_zh）生成器：有可用 LLM 优先润色并补充俗称，否则回退 Google 翻译。

仅写入 meta.json 的 search_title_zh 字段供中文检索使用，绝不展示在界面、绝不写入 title_zh / aliases / game_catalog.db。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re

from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.http_client import source_circuit


def clean_search_title(raw: str) -> str:
    s = str(raw or "").strip().strip("《》「」『』\"' \t\r\n")
    s = re.sub(r"\s+", " ", s)
    return s[:120]


def has_usable_llm(cfg: dict | None) -> bool:
    if not isinstance(cfg, dict):
        return False
    key = str(cfg.get("api_key") or "").strip()
    base = str(cfg.get("api_base") or "").strip()
    protocol = str(cfg.get("protocol") or "openai").strip().lower()
    if protocol == "ollama":
        return bool(base or cfg.get("model"))
    return bool(key and "*" not in key)


def _llm_generate_search_titles_batch(items: list[dict], cfg: dict, *, call_llm_fn) -> dict[str, str]:
    """批量请大模型生成用于中文搜索的隐式译名/俗称关键词（如「标题译名 常用简称」）。"""
    if not items:
        return {}
    payload = [
        {
            "id": it["id"],
            "title": (
                f"{it['raw_title']}"
                + (f"（社团：{it['developer']}）" if it.get("developer") else "")
                + (f" [{it['rj_code']}]" if it.get("rj_code") else "")
            ),
        }
        for it in items
    ]
    sys_prompt = (
        "你是 Galgame 与独立游戏本地化检索索引助手。\n"
        "请为输入的每款游戏输出一条简洁的简体中文检索词（供本地搜索框查找，不用于封面标题展示）：\n"
        "1. 若该作品有中文玩家圈常见译名或简称，请优先给出（可附带 1 个常用俗称，用空格分隔）。\n"
        "2. 若是粘连罗马音或生僻外文名，请准确还原语义后再译成自然好搜的简体中文短标题。\n"
        "3. 必须包含简体中文汉字，不要书名号《》，不要解释。\n"
        "4. 仅输出严格 JSON：{\"<id>\": \"<简体中文检索词>\"}。"
    )
    text = call_llm_fn(
        cfg,
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    )
    m = re.search(r"\{[\s\S]*\}", str(text or "").strip())
    if not m:
        return {}
    parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in parsed.items():
        cleaned = clean_search_title(str(v or ""))
        if is_real_chinese_title(cleaned):
            out[str(k)] = cleaned
    return out


def fill_hidden_search_title_zh(
    proj,
    raw_title: str,
    *,
    timeout: float = 4.0,
    google_translate_fn=None,
) -> str:
    """为单个无权威中文译名的作品生成隐藏式 Google 翻译检索名（写入 search_title_zh，绝不展示、不入词库）。"""
    from core.library.extra_scrapers import decircle_censored_jp

    if google_translate_fn is None:
        from core.library import title_translator as _tt
        google_translate_fn = _tt.google_translate

    m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
    gdir = str(m.get("game_dir") or "").strip()
    if is_real_chinese_title(m.get("title_zh") or ""):
        return ""
    cur_hidden = str(m.get("search_title_zh") or "").strip()
    if is_real_chinese_title(cur_hidden) and not is_polluted_dir_title(cur_hidden, gdir):
        return ""
    q = str(raw_title or m.get("original_title") or m.get("name") or "").strip()
    if not q or source_circuit.is_open("google_translate"):
        return ""
    try:
        gt = clean_search_title(google_translate_fn(decircle_censored_jp(q), target="zh-CN", timeout=timeout))
        source_circuit.record_success("google_translate")
        if is_real_chinese_title(gt) and not is_polluted_dir_title(gt, gdir):
            proj.save_meta(search_title_zh=gt)
            return gt
    except Exception:
        source_circuit.record_failure("google_translate")
    return ""


def fill_hidden_search_titles_batch(
    pending_items: list[tuple[object, dict]],
    settings_cfg: dict | None = None,
    *,
    timeout: float = 4.0,
    call_llm_fn=None,
    google_translate_fn=None,
) -> int:
    """批量补全隐藏式 search_title_zh：有可用 LLM 时优先走一次批量 LLM，未命中或无 Key 时无缝回退 Google 翻译。"""
    targets: list[tuple[object, dict]] = []
    for proj, info in pending_items or []:
        m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
        gdir = str(m.get("game_dir") or "").strip()
        if is_real_chinese_title(m.get("title_zh") or ""):
            continue
        cur_hidden = str(m.get("search_title_zh") or "").strip()
        if is_real_chinese_title(cur_hidden) and not is_polluted_dir_title(cur_hidden, gdir):
            continue
        targets.append((proj, info))
    if not targets:
        return 0

    updated = 0
    remaining: list[tuple[object, str]] = []
    llm_map: dict[str, str] = {}
    if has_usable_llm(settings_cfg):
        if call_llm_fn is None:
            from core.library import title_translator as _tt
            call_llm_fn = _tt.call_llm
        try:
            llm_map = _llm_generate_search_titles_batch(
                [info for _, info in targets],
                settings_cfg or {},
                call_llm_fn=call_llm_fn,
            )
        except Exception:
            llm_map = {}

    for proj, info in targets:
        gdir = str(proj.meta.get("game_dir") or "").strip()
        cand = llm_map.get(proj.id, "")
        if is_real_chinese_title(cand) and not is_polluted_dir_title(cand, gdir):
            proj.save_meta(search_title_zh=cand)
            updated += 1
        else:
            remaining.append((proj, str(info.get("raw_title") or "")))

    if remaining:
        with ThreadPoolExecutor(max_workers=min(4, len(remaining))) as pool:
            futs = [
                pool.submit(
                    fill_hidden_search_title_zh,
                    p,
                    rt,
                    timeout=timeout,
                    google_translate_fn=google_translate_fn,
                )
                for p, rt in remaining
            ]
            for fut in as_completed(futs):
                if fut.result():
                    updated += 1
    return updated
