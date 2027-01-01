"""KAG 离线提取结果、外部词典合并及可回滚的项目写入。"""
from __future__ import annotations

import logging
import os
import time
from collections import Counter
from pathlib import Path

from core.common import load_json, save_json, validate
from core.library.extraction import fingerprint
from core.library.installations import _make_install_id, _primary_installation
from core.library.recovery import importing
from core.library.runtime_sources import merge_snapshot_runtime, read_runtime
from core.library.storage_migration import CrossMediaJournal
from core.library.translation_sources import ignores_mtool
from .kag import decode_script, parse_script

_MAX_ITEMS = 50000


def collect_scenes(scripts, issues, encoding, progress_cb, stop_event, *, ui_items=None, previous_keys=None):
    scenes, details = [], []
    unknown = Counter()
    for index, script in enumerate(scripts):
        if stop_event and stop_event.is_set():
            break
        path, source = script["path"], script["source"]
        if progress_cb:
            progress_cb({"message": f"解析 KAG · {path}", "done_jobs": index, "total_jobs": len(scripts)})
        try:
            text, codec = decode_script(script["data"], encoding)
        except ValueError as exc:
            issues.append({"file": f"{source}/{path}", "stage": "decode", "reason": str(exc)})
            continue
        hints = []
        parsed, counts = parse_script(text, path, ui_items=hints, previous_keys=previous_keys)
        if counts["malformed"]:
            issues.append({"file": f"{source}/{path}", "reason": f"跳过 {counts['malformed']} 处不完整的 KAG 结构"})
        origin = {"source": source, "encoding": codec}
        counts["button_hints"] = len(hints)
        if ui_items is not None:
            ui_items.extend({**hint, **origin} for hint in hints)
        for scene in parsed:
            scene.update(origin)
        scenes.extend(parsed)
        unknown.update(counts["unknown_tags"])
        newlines = {"crlf": text.count("\r\n"), "lf": text.count("\n") - text.count("\r\n"),
                    "cr": text.count("\r") - text.count("\r\n")}
        details.append({"file": path, **origin, "newlines": newlines, **counts})
    return scenes, details, dict(unknown.most_common(50))


def read_dictionaries(root, native, issues):
    """按原文合并，命中剧情的键只贡献译文，保留原有的全部出现位置。"""
    items, translations, keys = [], {}, set()
    if not root.is_dir():
        return items, translations, 0
    try:
        paths = sorted(root.iterdir())
    except OSError:
        issues.append({"file": root.name, "reason": "无法枚举外部词典"})
        return items, translations, 0
    for path in paths:
        if not (path.name.lower().startswith("manualtransfile") and path.suffix.lower() == ".json"):
            continue
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_size > 32 << 20:
                raise ValueError("文件异常或超过 32 MiB")
            data = load_json(str(path))
            if not isinstance(data, dict):
                raise ValueError("需要 JSON 对象")
        except (OSError, ValueError, RecursionError):
            issues.append({"file": path.name, "reason": "外部词典不可读、格式错误或超过 32 MiB"})
            continue
        rejected = 0
        for index, (src, dst) in enumerate(data.items(), 1):
            if not src.strip() or src.startswith("MTool_Meta_DO_NOT_REMOVE"):
                continue
            if src not in keys:
                if len(keys) >= _MAX_ITEMS:
                    issues.append({"file": path.name, "reason": "外部词典达到 5 万条上限"})
                    return items, translations, len(keys)
                keys.add(src)
                if src not in native:
                    items.append({"id": f"{path.name}:{index}", "file": path.name,
                                  "type": "kirikiri_mtool", "text": src, "dst": ""})
            if isinstance(dst, str) and dst.strip() and dst.strip() != src.strip():
                if validate(src, dst, engine="kirikiri"):
                    rejected += 1
                else:
                    translations.setdefault(src, dst)
        if rejected:
            issues.append({"file": path.name, "reason": f"{rejected} 条外部译文未通过校验"})
    return items, translations, len(keys)


def summarize(stats, details, issues, keys):
    choices = sum(d["choices"] for d in details)
    total = sum(d["entries"] for d in details)
    hints = sum(d.get("button_hints", 0) for d in details)
    state = "script" if total or hints else ("dictionary" if keys else "ocr")
    reasons = []
    if (total or hints) and issues:
        state = "partial"
    if not total:
        container = "内嵌 XP3" if stats["embedded_xp3_exes"] else "XP3 / KAG"
        reason = f"{container} 未提取到可见剧情"
        if hints:
            reason += f"，提取到 {hints} 处按钮提示"
        elif keys:
            reason += "，仅有外部词典"
        reasons.append(reason)
        if stats["scn"]:
            reasons.append(f"暂不支持 {stats['scn']} 个 SCN 场景")
    if issues:
        for issue in issues[:2]:
            detail = issue["reason"].removesuffix("，可使用局内 OCR")
            reasons.append(f"{issue['file'][:120]} · {detail}")
        if len(issues) > 2:
            reasons.append(f"共 {len(issues)} 项提示，详见提取审计")
    return {"state": state, "scripts": len(details), "dialogues": total - choices,
            "choices": choices, "dictionary": keys, "ui": hints, "reason": "；".join(reasons)}


