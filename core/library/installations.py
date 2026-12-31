"""Local installations of one work, including active-version selection."""
import hashlib
import os
import time

from core.library.name_parser import parse_release_name

EXTRACTION_PREFIX = {"kirikiri": "kag", "wolf": "wolf"}


def _primary_installation(meta):
    return next((meta[key] for key in ('text_primary_installation', 'kag_primary_installation',
                                      'wolf_primary_installation') if meta.get(key)), None)


def _make_install_id(game_dir: str) -> str:
    norm = os.path.normcase(os.path.abspath(game_dir))
    return "inst_" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]


def compute_game_fingerprint(game_dir, engine_name):
    from core.identity import compute_hard_fingerprint
    return compute_hard_fingerprint(game_dir, engine_name)


def installation_version(directory, engine, exe_path, parsed):
    from .version_detector import detect_binary_game_version
    binary = detect_binary_game_version(directory, engine, main_exe=exe_path)
    version = parsed.get('version') or ''
    if not version:
        parent = os.path.basename(os.path.dirname(directory))
        version = parse_release_name(parent)['version']
    if binary and (not version or binary.startswith(version + '.')):
        return binary
    return version or binary


def snapshot_updates(meta, directory, engine):
    """切回已有目录时复核该目录的快照，旧安装的提取时间不能跟着迁移。"""
    from .extraction import fingerprint
    field = EXTRACTION_PREFIX.get(engine, 'text') + '_extractions'
    reports = meta.get(field, {})
    key = _make_install_id(directory)
    report = reports.get(key, {})
    if not report.get('fingerprint') or not os.path.isdir(directory):
        return {}
    stale = report['fingerprint'] != fingerprint(directory, engine)
    return {field: {**reports, key: {**report, 'stale': stale}}}


