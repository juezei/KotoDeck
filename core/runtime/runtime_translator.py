"""运行时实时翻译管线：与离线批量翻译解耦，专责低延迟小批量、singleflight、熔断/并发保护与单句重翻。"""
import json
import logging
import sys
import threading
import time

from core.common import detect_source_lang, google_translate, load_json, validate
from core.library.project_lifecycle import ProjectConflict
from core.llm import call_llm
from core.rules import apply_post_rules, apply_pre_rules, load_rules
from core.runtime_guard import (
    RUNTIME_CIRCUIT,
    RUNTIME_CONCURRENCY,
    RUNTIME_METRICS,
    _split_outer_ws,
    build_numeric_template_pair,
    extract_numeric_template,
    lookup_numeric_template,
    lookup_with_ws_normalization,
    normalize_ws_key,
)
from core.translation_protocol import build_system_prompt, parse_json_array

_LOG = logging.getLogger("kotodeck.runtime.translator")
_RUNTIME_LOCK = threading.Lock()
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_EVENTS = {}  # (project_id, src) -> threading.Event


def _collect_candidate_keys(texts, use_num_tpl: bool = True) -> list[str]:
    """为运行期查询构造所有可能命中的精确/空白归一化/数字模板键，供 SQLite 索引批量查询。"""
    keys = []
    seen = set()

    def _add(k):
        if isinstance(k, str) and k and k not in seen:
            seen.add(k)
            keys.append(k)

    for src in texts:
        if not isinstance(src, str) or not src:
            continue
        _add(src)
        _, core, _ = _split_outer_ws(src)
        if core:
            _add(core)
        norm = normalize_ws_key(src)
        if norm:
            _add(norm)
        if use_num_tpl and core:
            ext = extract_numeric_template(core)
            if ext:
                tpl, nums = ext
                _add(tpl)
                if len(nums) == 1:
                    _add(tpl.replace("{{N}}", "{{N0}}"))
    return keys


def _load_runtime_subset(proj, texts, use_num_tpl: bool = True) -> dict:
    """优先走 SQLite 主键批量按需查询；兼容未实现 get_cached_many 的轻量 mock 对象。"""
    if hasattr(proj, "get_cached_many"):
        keys = _collect_candidate_keys(texts, use_num_tpl=use_num_tpl)
        return proj.get_cached_many(keys)
    return proj.load_cache()