def publish(proj, root, contexts, ui, audit, translations, stop_event, signature, revision=0):
    """在项目锁内复查安装与现有译文，失败时成组回滚。"""
    with importing(proj):
        meta = proj.meta
        key = _make_install_id(str(root))
        if ((meta.get("game_dir") and Path(meta["game_dir"]).absolute() != root)
                or meta.get('installation_revision', 0) != revision or meta.get('engine', 'kirikiri') != 'kirikiri'
                or fingerprint(root, "kirikiri") != signature):
            raise ValueError(f"提取期间切换安装或源文件已变化（{key}），请重新提取")
        if stop_event and stop_event.is_set():
            return None
        summary = audit["summary"]
        items = ui['items']
        for snapshot in (contexts, ui, audit):
            snapshot['fingerprint'] = signature
        previous = meta.get("kag_extractions", {})
        preserve = False
        if not contexts["scenes"] or audit["missed_count"]:
            old = load_json(proj.contexts_path, {}).get("scenes", [])
            prior_lines = Counter((s.get("file"), e["text"]) for s in old for e in s["entries"])
            current = Counter((s["file"], e["text"]) for s in contexts["scenes"] for e in s["entries"])
            preserve = bool(prior_lines - current)
            old_items = load_json(proj.ui_path, {}).get("items", [])
            if audit["missed_count"]:
                prior_hints = Counter(i["text"] for i in old_items if i.get("type") == "kirikiri_button_hint")
                current_hints = Counter(i["text"] for i in items if i.get("type") == "kirikiri_button_hint")
                preserve |= bool(prior_hints - current_hints)
            if not items and not contexts["scenes"]:
                preserve |= bool(old_items)
        summary["retained"] = preserve
        audit['coverage']['has_mtool'] = bool(translations)
        if ignores_mtool(meta):
            translations = {}
            for row in [*items, *(item for scene in contexts['scenes'] for item in scene['entries'])]:
                if row.get('dst_source') == 'mtool':
                    row['dst'] = ''
        if preserve:
            summary["reason"] += "；本次未替换上次成功的原文与场景"
            translations = {}
        elif hasattr(proj, 'cache_db_path'):
            merge_snapshot_runtime(contexts, ui, audit['coverage'], read_runtime(proj))
            from core.library.text_updates import compare_snapshot
            compare_snapshot(proj, contexts, ui, audit, audit["coverage"])
            summary["coverage_summary"] = audit["coverage"]
        existing = proj.get_cached_many(translations) if translations and hasattr(proj, "cache_db_path") else {}
        additions = {src: dst for src, dst in translations.items() if not (existing.get(src) or "").strip()}
        if additions.keys() & existing.keys():
            for locked in proj.get_locked_keys():
                additions.pop(locked, None)
        targets = [proj.meta_path]
        if not preserve:
            targets.extend([proj.contexts_path, proj.ui_path, proj.audit_path])
        if additions and hasattr(proj, "cache_db_path"):
            targets.append(proj.cache_db_path)
        journal = CrossMediaJournal(proj.dir, "extract_kag").begin(targets)
        try:
            if not preserve:
                save_json(proj.contexts_path, contexts, indent=None)
                save_json(proj.ui_path, ui)
                save_json(proj.audit_path, audit)
            if additions:
                proj.update_cache(additions, source="mtool", respect_locked=True, return_dict=False)
            now = int(time.time())
            snapshot_stamp = load_json(proj.contexts_path, {}).get('fingerprint') if preserve else signature
            report = {**summary, "at": now, "fingerprint": snapshot_stamp, "installation_id": key}
            proj.save_meta(kag_primary_installation=_primary_installation(meta) or key,
                           kag_extractions={**previous, key: report},
                           last_extract_at=now, last_extract_reason=summary["reason"])
            if stop_event and stop_event.is_set():
                journal.rollback()
            else:
                journal.commit()
                return len(additions)
        except Exception:
            journal.rollback()
            raise
        finally:
            # 回滚失败时保留日志与备份供下次打开恢复。
            if not os.path.exists(journal.journal_path):
                for backup in filter(None, journal.backups.values()):
                    try:
                        os.remove(backup)
                    except OSError:
                        logging.getLogger(__name__).warning("无法清理 KAG 提取事务的临时备份")
        return None
