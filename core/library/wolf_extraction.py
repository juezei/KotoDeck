"""Wolf 安装级提取快照、词典增量和翻译范围。"""
import logging
import os
import secrets
import time
from contextlib import nullcontext

from core.common import iter_source_texts, load_json, save_json, unique_source_texts, validate
from core.library.extraction import fingerprint
from core.library.installations import _make_install_id, _primary_installation
from core.library.recovery import importing
from core.library.runtime_sources import merge_snapshot_runtime, read_runtime
from core.library.storage_migration import CrossMediaJournal
from core.library.translation_sources import ignores_mtool


def translation_ui(ui):
    """新快照按实际译文查漏并允许重译。旧快照沿用中文目录仅核对的规则。"""
    if ui.get("translations_checked"):
        return ui
    from adapters import wolf_directory_language

    items = []
    for item in ui.get("items", []):
        if item.get("type") == "wolf_text":
            language = item.get("language")
            if language is None:
                folder = item.get("file", "").replace("\\", "/").rpartition("/")[0]
                language = wolf_directory_language(folder)
            if language == "zh" and not item.get("dst"):
                continue
        items.append(item)
    return {**ui, "count": len(items), "items": items}


def translation_counts(sources, cache, review_only):
    existing = invalid = skipped = covered = 0
    for src in sources:
        if src in cache:
            if validate(src, cache[src], engine="wolf"):
                invalid += 1
            else:
                existing += 1
                if src not in review_only:
                    covered += 1
        elif src in review_only:
            skipped += 1
    return {
        "existing_translations": existing,
        "needs_review": invalid,
        "skipped_localized": skipped,
        "untranslated": len(sources) - existing - invalid - skipped,
        "translation_total": len(sources) - len(review_only),
        "translation_covered": covered,
    }


def retained_extraction(proj):
    return bool(proj.extraction_info(proj.meta).get("wolf_summary", {}).get("retained"))


def needs_localized_review(proj, source):
    ui = load_json(proj.ui_path, {})
    if ui.get("translations_checked"):
        return False
    if not any(item.get("type") == "wolf_text" and item.get("text") == source for item in ui.get("items", [])):
        return False
    contexts = load_json(proj.contexts_path, {})
    return source not in unique_source_texts(contexts, translation_ui(ui))


def _can_confirm_empty(result):
    # 未读封包单独审计，不等于散文件读取失败。
    return (result["source_language"] != "auto" and result["effective_language"] == "unlocalized"
            and not result["unique_sources"] and not result["truncated"]
            and not any(group["failed"] for group in result["coverage"].values()))


def _retain_previous(proj, contexts, ui_items, result, excluded):
    if not contexts["scenes"] and not ui_items:
        old_scenes = load_json(proj.contexts_path, {}).get("scenes", [])
        if old_scenes and not (excluded and _can_confirm_empty(result)
                               and all(scene.get("file") in excluded for scene in old_scenes)):
            return True
        old_items = load_json(proj.ui_path, {}).get("items", [])
        # 上次全部原文的来源文件仍在，且本次明确排除了这些文件，才直接发布空快照。
        if excluded and _can_confirm_empty(result) and all(
            item.get("type") == "wolf_text" and item.get("file") in excluded for item in old_items
        ):
            return False
        return bool(old_items)
    if result.get("failed_count") or result.get("truncated"):
        old = load_json(proj.contexts_path, {})
        if old.get("stats", {}).get("effective_language") == result.get("effective_language"):
            previous = unique_source_texts(old, load_json(proj.ui_path, {}))
            return bool(set(previous).difference(unique_source_texts(contexts, {"items": ui_items})))
    return False


def _snapshot_translations(contexts, ui, translations):
    """同一次扫描中，内置中文优先于 MTool。每个位置保留自己的精翻。"""
    builtin = {}
    for src, item in iter_source_texts(contexts, ui):
        if item.get("dst") and item.get("translation_source", "builtin") == "builtin":
            builtin.setdefault(src, item["dst"])
    mtool = {src: dst for src, dst in translations.items() if src not in builtin}
    for src, item in iter_source_texts(contexts, ui):
        if src in builtin and item.get("type") == "wolf_mtool":
            item.update(dst=builtin[src], translation_source="builtin")
        elif src in mtool:
            item.update(dst=mtool[src], translation_source="mtool")
    return builtin, mtool


