"""隐藏式中文检索名（search_title_zh）生成器：有可用 LLM 优先润色并补充俗称，否则走免 Key 多通道批量翻译。

免费翻译通道顺序（合并批量请求降低限流，逐级熔断自动回退）：
  Google Translate (批量) -> 有道移动免 Key (m.youdao.com 批量) -> MyMemory 免 Key (批量)

仅写入 meta.json 的 search_title_zh，供中文检索及详情页核对候选。
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from core.library.cover_storage import identity_snapshot
from core.library.game_inspector import (
    is_likely_japanese_title,
    is_polluted_dir_title,
    is_real_chinese_title,
)
from core.library.http_client import source_circuit, urlopen_read_with_retry
from core.library.project_cache import get_cache_lock
from core.library.title_candidates import title_is_protected, title_revision

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_YOUDAO_UL_RE = re.compile(r'<ul[^>]+id=["\']translateResult["\'][^>]*>(.*?)</ul>', re.S | re.I)
_YOUDAO_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.S | re.I)
_FREE_BATCH_CHUNK = 8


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


def _https_url(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def _split_translated_lines(raw_text: str, expected: int) -> list[str]:
    if not raw_text:
        return []
    lines = [clean_search_title(ln) for ln in str(raw_text).replace("\r\n", "\n").split("\n")]
    if len(lines) == expected:
        return lines
    non_empty = [ln for ln in lines if ln]
    return non_empty if len(non_empty) == expected else []


def _batch_google_translate(texts: list[str], *, google_translate_fn, timeout: float = 5.0) -> list[str]:
    if not texts or source_circuit.is_open("google_translate"):
        return []
    joined = "\n".join(texts)
    try:
        translated = google_translate_fn(joined, target="zh-CN", timeout=timeout)
        source_circuit.record_success("google_translate")
        return _split_translated_lines(str(translated or ""), len(texts))
    except urllib.error.HTTPError as e:
        if getattr(e, "code", 0) == 429:
            source_circuit.trip("google_translate", 180.0)
        else:
            source_circuit.record_failure("google_translate")
    except Exception:
        source_circuit.record_failure("google_translate")
    return []


def _batch_youdao_translate(texts: list[str], *, lang: str = "en", timeout: float = 5.0) -> list[str]:
    """有道免 Key 批量翻译（国内直连，单次批量 ~0.2s）。"""
    if not texts or source_circuit.is_open("youdao_translate"):
        return []
    yd_type = "JA2ZH_CN" if lang == "ja" else "EN2ZH_CN"
    body = urllib.parse.urlencode({"inputtext": "\n".join(texts), "type": yd_type}).encode("utf-8")
    req = urllib.request.Request(
        _https_url("m.youdao.com", "/translate"),
        data=body,
        headers={"User-Agent": _BROWSER_UA, "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        raw, _, _ = urlopen_read_with_retry(req, timeout=timeout, retries=1, max_bytes=256 * 1024)
        page = raw.decode("utf-8", errors="replace")
        m = _YOUDAO_UL_RE.search(page)
        if not m:
            source_circuit.record_failure("youdao_translate")
            return []
        li_items = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in _YOUDAO_LI_RE.findall(m.group(1))]
        merged = "\n".join(x for x in li_items if x)
        out = _split_translated_lines(merged, len(texts))
        if out:
            source_circuit.record_success("youdao_translate")
        else:
            source_circuit.record_failure("youdao_translate")
        return out
    except Exception:
        source_circuit.record_failure("youdao_translate")
        return []


def _batch_mymemory_translate(texts: list[str], *, lang: str = "en", timeout: float = 6.0) -> list[str]:
    """MyMemory 免 Key 公共翻译兜底（支持 en|zh-CN 与 ja|zh-CN 换行批量）。"""
    if not texts or source_circuit.is_open("mymemory_translate"):
        return []
    lp = "ja|zh-CN" if lang == "ja" else "en|zh-CN"
    # MyMemory 单次查询有 ~500 字符上限，超限时自动拆小批
    out: list[str] = [""] * len(texts)
    cur_idx: list[int] = []
    cur_len = 0

    def _flush(indices: list[int]) -> None:
        if not indices or source_circuit.is_open("mymemory_translate"):
            return
        chunk_txt = "\n".join(texts[i] for i in indices)
        qs = urllib.parse.urlencode({"q": chunk_txt, "langpair": lp})
        req = urllib.request.Request(
            _https_url("api.mymemory.translated.net", "/get", qs),
            headers={"User-Agent": _BROWSER_UA, "Accept": "application/json"},
            method="GET",
        )
        try:
            raw, _, _ = urlopen_read_with_retry(req, timeout=timeout, retries=1, max_bytes=128 * 1024)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            if int(data.get("responseStatus") or 0) == 429:
                source_circuit.trip("mymemory_translate", 180.0)
                return
            tr_txt = str(((data.get("responseData") or {}) if isinstance(data, dict) else {}).get("translatedText") or "")
            if "MYMEMORY WARNING" in tr_txt.upper():
                source_circuit.trip("mymemory_translate", 300.0)
                return
            lines = _split_translated_lines(tr_txt, len(indices))
            if lines:
                for pos, idx in enumerate(indices):
                    out[idx] = lines[pos]
                source_circuit.record_success("mymemory_translate")
            else:
                source_circuit.record_failure("mymemory_translate")
        except Exception:
            source_circuit.record_failure("mymemory_translate")

    for i, t in enumerate(texts):
        if cur_idx and cur_len + len(t) + 1 > 400:
            _flush(cur_idx)
            cur_idx = []
            cur_len = 0
        cur_idx.append(i)
        cur_len += len(t) + 1
    _flush(cur_idx)
    return out if any(out) else []


def _free_translate_group(
    texts: list[str],
    *,
    lang: str,
    timeout: float,
    google_translate_fn,
) -> list[tuple[str, str]]:
    """对同语种的一组标题依次尝试 Google -> 有道 -> MyMemory 免 Key 批量翻译。"""
    results = [("", "")] * len(texts)
    providers = (
        ("google", lambda batch: _batch_google_translate(batch, google_translate_fn=google_translate_fn, timeout=timeout)),
        ("youdao", lambda batch: _batch_youdao_translate(batch, lang=lang, timeout=timeout)),
        ("mymemory", lambda batch: _batch_mymemory_translate(batch, lang=lang, timeout=max(timeout, 6.0))),
    )
    for source, fn in providers:
        pending_idx = [i for i, (text, _) in enumerate(results) if not text]
        if not pending_idx:
            break
        for off in range(0, len(pending_idx), _FREE_BATCH_CHUNK):
            sub_idx = pending_idx[off : off + _FREE_BATCH_CHUNK]
            sub_texts = [texts[i] for i in sub_idx]
            translated = fn(sub_texts)
            if len(translated) == len(sub_idx):
                for pos, idx in enumerate(sub_idx):
                    cand = clean_search_title(translated[pos])
                    if is_real_chinese_title(cand):
                        results[idx] = (cand, source)
    return results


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


def _needs_search_title(meta: dict) -> bool:
    return (
        not title_is_protected(meta)
        and meta.get("search_title_zh_kind") != "manual"
        and not str(meta.get("search_title_zh") or "").strip()
        and not is_real_chinese_title(meta.get("title_zh") or "")
    )


def _save_search_title(proj, candidate: str, source: str, searched_meta: dict) -> bool:
    # 翻译期间不占锁。与 update-meta 共用项目锁，在落盘时重读手工值和清空标记。
    with get_cache_lock(proj.id):
        meta = proj.meta
        if (identity_snapshot(meta) != identity_snapshot(searched_meta)
                or title_revision(meta) != title_revision(searched_meta)
                or not _needs_search_title(meta) or not is_real_chinese_title(candidate)):
            return False
        if is_polluted_dir_title(candidate, str(meta.get("game_dir") or "")):
            return False
        proj.save_meta(search_title_zh=candidate, search_title_zh_kind="auto", search_title_zh_source=source)
        return True


def fill_hidden_search_title_zh(
    proj,
    raw_title: str,
    *,
    timeout: float = 4.0,
    google_translate_fn=None,
) -> str:
    """为单个无权威中文译名的作品生成隐藏式检索名（Google -> 有道 -> MyMemory，绝不展示、不入词库）。"""
    from core.library.extra_scrapers import decircle_censored_jp

    if google_translate_fn is None:
        from core.library import title_translator as _tt
        google_translate_fn = _tt.google_translate

    m = proj.meta
    if not _needs_search_title(m):
        return ""
    q = str(raw_title or m.get("original_title") or m.get("name") or "").strip()
    if not q:
        return ""
    clean_q = decircle_censored_jp(q)
    lang = "ja" if is_likely_japanese_title(clean_q, rj_code=str(m.get("rj_code") or "")) else "en"
    res = _free_translate_group([clean_q], lang=lang, timeout=timeout, google_translate_fn=google_translate_fn)
    cand, source = res[0] if res else ("", "")
    return cand if _save_search_title(proj, cand, source, m) else ""


def fill_hidden_search_titles_batch(
    pending_items: list[tuple[object, dict]],
    settings_cfg: dict | None = None,
    *,
    timeout: float = 4.0,
    call_llm_fn=None,
    google_translate_fn=None,
) -> int:
    """批量补全隐藏式 search_title_zh：有可用 LLM 优先批量 LLM，未命中或无 Key 时走多通道免 Key 批量翻译。"""
    from core.library.extra_scrapers import decircle_censored_jp

    targets = [(proj, info, meta) for proj, info in pending_items or []
               if _needs_search_title(meta := info.get("searched_meta") or proj.meta)]
    if not targets:
        return 0

    updated = 0
    remaining: list[tuple[object, str, str, dict]] = []
    llm_map: dict[str, str] = {}
    if has_usable_llm(settings_cfg):
        if call_llm_fn is None:
            from core.library import title_translator as _tt
            call_llm_fn = _tt.call_llm
        try:
            llm_map = _llm_generate_search_titles_batch(
                [info for _, info, _ in targets],
                settings_cfg or {},
                call_llm_fn=call_llm_fn,
            )
        except Exception:
            llm_map = {}

    for proj, info, m in targets:
        cand = llm_map.get(proj.id, "")
        if cand and not is_polluted_dir_title(cand, str(m.get("game_dir") or "")):
            updated += int(_save_search_title(proj, cand, "llm", m))
        else:
            raw_t = str(info.get("raw_title") or m.get("original_title") or m.get("name") or "").strip()
            if raw_t:
                clean_q = decircle_censored_jp(raw_t)
                lang = "ja" if is_likely_japanese_title(clean_q, rj_code=str(info.get("rj_code") or m.get("rj_code") or "")) else "en"
                remaining.append((proj, clean_q, lang, m))

    if remaining:
        if google_translate_fn is None:
            from core.library import title_translator as _tt
            google_translate_fn = _tt.google_translate
        for lang in ("ja", "en"):
            grp = [(p, q, m) for p, q, l, m in remaining if l == lang]
            if not grp:
                continue
            translated = _free_translate_group(
                [q for _, q, _ in grp],
                lang=lang,
                timeout=timeout,
                google_translate_fn=google_translate_fn,
            )
            for (proj, _, meta), (cand, source) in zip(grp, translated):
                updated += int(_save_search_title(proj, cand, source, meta))
    return updated