def translate_runtime_texts(
    proj,
    texts,
    cfg,
    source="runtime",
    source_lang="auto",
    *,
    cache_only=False,
    _call_llm=None,
    _google_translate=None,
    _circuit=None,
    _concurrency=None,
    _metrics=None,
    _cache_write_guard=None,
):
    """运行期实时翻译（低延迟、小批量、singleflight 去重、熔断/并发保护、空白标准化与数字模板化）。"""
    llm_fn = _call_llm or call_llm
    google_fn = _google_translate or google_translate
    circuit = _circuit if _circuit is not None else RUNTIME_CIRCUIT
    concurrency = _concurrency if _concurrency is not None else RUNTIME_CONCURRENCY
    metrics = _metrics if _metrics is not None else RUNTIME_METRICS

    t0 = time.monotonic()
    metrics.inc("requests")
    clean = []
    seen = set()
    for t in (texts or []):
        if isinstance(t, str):
            s = t.strip()
            if s and len(s) <= 500 and s not in seen:
                seen.add(s)
                clean.append(t)
                if len(clean) >= 10:
                    break
    if not clean:
        return {"translations": {}, "newly_translated": 0}
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    src_lang = (source_lang or cfg.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        src_lang = detect_source_lang(clean)
    use_num_tpl = bool(cfg.get("numeric_template", True))
    rules = load_rules(proj)
    cache = _load_runtime_subset(proj, clean, use_num_tpl=use_num_tpl)
    result = {}
    missing = []
    for src in clean:
        hit, kind = lookup_with_ws_normalization(cache, src)
        if hit and not validate(src, hit, engine=engine, source_lang=src_lang):
            result[src] = hit
            metrics.inc("cache_hits" if kind == "exact" else "ws_hits")
            continue
        if use_num_tpl:
            tpl_hit = lookup_numeric_template(cache, src)
            if tpl_hit and not validate(src, tpl_hit, engine=engine, source_lang=src_lang):
                result[src] = tpl_hit
                metrics.inc("template_hits")
                continue
        metrics.inc("cache_misses")
        missing.append(src)
    if not missing or cache_only:
        metrics.observe_latency_ms((time.monotonic() - t0) * 1000.0)
        return {"translations": result, "newly_translated": 0}
    if proj.meta.get("translation_mode") == "pack_only":
        metrics.observe_latency_ms((time.monotonic() - t0) * 1000.0)
        return {"translations": result, "newly_translated": 0, "skipped_reason": "pack_only"}

    # singleflight：按 (project_id, src) 去重并发请求，同一文本只触发一次 LLM 调用
    own_missing, own_events, wait_events = [], {}, []
    with _INFLIGHT_LOCK:
        cache2 = _load_runtime_subset(proj, missing, use_num_tpl=use_num_tpl)
        for src in missing:
            hit2, _ = lookup_with_ws_normalization(cache2, src)
            if hit2 and not validate(src, hit2, engine=engine, source_lang=src_lang):
                result[src] = hit2
                continue
            key = (proj.id, src)
            ev = _INFLIGHT_EVENTS.get(key)
            if ev is not None:
                metrics.inc("deduped")
                wait_events.append((src, ev))
            else:
                new_ev = threading.Event()
                _INFLIGHT_EVENTS[key] = new_ev
                own_events[key] = new_ev
                own_missing.append(src)

    new_map = {}
    circuit_open = False
    dropped = 0
    last_error = ""
    no_api_key = False
    if own_missing:
        acquired = False
        try:
            if not circuit.allow(proj.id):
                circuit_open = True
                metrics.inc("circuit_open_blocked")
                _LOG.warning("runtime translate (%s) blocked by circuit breaker for project=%s", source, proj.id)
            elif not concurrency.try_acquire(proj.id):
                dropped = len(own_missing)
                metrics.inc("dropped", dropped)
                _LOG.warning("runtime translate (%s) dropped %d items due to concurrency limit", source, dropped)
            else:
                acquired = True
                pre_missing, dnt_by_idx = [], {}
                for i, src in enumerate(own_missing):
                    pre_s, saved_dnt = apply_pre_rules(src, rules)
                    pre_missing.append(pre_s)
                    if saved_dnt:
                        dnt_by_idx[i] = saved_dnt

                eng = (cfg.get("engine") or "llm").lower()
                proto = (cfg.get("protocol") or "openai").lower()
                has_llm = (eng != "google") and (proto == "ollama" or bool(str(cfg.get("api_key") or "").strip()))
                llm_failed = False
                no_api_key = not has_llm

                if has_llm:
                    metrics.inc("llm_calls")
                    try:
                        glossary = load_json(proj.glossary_path, [])
                        g_lines = [f"{g['name']}={g['zh']}" for g in glossary if isinstance(g, dict) and g.get("name") and g.get("zh")][:40]
                        terms = load_json(proj.terms_path, {})
                        t_lines = [f"{k}={v}" for k, v in list(terms.items())[:40] if k and v] if isinstance(terms, dict) else []
                        hint = ""
                        if g_lines:
                            hint += "角色译名：" + "，".join(g_lines) + "\n"
                        if t_lines:
                            hint += "固定术语：" + "，".join(t_lines) + "\n"
                        payload = [{"id": str(i), "text": s} for i, s in enumerate(pre_missing)]
                        msgs = [
                            {"role": "system", "content": build_system_prompt(cfg, src_lang)},
                            {"role": "user", "content": (
                                f"{hint}请将下面 JSON 数组中的 text 翻译为自然简体中文，保留所有占位符和格式标签。"
                                f"严格返回等长 JSON 数组 [{{\"id\":\"0\",\"dst\":\"译文\"}}]，不要输出任何多余解释：\n"
                                + json.dumps(payload, ensure_ascii=False)
                            )},
                        ]
                        rt_cfg = dict(cfg)
                        max_timeout = 60 if source == "ocr" else 25
                        rt_cfg["timeout"] = min(int(cfg.get("timeout") or (45 if source == "ocr" else 30)), max_timeout)
                        from core.translation.prompt_registry import tracked_call
                        raw = tracked_call(proj, rt_cfg, msgs, llm_fn, 'runtime', src_lang)
                        by_id = parse_json_array(raw)
                        for i, src in enumerate(own_missing):
                            dst = (by_id.get(str(i)) or "").strip()
                            dst = apply_post_rules(dst, rules, dnt_by_idx.get(i))
                            if dst and not validate(src, dst, engine=engine, source_lang=src_lang):
                                new_map[src] = dst
                    except Exception as e:
                        llm_failed = True
                        last_error = str(e)
                        _LOG.warning("runtime LLM (%s) fallback to google: %s", source, e)
                        sys.stderr.write(f"[NextTrans] runtime LLM fallback to google: {e}\n")

                if cfg.get("google_fallback", True):
                    for i, src in enumerate(own_missing):
                        if src in new_map:
                            continue
                        try:
                            raw_g = google_fn(pre_missing[i], engine=engine, source_lang=src_lang)
                            dst = apply_post_rules(raw_g, rules, dnt_by_idx.get(i))
                            if dst and not validate(src, dst, engine=engine, source_lang=src_lang):
                                new_map[src] = dst
                        except Exception as ge:
                            if not last_error:
                                last_error = str(ge)
                            _LOG.warning("runtime google fallback (%s) failed: %s", source, ge)

                if new_map:
                    circuit.record_success(proj.id)
                    if callable(_cache_write_guard):
                        with _cache_write_guard() as may_write:
                            if may_write:
                                proj.update_cache(new_map, source=source, status="auto", respect_locked=True, return_dict=False)
                    else:
                        proj.update_cache(new_map, source=source, status="auto", respect_locked=True, return_dict=False)
                    if use_num_tpl and (not callable(_cache_write_guard) or may_write):
                        tpl_map = {}
                        for s_k, d_v in new_map.items():
                            pair = build_numeric_template_pair(s_k, d_v)
                            if pair:
                                tpl_map[pair[0]] = pair[1]
                        if tpl_map:
                            proj.update_cache(tpl_map, source="template", status="auto", respect_locked=True, return_dict=False)
                    result.update(new_map)
                elif llm_failed or (has_llm and not new_map):
                    metrics.inc("failures")
                    circuit.record_failure(proj.id)
        finally:
            if acquired:
                concurrency.release(proj.id)
            with _INFLIGHT_LOCK:
                for key, ev in own_events.items():
                    if _INFLIGHT_EVENTS.get(key) is ev:
                        del _INFLIGHT_EVENTS[key]
                    ev.set()

    if wait_events:
        for _, ev in wait_events:
            ev.wait(timeout=30.0)
        latest = _load_runtime_subset(proj, [src for src, _ in wait_events], use_num_tpl=use_num_tpl)
        for src, _ in wait_events:
            hit, _ = lookup_with_ws_normalization(latest, src)
            if hit and not validate(src, hit, engine=engine, source_lang=src_lang):
                result[src] = hit

    metrics.observe_latency_ms((time.monotonic() - t0) * 1000.0)
    out = {"translations": result, "newly_translated": len(new_map)}
    if circuit_open:
        out["circuit_open"] = True
        out["error"] = "运行期翻译因连续失败触发临时熔断，请稍后再试或检查大模型配置"
    if dropped:
        out["dropped"] = dropped
        if "error" not in out:
            out["error"] = "运行期翻译并发繁忙，请稍后重试"
    if no_api_key and not new_map:
        out["no_api_key"] = True
    if last_error and not new_map and "error" not in out:
        out["error"] = last_error
    return out


def retranslate_single_line(proj, src, cfg, old_dst="", note="", *, _call_llm=None):
    """局内单句即时重翻：带人设卡、术语表、三层规则与用户修改意见，立等可取。"""
    llm_fn = _call_llm or call_llm
    if not isinstance(src, str) or not src.strip():
        raise ValueError("原文不能为空")
    # 只在读取和提交时持锁，模型等待期间允许切换安装和人工校对。
    with proj.write_scope():
        meta = proj.meta
        expected = cfg.get('installation_id')
        if expected and expected != proj.active_installation_id(meta):
            raise ProjectConflict('安装已切换，请刷新后重试', 'installation_changed', project_id=proj.id)
        original_entry = proj.get_live_ocr_cache_entry(src)
    engine = (meta.get("engine") or "").strip().lower() or None
    src_lang = (cfg.get("source_lang") or meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        src_lang = detect_source_lang([src])
    rules = load_rules(proj)
    pre_src, saved_dnt = apply_pre_rules(src, rules)

    glossary = load_json(proj.glossary_path, [])
    g_lines = [f"{g['name']}={g['zh']}" for g in glossary if isinstance(g, dict) and g.get("name") and g.get("zh")][:40]
    terms = load_json(proj.terms_path, {})
    t_lines = [f"{k}={v}" for k, v in list(terms.items())[:40] if k and v] if isinstance(terms, dict) else []
    hint = ""
    if g_lines:
        hint += "角色译名：" + "，".join(g_lines) + "\n"
    if t_lines:
        hint += "固定术语：" + "，".join(t_lines) + "\n"
    item = {"id": "0", "src": pre_src}
    if old_dst:
        item["old_dst"] = old_dst
    if note:
        item["last_error"] = f"用户修改要求：{note}"
    msgs = [
        {"role": "system", "content": build_system_prompt(cfg, src_lang)},
        {"role": "user", "content": (
            f"{hint}请重新精翻下面这一句，严格保留所有占位符和标签，只输出 JSON 数组 [{{\"id\":\"0\",\"dst\":\"译文\"}}]：\n"
            + json.dumps([item], ensure_ascii=False)
        )},
    ]
    rt_cfg = dict(cfg)
    rt_cfg["timeout"] = min(int(cfg.get("timeout") or 30), 25)
    from core.translation.prompt_registry import tracked_call
    kind = 'proofread' if cfg.get('prompt_kind') == 'proofread' else 'retranslate'
    raw = tracked_call(proj, rt_cfg, msgs, llm_fn, kind, src_lang)
    by_id = parse_json_array(raw)
    dst = (by_id.get("0") or "").strip()
    dst = apply_post_rules(dst, rules, saved_dnt)
    err = validate(src, dst, engine=engine, source_lang=src_lang)
    if err:
        raise ValueError(f"重翻结果未通过校验：{err}")
    with proj.write_scope():
        current = proj.meta
        identity_fields = ('active_installation_id', 'game_dir', 'engine', 'installation_revision')
        if any(current.get(key) != meta.get(key) for key in identity_fields):
            raise ProjectConflict("重翻期间安装已切换，请刷新后重试", "installation_changed", project_id=proj.id)
        if proj.get_live_ocr_cache_entry(src) != original_entry:
            raise ProjectConflict("重翻期间该词条已修改，请刷新后重试", "translation_changed", project_id=proj.id)
        # 主动重翻可替换发起时已锁定且此后未变的原记录。
        proj.update_cache({src: dst}, source="llm", status="reviewed", respect_locked=False, return_dict=False)
    return {"src": src, "dst": dst}