def publish_wolf(proj, game_dir, contexts, ui_items, audit, translations, result, signature, cancel_event=None,
                 *, excluded=None, confirm_empty=None, revision=0):
    """扫描在锁外完成，在锁内复核安装、缓存和取消状态。升级预览只写临时 JSON。"""
    persistent = hasattr(proj, "cache_db_path")
    with importing(proj) if persistent else nullcontext():
        if cancel_event and cancel_event.is_set():
            return {}
        key = _make_install_id(game_dir)
        meta = proj.meta if persistent else {}
        if ((meta.get("game_dir") and (_make_install_id(meta["game_dir"]) != key or meta.get("engine") != "wolf"))
                or meta.get('installation_revision', 0) != revision or fingerprint(game_dir, 'wolf') != signature):
            raise ValueError(f"安装 {key} 的目录、引擎或源文件已变化，请重新提取")
        if persistent:
            proj._bind_extraction_files(meta)
        ui = {"count": len(ui_items), "items": ui_items, "translations_checked": True}
        builtin, mtool = _snapshot_translations(contexts, ui, translations)
        has_mtool = bool(translations)
        if ignores_mtool(meta):
            mtool = {}
            for _, item in iter_source_texts(contexts, ui):
                if item.get('translation_source') == 'mtool':
                    item['dst'] = ''
        sources = unique_source_texts(contexts, ui)
        cache = proj.get_cached_many(set(sources).union(translations)) if persistent else proj.load_cache()
        retained = persistent and _retain_previous(proj, contexts, ui_items, result, excluded)
        if confirm_empty is not None:
            last = meta.get("wolf_extractions", {}).get(key, {})
            if not (retained and _can_confirm_empty(result) and last.get("retained")
                    and last.get("source_language") == result["source_language"]
                    and last.get("empty_confirmation") == confirm_empty):
                raise ValueError("提取结果已变化，请重新提取并核对后再确认空快照")
            retained = False
        imported, paired = {}, {}
        if not retained:
            imported = {src: dst for src, dst in mtool.items() if not (cache.get(src) or '').strip()}
            paired = {src: dst for src, dst in builtin.items() if not (cache.get(src) or '').strip()}
            collisions = builtin.keys() & cache.keys()
            if persistent and collisions:
                metadata = proj.get_cache_meta()
                for src in collisions:
                    previous = metadata.get(src, {})
                    if previous.get("source") == "mtool" and previous.get("status") != "locked":
                        paired[src] = builtin[src]
            if persistent:
                for src in proj.get_locked_keys():
                    imported.pop(src, None)
                    paired.pop(src, None)
        additions = imported | paired
        result = {**result, **translation_counts(sources, cache | additions, set()),
                  "imported_existing": len(imported), "imported_builtin": len(paired),
                  "builtin_count": len(builtin), "mtool_count": len(mtool.keys() & set(sources)),
                  "retained": retained, "skipped": retained}
        if retained:
            result["reason"] += "；已保留上次成功的原文，请重新选择来源并提取后再翻译"
            if _can_confirm_empty(result):
                result["empty_confirmation"] = secrets.token_hex(16)
        from .text_structure import annotate
        result['coverage_summary'] = annotate(contexts, ui, audit, game_dir)
        result['coverage_summary']['has_mtool'] = has_mtool
        if persistent and not retained:
            merge_snapshot_runtime(contexts, ui, result['coverage_summary'], read_runtime(proj))
            from .text_updates import compare_snapshot
            compare_snapshot(proj, contexts, ui, audit, result["coverage_summary"])
        audit.update({field: value for field, value in result.items() if field != 'coverage'})
        audit['wolf_coverage'] = result['coverage']
        for snapshot in (contexts, ui, audit):
            snapshot['fingerprint'] = signature
        contexts["stats"].update(result)
        # 只有真实作品需要事务。临时预览没有持久词库和元数据。
        targets = []
        if not retained:
            targets.extend([proj.contexts_path, proj.ui_path, proj.audit_path])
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
                    for source, mapping in (("builtin", paired), ("mtool", imported)):
                        if mapping:
                            proj.update_cache(mapping, source=source, respect_locked=True, return_dict=False)
                else:
                    proj.save_cache(cache | additions)
            if persistent:
                now = int(time.time())
                reports = dict(meta.get("wolf_extractions", {}))
                snapshot_stamp = load_json(proj.contexts_path, {}).get('fingerprint') if retained else signature
                reports[key] = {**result, "at": now, "fingerprint": snapshot_stamp, "installation_id": key}
                proj.save_meta(wolf_primary_installation=_primary_installation(meta) or key,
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