class ProjectInstallations:
    def active_installation_id(self, meta):
        if meta.get('active_installation_id'):
            return meta['active_installation_id']
        installs = self.get_installations()
        return installs[0]['id'] if installs else ''

    def _preserve_unknown_snapshot(self):
        from .storage_migration import backup_file_consistent
        meta = self.meta
        if _primary_installation(meta) or len(meta.get('installations') or []) < 2:
            return
        backups = []
        for filename in ('dialogue_contexts.json', 'ui_texts.json', 'runtime_sources.json', 'extract_audit.json'):
            path = os.path.join(self.dir, filename)
            if os.path.isfile(path):
                backups.append(os.path.basename(backup_file_consistent(path, 'unassigned')))
        if backups:
            self.save_meta(text_primary_installation='unassigned', unassigned_backups=backups)

    def extraction_paths(self, meta):
        # 首次提取沿用历史路径，其他安装各自保留原文，词库仍归作品共享。
        primary = _primary_installation(meta)
        suffix = ""
        if primary and meta.get("game_dir"):
            key = _make_install_id(meta["game_dir"])
            if key != primary:
                suffix = f".{key}"
        return tuple(os.path.join(self.dir, f"{name}{suffix}.json") for name in (
            'dialogue_contexts', 'ui_texts', 'runtime_sources', 'extract_audit',
        ))

    def _bind_extraction_files(self, meta):
        self.contexts_path, self.ui_path, self.runtime_path, self.audit_path = self.extraction_paths(meta)

    def _prepare_installation_update(self, meta, updates):
        # 老项目切换安装前，先将无后缀的原文归给切换前的目录。
        prefix = EXTRACTION_PREFIX.get(meta.get('engine'), 'text')
        if meta.get('game_dir') and ('game_dir' in updates or (prefix == 'text' and 'installations' in updates)):
            if not _primary_installation(meta):
                meta[f'{prefix}_primary_installation'] = _make_install_id(meta['game_dir'])
        moved = (meta.get('game_dir') and 'game_dir' in updates
                 and _make_install_id(meta['game_dir']) != _make_install_id(updates['game_dir'] or ''))
        engine_changed = (meta.get('game_dir') and 'engine' in updates
                          and meta.get('engine') != updates['engine'])
        if moved or engine_changed or max(len(meta.get('installations') or []), len(updates.get('installations') or [])) > 1:
            meta['runtime_loopback_ambiguous'] = True
        # 旧版可能只写了顶层路径，修复激活 ID 时即便目录相同也要对齐快照。
        if 'active_installation_id' in updates and 'game_dir' in updates and _primary_installation(meta):
            summary = self.extraction_info(meta | updates)
            updates['last_extract_at'] = summary['last_extract_at']
            updates['last_extract_reason'] = summary['last_extract_reason']
        if moved or engine_changed:
            from core.ocr.runtime_observer import reset_runtime_ocr
            meta['installation_revision'] = int(meta.get('installation_revision') or 0) + 1
            reset_runtime_ocr(self.dir)

    def extraction_info(self, meta):
        prefix = EXTRACTION_PREFIX.get(meta.get("engine"), "text")
        if not _primary_installation(meta):
            return {}
        key = _make_install_id(meta.get("game_dir") or "")
        report = meta.get(f"{prefix}_extractions", {}).get(key, {})
        field = {'wolf': 'wolf_summary', 'kag': 'extraction_summary'}.get(prefix)
        details = {field: report} if field and report else {}
        if report.get('stale') or (prefix == 'text' and report and report.get('engine') != meta.get('engine')):
            reason = f'安装 {key} 的内容已变化，已保留上次快照，请重新提取'
            if report.get('retained') and report.get('reason'):
                reason += '。' + report['reason']
            return dict(last_extract_at=0, last_extract_reason=reason, snapshot_stale=True,
                        coverage_summary=report.get('coverage_summary'), **details)
        if prefix == 'text':
            if not report and meta.get('unassigned_backups'):
                return dict(last_extract_at=0, last_extract_reason='旧快照归属不明，已备份，请为此版本重新提取')
            return {"last_extract_at": report.get("at", 0), "last_extract_reason": report.get("reason", "该版本待提取"),
                    "coverage_summary": report.get('coverage_summary')}
        return {
            "last_extract_at": report.get("at", 0),
            "last_extract_reason": report.get("reason", "该版本待提取"),
            "coverage_summary": report.get('coverage_summary'),
            **details,
        }

    def get_installations(self) -> list[dict]:
        """获取该作品下的所有本地版本安装记录（兼容未迁移的旧版 meta.json）。"""
        m = self.meta
        raw = m.get("installations")
        if isinstance(raw, list) and raw:
            return [dict(x) for x in raw if isinstance(x, dict) and x.get("game_dir")]
        gdir = (m.get("game_dir") or "").strip()
        if not gdir:
            return []
        from core.library.import_hygiene import resolve_meaningful_dir_name
        raw_base = resolve_meaningful_dir_name(gdir)
        parsed = parse_release_name(raw_base)
        return [
            {
                "id": _make_install_id(gdir),
                "game_dir": os.path.abspath(gdir),
                "exe_path": m.get("exe_path", ""),
                "engine": m.get("engine", "unknown"),
                "version": parsed.get("version") or "",
                "edition": parsed.get("edition") or "",
                "platform": parsed.get("platform") or "",
                "label": raw_base,
                "added_at": int(m.get("created_at") or m.get("updated_at") or 0),
            }
        ]

    def add_or_update_installation(
        self,
        game_dir: str,
        exe_path: str = "",
        engine: str = "",
        version: str = "",
        edition: str = "",
        platform: str = "",
        label: str = "",
        activate: bool = True,
    ) -> dict:
        """在同一作品下新增或更新一个本地版本安装目录（不覆盖旧版本记录）。"""
        from core.identity import compute_content_signature_from_dir
        from core.library.import_hygiene import find_best_game_exe, resolve_meaningful_dir_name

        norm_dir = os.path.abspath(game_dir)
        norm_key = os.path.normcase(norm_dir)
        raw_base = resolve_meaningful_dir_name(norm_dir)
        parsed = parse_release_name(raw_base)
        eng = engine or self.meta.get("engine", "unknown")
        abs_exe = os.path.abspath(exe_path) if exe_path else find_best_game_exe(norm_dir, eng)
        ver = version or installation_version(norm_dir, eng, abs_exe, parsed)
        ed = edition if edition is not None and edition != "" else (parsed.get("edition") or "")
        plat = platform if platform is not None and platform != "" else (parsed.get("platform") or "")
        lbl = (label or raw_base).strip()
        now = int(time.time())

        with self.write_scope():
            m = self.meta
            insts = self.get_installations()
        target = previous = None
        for item in insts:
            if os.path.normcase(os.path.abspath(item["game_dir"])) == norm_key:
                previous = dict(item)
                item["game_dir"] = norm_dir
                if abs_exe:
                    item["exe_path"] = abs_exe
                if eng:
                    item["engine"] = eng
                if ver:
                    item["version"] = ver
                if ed:
                    item["edition"] = ed
                if plat:
                    item["platform"] = plat
                if lbl:
                    item["label"] = lbl
                target = item
                break

        if target is None:
            target = {
                "id": _make_install_id(norm_dir),
                "game_dir": norm_dir,
                "exe_path": abs_exe,
                "engine": eng,
                "version": ver,
                "edition": ed,
                "platform": plat,
                "label": lbl,
                "added_at": now,
            }
            insts.append(target)

        from .chinese_localization import FIELD, classify
        target[FIELD] = classify(target, previous=previous)

        aliases = list(m.get("aliases") or [])
        for cand in (raw_base, parsed.get("canonical_name") or ""):
            c = cand.strip()
            if c and c not in aliases and c not in (m.get("name"), m.get("title_zh"), m.get("original_title")):
                aliases.append(c)

        upd = {
            "installations": insts,
            "aliases": aliases,
        }
        should_activate = activate or len(insts) == 1
        if should_activate and len(insts) > 1:
            cur_id = m.get("active_installation_id") or ""
            cur_inst = next((x for x in insts if x.get("id") == cur_id), None)
            if cur_inst and cur_inst.get("id") != target["id"]:
                cur_ver = str(cur_inst.get("version") or "").strip()
                new_ver = str(target.get("version") or "").strip()
                if cur_ver and new_ver:
                    def _vkey(v: str):
                        import re as _re
                        parts = [int(x) for x in _re.findall(r"\d+", v)]
                        tail = _re.search(r"([a-z]+)$", v.lower())
                        return (parts, tail.group(1) if tail else "")
                    if _vkey(new_ver) < _vkey(cur_ver):
                        should_activate = False
                elif cur_ver and not new_ver:
                    should_activate = False

        from .id_evidence import active_fields
        from .project_lifecycle import ProjectConflict
        from .work_identity import conflicting_ids
        with self.write_scope():
            current = self.meta
            if any(current.get(key) != m.get(key) for key in ('installations', 'game_dir', 'active_installation_id')):
                raise ProjectConflict('项目安装已变化，请重新核对', 'installation_changed')
            identity = active_fields(current, target)
            if previous is None and (reason := conflicting_ids(current, target)):
                raise ProjectConflict(reason, 'installation_id_conflict')
            if should_activate:
                if current.get('active_installation_id') != target['id']:
                    upd.update(snapshot_updates(current, norm_dir, eng))
                upd.update(identity)
                upd.update({
                    "active_installation_id": target["id"],
                    "game_dir": target["game_dir"],
                    "exe_path": target.get("exe_path", ""),
                    "engine": target.get("engine") or eng,
                    "fingerprint": compute_game_fingerprint(norm_dir, eng) or current.get("fingerprint", ""),
                    "content_sig": compute_content_signature_from_dir(norm_dir, eng),
                })
            elif not current.get("active_installation_id") and insts:
                upd["active_installation_id"] = insts[0]["id"]
            upd['aliases'] = list(dict.fromkeys([*(current.get('aliases') or []), *aliases]))
            self.save_meta(**upd)
        return target

    def activate_installation(self, install_id: str) -> dict:
        """切换当前作品激活的本地版本目录（同步顶层 game_dir/exe_path/engine）。"""
        insts = self.get_installations()
        target = next((x for x in insts if x.get("id") == install_id), None)
        if not target:
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        from .id_evidence import active_fields
        from .project_cache import get_cache_lock
        with get_cache_lock(self.id):
            meta = self.meta
            engine = target.get('engine') or meta.get('engine', 'unknown')
            self.save_meta(
                **snapshot_updates(meta, target['game_dir'], engine), **active_fields(meta, target), installations=insts,
                active_installation_id=target["id"], game_dir=target["game_dir"],
                exe_path=target.get("exe_path", ""), engine=engine,
            )
        return target

    def rename_installation(self, install_id: str, custom_label: str) -> dict:
        """为指定版本目录设置用户自定义备注名（如“正式版 / 步兵补丁版”）。"""
        insts = self.get_installations()
        target = next((x for x in insts if x.get("id") == install_id), None)
        if not target:
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        target["custom_label"] = str(custom_label or "").strip()[:60]
        self.save_meta(installations=insts)
        return target

    def remove_installation(self, install_id: str) -> dict:
        """移除指定版本安装记录（至少保留 1 个版本；若移除当前激活版本则自动切换至剩余首个）。"""
        insts = self.get_installations()
        if len(insts) <= 1:
            raise ValueError("至少需要保留一个本地版本记录（如需彻底移除请使用删除游戏）")
        remaining = [x for x in insts if x.get("id") != install_id]
        if len(remaining) == len(insts):
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        upd = {"installations": remaining}
        if self.meta.get("active_installation_id") == install_id or not any(
            x.get("id") == self.meta.get("active_installation_id") for x in remaining
        ):
            from .id_evidence import active_fields
            nxt = remaining[0]
            upd.update(active_fields(self.meta, nxt))
            upd.update({
                "active_installation_id": nxt["id"],
                "game_dir": nxt["game_dir"],
                "exe_path": nxt.get("exe_path", ""),
                "engine": nxt.get("engine") or self.meta.get("engine", "unknown"),
            })
        self.save_meta(**upd)
        return {"removed": install_id, "remaining": len(remaining)}

    def set_engine(self, new_engine: str) -> dict:
        """手动或重新识别更新引擎类型，并同步当前激活版本记录、指纹与内容签名。"""
        from adapters import BY_NAME
        from core.identity import compute_content_signature_from_dir

        eng = str(new_engine or "").strip().lower()
        if eng not in BY_NAME:
            raise ValueError(f"不支持的引擎类型：{new_engine}")
        old_eng = str(self.meta.get("engine") or "generic").strip().lower()
        gdir = str(self.meta.get("game_dir") or "").strip()
        insts = self.get_installations()
        active_id = self.meta.get("active_installation_id") or (insts[0]["id"] if insts else "")
        for item in insts:
            if item.get("id") == active_id or (
                gdir and os.path.normcase(os.path.abspath(item["game_dir"])) == os.path.normcase(os.path.abspath(gdir))
            ):
                previous = dict(item)
                item["engine"] = eng
                if eng != old_eng:
                    from .chinese_localization import FIELD, classify
                    item[FIELD] = classify(item, previous=previous)
        upd = {"engine": eng, "installations": insts}
        if gdir and os.path.isdir(gdir):
            fp = compute_game_fingerprint(gdir, eng)
            if fp:
                upd["fingerprint"] = fp
            csig = compute_content_signature_from_dir(gdir, eng)
            if csig:
                upd["content_sig"] = csig
        self.save_meta(**upd)
        return {"previous_engine": old_eng, "engine": eng, "changed": old_eng != eng}

    def redetect_engine(self) -> dict:
        """基于游戏目录重新识别引擎（支持套娃解包探测），并自动同步至项目与当前版本。"""
        from adapters import detect_adapter, get_adapter
        from core.library.import_hygiene import unwrap_single_game_dir

        gdir = str(self.meta.get("game_dir") or "").strip()
        if not gdir or not os.path.isdir(gdir):
            raise ValueError(f"游戏目录不存在，无法重新识别：{gdir or '（空）'}")
        old_eng = str(self.meta.get("engine") or "generic").strip().lower()
        ad = detect_adapter(gdir)
        effective_dir = gdir
        if ad is None:
            unwrapped = unwrap_single_game_dir(gdir)
            if unwrapped != os.path.abspath(gdir):
                ad2 = detect_adapter(unwrapped)
                if ad2 is not None:
                    ad = ad2
                    effective_dir = unwrapped
        if ad is None:
            ad = get_adapter("generic")
        res = self.set_engine(ad.name)
        return {
            "previous_engine": old_eng,
            "detected_engine": ad.name,
            "display_name": ad.display_name,
            "changed": res["changed"],
            "game_dir": effective_dir,
        }

