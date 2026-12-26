"""按当前安装版本和去重原文汇总校对工作。处置标记不修改词库或 QA 产物。"""
import os
from collections import defaultdict

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.project_cache import get_cache_lock
from core.library.tm_preview import DEFAULT_SCOPES, StalePreview, digest, memory_hits
from core.library.translation_memory import infer_series_key
from core.translation.qa import qa_input_version

KINDS = ("failed", "qa", "memory", "untranslated", "locked", "google", "translated")
STATES = ("pending", "done", "ignored")


def _read_marks(proj):
    path = os.path.join(proj.dir, "quality_queue.json")
    data = load_json(path, {"version": 1, "marks": {}})
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("marks"), dict):
        raise ValueError("队列标记版本或格式异常，请检查项目数据")
    return path, data


def _summary(proj, meta, sources, covered, counts, report):
    engine = meta.get("engine") or "generic"
    runtime = get_adapter(engine).get_capabilities().get("runtime_translate", False)
    ready = bool(runtime and os.path.isdir(meta.get("game_dir") or "") and covered
                 and proj.cache_store.has_mount_translation(covered))
    checked_at = report.get("checked_at")
    if report and not checked_at:
        checked_at = int(os.path.getmtime(proj.qa_path))
    return {
        "total": len(sources), "translated": len(covered), "counts": counts,
        "coverage_pct": round(len(covered) * 100 / len(sources), 2) if sources else 0,
        "qa_checked_at": checked_at, "qa_stale": bool(report and report.get("input_version") != qa_input_version(proj)),
        "can_mount": runtime, "mount_ready": ready, "mounted": bool(runtime and meta.get("hook_installed")),
        "ocr_only": engine in ("kirikiri", "nscripter"), "ocr_fallback": not ready,
    }


def quality_queue(proj, *, kind="all", state="pending", query="", page=1, size=30, change=None):
    if kind not in (*KINDS, "all") or state not in (*STATES, "all"):
        raise ValueError("队列筛选条件无效")
    with get_cache_lock(proj.id):
        meta = proj.meta
        sources = proj.extracted_sources()
        covered = proj.get_nonempty_cached_keys(sources)
        locked = proj.get_locked_keys()
        report = load_json(proj.qa_path, {})
        failed = load_json(proj.failed_path, {})
        google = load_json(proj.google_path, {})
        issues = defaultdict(list)
        for issue in report.get("issues") or []:
            if isinstance(issue, dict) and issue.get("src"):
                issues[issue["src"]].append(issue)
        path, saved = _read_marks(proj)
        marks = saved["marks"]
        installation = meta.get("active_installation_id") or meta.get("game_dir")
        namespace = digest([proj.id, installation, meta.get("engine")])
        decisions = marks.get(namespace, {})
        missing = [s for s in sources if s not in covered and s not in locked]
        memory = {src: digest(rows) for src, rows in memory_hits(
            proj, missing, meta, DEFAULT_SCOPES, infer_series_key(proj)
        )}
        query = query.strip().lower()
        dst_hits = proj.find_cached_dst_matches(query) if query else set()
        counts = dict.fromkeys(KINDS, 0)
        states = dict.fromkeys(STATES, 0)
        candidates = []
        marked = proj.get_cached_entries_page(decisions) if decisions else {}

        def row_version(src, tags, dst):
            return digest([namespace, src, tags, dst, issues.get(src), failed.get(src), memory.get(src)])

        for src in sources:
            tags = []
            if src in failed and src not in covered:
                tags.append("failed")
            if src in issues:
                tags.append("qa")
            if src in memory:
                tags.append("memory")
            if src in locked:
                tags.append("locked")
            if src in google and src in covered and src not in locked:
                tags.append("google")
            tags.append("translated" if src in covered else "untranslated")
            for tag in tags:
                counts[tag] += 1
            if kind == "all" and tags == ["translated"]:
                continue
            if kind != "all" and kind not in tags:
                continue
            if query and query not in src.lower() and src not in dst_hits:
                continue
            current = "pending"
            if src in decisions:
                mark = decisions[src]
                if mark["version"] == row_version(src, tags, marked.get(src, ("", False))[0]):
                    current = mark["state"]
            states[current] += 1
            if state == "all" or current == state:
                candidates.append((src, tags, current))

        size = max(1, min(200, size))
        page = max(1, min(page, (len(candidates) + size - 1) // size))
        start = (page - 1) * size
        batch = candidates[start:start + size]
        entries = proj.get_cached_entries_page([s for s, _, _ in batch])
        items = []
        for src, tags, current in batch:
            dst, is_locked = entries.get(src, ("", False))
            version = row_version(src, tags, dst)
            notes = [str(i.get("detail") or i.get("category")) for i in issues.get(src, [])]
            if "failed" in tags:
                notes.insert(0, str(failed[src]))
            items.append({"src": src, "dst": dst, "locked": is_locked, "tags": tags,
                          "note": "；".join(notes), "state": current, "version": version})
            if change and change.get("src") == src:
                target = change.get("state")
                if target not in STATES:
                    raise ValueError("请选择完成、忽略或重新打开")
                if change.get("version") != version or change.get("previous") != current:
                    raise StalePreview("条目已变化，请刷新队列")
                if target == "pending":
                    decisions.pop(src, None)
                else:
                    decisions[src] = {"state": target, "version": version}
                marks[namespace] = decisions
                save_json(path, saved)
                return {"ok": True}
        if change is not None:
            raise StalePreview("条目已移出当前页，请刷新队列")
        return {"items": items, "page": page, "size": size, "total": len(candidates), "states": states,
                "summary": _summary(proj, meta, sources, covered, counts, report)}
