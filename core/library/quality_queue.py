"""按当前安装版本和去重原文汇总校对工作。处置标记不修改词库或 QA 产物。"""
import os
from collections import defaultdict

from adapters import BY_NAME
from core.common import load_json, save_json
from core.library.project_cache import get_cache_lock
from core.library.quality_files import read_qa_report, read_quality_map
from core.library.storage_migration import backup_file_consistent
from core.library.tm_preview import (
    DEFAULT_SCOPES,
    StalePreview,
    digest,
    first_contexts,
    memory_hits,
)
from core.library.translation_memory import infer_series_key, rank_memory
from core.translation.qa import qa_input_version

KINDS = ("failed", "qa", "memory", "untranslated", "locked", "google", "translated")
STATES = ("pending", "done", "ignored")


def _read_marks(proj, namespace, warnings):
    path = os.path.join(proj.dir, "quality_queue.json")
    try:
        data = load_json(path, {"version": 1, "marks": {}})
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        data = {}
    if "version" in data and data["version"] != 1:
        raise ValueError("quality_queue.json 标记版本不受支持，请升级 KotoDeck 后重试。")
    damaged = type(data.get("version")) is not int or not isinstance(data.get("marks"), dict)
    data["version"] = 1
    if not isinstance(data.get("marks"), dict):
        data["marks"] = {}
    raw = data["marks"].get(namespace, {})
    decisions = {}
    if isinstance(raw, dict):
        for src, mark in raw.items():
            if (isinstance(mark, dict) and mark.get("state") in STATES
                    and isinstance(mark.get("version"), str) and mark["version"]):
                decisions[src] = mark
            else:
                damaged = True
    else:
        damaged = True
    if damaged:
        warnings.append("quality_queue.json 格式异常，已跳过损坏的标记。下次保存处理状态时会先备份原文件。")
    data["marks"][namespace] = decisions
    return path, data, damaged


def _removed_namespaces(proj, meta, marks):
    # 仅在安装清单完整时清理。保留离线目录、旧路径键和手动切换引擎前的标记。
    installs = meta.get("installations")
    if not isinstance(installs, list) or not all(
        isinstance(i, dict) and i.get("id") and i.get("game_dir") for i in installs
    ):
        return set()
    if not any(i["id"] == meta.get("active_installation_id") for i in installs):
        return set()
    live = set()
    for item in installs:
        for key in (item["id"], item["game_dir"]):
            for engine in (*BY_NAME, item.get("engine"), meta.get("engine"), "unknown", "", None):
                live.add(digest([proj.id, key, engine]))
    return marks.keys() - live


def _save_marks(proj, meta, path, saved, damaged):
    marks = saved["marks"]
    removed = _removed_namespaces(proj, meta, marks)
    for key in removed:
        del marks[key]
    try:
        if damaged or removed:
            backup_file_consistent(path, "damaged" if damaged else "pruned")
        save_json(path, saved)
    except OSError as exc:
        raise ValueError("队列标记备份或保存失败，请检查项目目录权限和磁盘空间。") from exc


def _memory_candidates(proj, missing, meta):
    contexts = None
    candidates = {}
    for src, rows in memory_hits(proj, missing, meta, DEFAULT_SCOPES, infer_series_key(proj)):
        if contexts is None:
            contexts = first_contexts(load_json(proj.contexts_path, {}).get("scenes") or [])
        scene, speaker = contexts.get(src, ("", ""))
        hit = rank_memory(src, rows, meta.get("engine"), scene, speaker)
        candidates[src] = (digest(rows), hit["best"]["dst"])
    return candidates


