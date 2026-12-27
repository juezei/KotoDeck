"""Wolf 安装级提取快照、词典增量和翻译范围。"""
import logging
import os
import time
from contextlib import nullcontext

from core.common import load_json, save_json, unique_source_texts, validate
from core.library.installations import _make_install_id
from core.library.recovery import importing
from core.library.storage_migration import CrossMediaJournal


def translation_ui(ui):
    """中文目录仅供对照。旧版 Wolf 条目没有 language，沿用目录识别规则。"""
    from adapters import wolf_directory_language

    items = []
    for item in ui.get("items", []):
        if item.get("type") == "wolf_text":
            language = item.get("language")
            if language is None:
                folder = item.get("file", "").replace("\\", "/").rpartition("/")[0]
                language = wolf_directory_language(folder)
            if language == "zh":
                continue
        items.append(item)
    return {**ui, "count": len(items), "items": items}


def translation_counts(sources, cache, review_only):
    existing = invalid = skipped = 0
    for src in sources:
        if src in cache:
            if validate(src, cache[src], engine="wolf"):
                invalid += 1
            else:
                existing += 1
        elif src in review_only:
            skipped += 1
    return {
        "existing_translations": existing,
        "needs_review": invalid,
        "skipped_localized": skipped,
        "untranslated": len(sources) - existing - invalid - skipped,
    }


def retained_extraction(proj):
    return bool(proj.extraction_info(proj.meta).get("wolf_summary", {}).get("retained"))


def needs_localized_review(proj, source):
    ui = load_json(proj.ui_path, {})
    if not any(item.get("type") == "wolf_text" and item.get("text") == source for item in ui.get("items", [])):
        return False
    contexts = load_json(proj.contexts_path, {})
    return source not in unique_source_texts(contexts, translation_ui(ui))


def _retain_previous(proj, contexts, ui_items, result):
    if not contexts["scenes"] and not ui_items:
        return bool(load_json(proj.contexts_path, {}).get("scenes") or load_json(proj.ui_path, {}).get("items"))
    if result.get("failed_count"):
        old = load_json(proj.contexts_path, {})
        if old.get("stats", {}).get("effective_language") == result.get("effective_language"):
            previous = unique_source_texts(old, load_json(proj.ui_path, {}))
            return bool(set(previous).difference(unique_source_texts(contexts, {"items": ui_items})))
    return False


def publish_wolf(proj, game_dir, contexts, ui_items, audit, translations, result, cancel_event=None):
    """扫描在锁外完成，在锁内复核安装、缓存和取消状态。升级预览只写临时 JSON。"""
    persistent = hasattr(proj, "cache_db_path")
    with importing(proj) if persistent else nullcontext():
        if cancel_event and cancel_event.is_set():
            return {}
        key = _make_install_id(game_dir)
        meta = proj.meta if persistent else {}
        if meta.get("game_dir") and (_make_install_id(meta["game_dir"]) != key or meta.get("engine") != "wolf"):
            raise ValueError("提取期间安装或引擎已切换，请重新提取")
        if persistent:
            proj._bind_extraction_files(meta)
        ui = {"count": len(ui_items), "items": ui_items}
        sources = unique_source_texts(contexts, ui)
        review_only = set(sources).difference(unique_source_texts(contexts, translation_ui(ui)))
        cache = proj.get_cached_many(set(sources).union(translations)) if persistent else proj.load_cache()
        retained = persistent and _retain_previous(proj, contexts, ui_items, result)
        additions = {src: dst for src, dst in translations.items() if src not in cache and not retained}
        result = {**result, **translation_counts(sources, cache | additions, review_only),
                  "imported_existing": len(additions), "retained": retained, "skipped": retained}
        if retained:
            result["reason"] += "；已保留上次成功的原文，请重新选择来源并提取后再翻译"
        audit.update(result)
        contexts["installation_id"] = key
        contexts["stats"].update(result)
        # 只有真实作品需要事务。临时预览没有持久词库和元数据。
        targets = [proj.audit_path]
        if not retained:
            targets.extend([proj.contexts_path, proj.ui_path])
        if persistent:
            targets.append(proj.meta_path)
            if additions:
                targets.append(proj.cache_db_path)
        journal = CrossMediaJournal(proj.dir, "extract_wolf").begin(targets)
        try:
            if not retained:
                save_json(proj.contexts_path, contexts, indent=None)
                save_json(proj.ui_path, ui)
            save_json(proj.audit_path, audit)
            if additions:
                if persistent:
                    proj.update_cache(additions, source="mtool", respect_locked=True, return_dict=False)
                else:
                    proj.save_cache(cache | additions)
            if persistent:
                now = int(time.time())
                reports = {**meta.get("wolf_extractions", {}), key: {**result, "at": now}}
                proj.save_meta(wolf_primary_installation=meta.get("wolf_primary_installation") or key,
                               wolf_extractions=reports, last_extract_at=now, last_extract_reason=result["reason"])
            if not cancel_event or not cancel_event.is_set():
                journal.commit()
                return result
        except Exception:
            journal.rollback()
            raise
        else:
            journal.rollback()
            return {}
        finally:
            if not os.path.exists(journal.journal_path):
                for backup in filter(None, journal.backups.values()):
                    try:
                        os.remove(backup)
                    except OSError:
                        logging.getLogger(__name__).warning("无法清理 Wolf 提取事务的临时备份")