def _summary(proj, meta, sources, covered, counts, report):
    engine = str(meta.get("engine") or "").strip().lower()
    adapter = BY_NAME.get(engine)
    runtime = bool(adapter and adapter.get_capabilities(meta.get("game_dir")).get("runtime_translate"))
    ready = bool(runtime and os.path.isdir(meta.get("game_dir") or "") and covered
                 and proj.cache_store.has_mount_translation(covered))
    checked_at = report.get("checked_at")
    if report and (not checked_at or not isinstance(checked_at, (int, float))):
        checked_at = int(os.path.getmtime(proj.qa_path))
    return {
        "total": len(sources), "translated": len(covered), "counts": counts,
        "coverage_pct": round(len(covered) * 100 / len(sources), 2) if sources else 0,
        "qa_checked_at": checked_at, "qa_stale": bool(report and report.get("input_version") != qa_input_version(proj)),
        "can_mount": runtime, "mount_ready": ready, "mounted": bool(runtime and meta.get("hook_installed")),
        "ocr_only": adapter is None or engine == "nscripter" or (
            engine == "kirikiri" and proj.extraction_info(meta).get("extraction_summary", {}).get("state") == "ocr"
        ),
        "ocr_fallback": not ready,
    }


def quality_queue(proj, *, kind="all", state="pending", query="", page=1, size=30, change=None):
    if kind not in (*KINDS, "all") or state not in (*STATES, "all"):
        raise ValueError("队列筛选条件无效")
    with get_cache_lock(proj.id):
        meta = proj.meta
        sources = proj.extracted_sources()
        covered = proj.get_nonempty_cached_keys(sources)
        locked = proj.get_locked_keys()
        warnings = []
        report = read_qa_report(proj.qa_path, warnings)
        failed = read_quality_map(proj.failed_path, warnings)
        google = read_quality_map(proj.google_path, warnings)
        issues = defaultdict(list)
        for issue in report.get("issues", []):
            issues[issue["src"]].append(issue)
        installation = meta.get("active_installation_id") or meta.get("game_dir")
        namespace = digest([proj.id, installation, meta.get("engine")])
        path, saved, damaged = _read_marks(proj, namespace, warnings)
        decisions = saved["marks"][namespace]
        missing = [s for s in sources if s not in covered and s not in locked]
        memory = _memory_candidates(proj, missing, meta)
        query = query.strip().lower()
        dst_hits = proj.find_cached_dst_matches(query) if query else set()
        counts = dict.fromkeys(KINDS, 0)
        states = dict.fromkeys(STATES, 0)
        candidates = []
        marked = proj.get_cached_entries_page(decisions) if decisions else {}

        def row_version(src, tags, dst):
            memory_version = memory[src][0] if src in memory else None
            return digest([namespace, src, tags, dst, issues.get(src), failed.get(src), memory_version])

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
            notes = [str(note) for i in issues.get(src, []) if (note := i.get("detail") or i.get("category"))]
            if "failed" in tags and failed[src]:
                notes.insert(0, str(failed[src]))
            items.append({"src": src, "dst": dst, "locked": is_locked, "tags": tags,
                          "note": "；".join(notes), "state": current, "version": version})
            if src in memory:
                items[-1]["memory_dst"] = memory[src][1]
            if change and change.get("src") == src:
                target = change.get("state")
                if target not in STATES:
                    raise ValueError("请选择完成、忽略或重新打开")
                if change.get("version") != version or change.get("previous") != current:
                    raise StalePreview("条目已变化，请刷新队列")
                if target == "pending":
                    decisions.pop(src, None)
                    if not decisions:
                        del saved["marks"][namespace]
                else:
                    decisions[src] = {"state": target, "version": version}
                _save_marks(proj, meta, path, saved, damaged)
                return {"ok": True}
        if change is not None:
            if change.get("src") not in sources:
                raise StalePreview("条目不存在或原文已移除，请刷新队列")
            raise StalePreview("条目不在当前页或不符合筛选条件，请刷新队列")
        return {"items": items, "page": page, "size": size, "total": len(candidates), "states": states,
                "warnings": warnings, "summary": _summary(proj, meta, sources, covered, counts, report)}
