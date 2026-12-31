"""多游戏项目管理：每个游戏拥有独立目录 projects/<project_id>/，词库跨版本复用。"""
import hashlib
import os
import re
import secrets
import time
from contextlib import nullcontext

from core.cache_store import CacheStore
from core.common import PROJECTS_DIR, load_json, save_json, unique_source_texts
from core.library import storage_migration as _sm
from core.library.name_parser import parse_release_name
from core.library.quality_files import read_quality_map
from .installations import ProjectInstallations, _make_install_id, compute_game_fingerprint, installation_version
from .project_cache import ProjectCache, get_cache_lock
from .project_merge import merge_project_data as merge_project_data
from .project_lifecycle import (
    INSTALLATION_OWNERSHIP_LOCK, ProjectConflict, canonical_path, installation_paths, iter_project_records,
    project_epoch, reject_reserved_installations, require_active,
)

_EXTRACTED_SRCS_CACHE: dict[
    str, tuple[tuple[tuple[int, int], tuple[int, int]], tuple[str, ...], int, int]
] = {}
_EXTRACTED_SRCS_CACHE_MAX = 32
_EXTRACTED_SRCS_CACHE_MIN_BYTES = 32768


def _file_stat_sig(path: str) -> tuple[int, int]:
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def _load_extracted_summary(contexts_path: str, ui_path: str) -> tuple[tuple[str, ...], int, int]:
    ctx_sig = _file_stat_sig(contexts_path)
    ui_sig = _file_stat_sig(ui_path)
    sig = (ctx_sig, ui_sig)
    total_bytes = ctx_sig[1] + ui_sig[1]
    key = os.path.normcase(os.path.abspath(contexts_path))
    if total_bytes >= _EXTRACTED_SRCS_CACHE_MIN_BYTES:
        cached = _EXTRACTED_SRCS_CACHE.get(key)
        if cached and cached[0] == sig:
            return cached[1], cached[2], cached[3]
    dc = load_json(contexts_path, {"scenes": []})
    ui = load_json(ui_path, {"items": []})
    srcs = tuple(unique_source_texts(dc, ui))
    scenes_cnt = len(dc.get("scenes", []))
    ui_cnt = len(ui.get("items", []))
    if total_bytes >= _EXTRACTED_SRCS_CACHE_MIN_BYTES:
        if len(_EXTRACTED_SRCS_CACHE) >= _EXTRACTED_SRCS_CACHE_MAX:
            _EXTRACTED_SRCS_CACHE.pop(next(iter(_EXTRACTED_SRCS_CACHE)), None)
        _EXTRACTED_SRCS_CACHE[key] = (sig, srcs, scenes_cnt, ui_cnt)
    return srcs, scenes_cnt, ui_cnt


def make_project_id(game_dir):
    from core.library.import_hygiene import resolve_meaningful_dir_name
    norm = os.path.abspath(game_dir)
    base = resolve_meaningful_dir_name(norm) or "game"
    slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", base).strip("_")[:32] or "game"
    h = hashlib.sha1(norm.lower().encode("utf-8")).hexdigest()[:6]
    return f"{slug}_{h}"


PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff-]{1,80}$")


def validate_project_id(project_id, *, projects_dir=None):
    """严格校验 project_id，阻止 ../、绝对路径、盘符与非法分隔符。"""
    if not isinstance(project_id, str):
        raise ValueError("无效的 project_id")
    pid = project_id.strip()
    if not pid or pid in (".", "..") or not PROJECT_ID_RE.fullmatch(pid):
        raise ValueError(f"非法的 project_id：{project_id!r}")
    root_real = os.path.realpath(projects_dir or PROJECTS_DIR)
    target_real = os.path.realpath(os.path.join(root_real, pid))
    try:
        if os.path.commonpath([root_real, target_real]) != root_real or target_real == root_real:
            raise ValueError(f"project_id 路径越界：{project_id!r}")
    except ValueError as e:
        raise ValueError(f"project_id 路径越界：{project_id!r}") from e
    return pid


def project_dir_exists(project_id, *, projects_dir=None) -> bool:
    """校验 project_id 合法性并仅检查项目目录是否存在（绝不创建目录或初始化 cache.db）。"""
    root = projects_dir or PROJECTS_DIR
    pid = validate_project_id(project_id, projects_dir=root)
    return os.path.isdir(os.path.realpath(os.path.join(root, pid)))


class Project(ProjectInstallations, ProjectCache):
    def __init__(self, project_id, *, projects_dir=None, must_exist=False, allow_scratch=False):
        self.projects_dir = root = projects_dir or PROJECTS_DIR
        self.id = validate_project_id(project_id, projects_dir=root)
        self.dir = os.path.realpath(os.path.join(root, self.id))
        self.meta_path = os.path.join(self.dir, "meta.json")
        with get_cache_lock(self.id):
            self._epoch = project_epoch(self.dir)
            missing_directory = must_exist and not os.path.isdir(self.dir)
            purged_record_missing = self._epoch and (must_exist or allow_scratch) and not os.path.isfile(self.meta_path)
            if missing_directory or purged_record_missing:
                raise ProjectConflict("项目已移除，请刷新后重试", "project_missing", project_id=self.id)
            meta = self.meta
            saved_id = meta.get("id")
            if isinstance(saved_id, str) and os.path.normcase(saved_id) == os.path.normcase(self.id):
                self.id = saved_id
            require_active(self.id, meta)
            os.makedirs(self.dir, exist_ok=True)
            _sm.recover_interrupted_journal(self.dir)
            require_active(self.id, self.meta)
            _sm.migrate_project_meta_file(self.meta_path)
            self._generation = self.meta.get("lifecycle_generation", 0)
            self._preserve_unknown_snapshot()
        self._bind_extraction_files(self.meta)
        self.glossary_path = os.path.join(self.dir, "glossary.json")
        self.terms_path = os.path.join(self.dir, "terms.json")
        self.rules_path = os.path.join(self.dir, "rules.json")
        self.cache_path = os.path.join(self.dir, "translation_cache.json")
        self.cache_db_path = os.path.join(self.dir, "cache.db")
        self.cache_store = CacheStore(self.cache_db_path, legacy_json_path=self.cache_path, write_scope=self.write_scope)
        self.failed_path = os.path.join(self.dir, "failed_items.json")
        self.google_path = os.path.join(self.dir, "google_fallback.json")
        self.qa_path = os.path.join(self.dir, "qa_report.json")
        self.mtool_path = os.path.join(self.dir, "mtool_export.json")

    @property
    def meta(self):
        return load_json(self.meta_path, {})

    def assert_active(self):
        if self._epoch != project_epoch(self.dir):
            raise ProjectConflict("项目已彻底删除，请刷新后重试", "project_lifecycle_changed", project_id=self.id)
        meta = self.meta
        require_active(self.id, meta, self._generation)
        return meta

    def save_meta(self, *, chinese_review_installation_id="", **updates):
        claims = "game_dir" in updates or "installations" in updates
        with self.write_scope(), (INSTALLATION_OWNERSHIP_LOCK if claims else nullcontext()):
            _sm.migrate_project_meta_file(self.meta_path)
            m = self.meta
            _sm.check_json_schema_version(m, "meta.json", _sm.PROJECT_META_SCHEMA_VERSION)
            if claims:
                reject_reserved_installations(self.projects_dir, installation_paths(m | updates) - installation_paths(m))
            if updates.get("installations"):
                from .chinese_localization import preserve_manual_reviews
                preserve_manual_reviews(m.get("installations") or [], updates["installations"],
                                        reviewed_installation_id=chinese_review_installation_id)
            self._prepare_installation_update(m, updates)
            from .store_provenance import sync_identity
            sync_identity(m, updates)
            from .cover_storage import identity_snapshot
            from .title_candidates import TITLE_FIELDS, next_title_revision
            if "title_zh_revision" in updates or any(k in updates and m.get(k) != updates[k] for k in TITLE_FIELDS) or (
                identity_snapshot(m) != identity_snapshot(m | updates)
            ):
                updates["title_zh_revision"] = next_title_revision(m)
            m.update(updates)
            m.setdefault("id", self.id)
            if not os.path.isfile(self.meta_path):
                m = _sm.normalize_project_meta(m)
            m["updated_at"] = int(time.time())
            save_json(self.meta_path, m)
            self._bind_extraction_files(m)
            return m

    def ensure_runtime_token(self) -> str:
        """获取或生成当前游戏的独立 Runtime Token（与全局管理 API_TOKEN 隔离）。"""
        m = self.meta
        tok = (m.get("runtime_token") or "").strip()
        if not tok:
            tok = secrets.token_urlsafe(24)
            self.save_meta(runtime_token=tok)
        return tok

    def cover_path(self, *, include_placeholder=False):
        meta = self.meta
        cov = meta.get("cover", "")
        if not cov or os.path.basename(cov) != cov:
            return ""
        p = os.path.join(self.dir, cov)
        if include_placeholder or meta.get('cover_source') == 'manual':
            return p if os.path.isfile(p) else ''
        from .cover_storage import is_auto_icon
        digest = (meta.get('cover_evidence') or {}).get('sha256') or ''
        if digest and digest == meta.get('placeholder_icon_sha256') and is_auto_icon(meta):
            return ''
        if (meta.get('engine') or '').startswith('rpgmaker'):
            from .cover_extractor import is_rpgmaker_default_icon, RPGM_DEFAULT_ICON_SHA256_PREFIXES
            if digest.startswith(RPGM_DEFAULT_ICON_SHA256_PREFIXES) or (not digest and is_rpgmaker_default_icon(p)):
                return ''
        return p if os.path.isfile(p) else ""

    def extracted_sources(self) -> tuple[str, ...]:
        """与项目覆盖率共用当前提取结果的去重原文和文件缓存。"""
        self._bind_extraction_files(self.meta)
        return _load_extracted_summary(self.contexts_path, self.ui_path)[0]

    def stats(self):
        m = self.meta
        self._bind_extraction_files(m)
        cache_size = self.count_cache()
        locked_count = len(self.get_locked_keys())
        srcs, scenes_cnt, ui_cnt = _load_extracted_summary(self.contexts_path, self.ui_path)
        extraction = self.extraction_info(m)
        wolf = extraction.get("wolf_summary", {})
        if m.get("engine") == "wolf" and (wolf or srcs):
            from .wolf_extraction import translation_counts, translation_ui

            review_only = set()
            if wolf.get("retained") or wolf.get("translation_total") != len(srcs):
                ui = translation_ui(load_json(self.ui_path, {}))
                review_only = set(srcs).difference(unique_source_texts(load_json(self.contexts_path, {}), ui))
            counts = translation_counts(srcs, self.get_cached_many(srcs), review_only)
            # 保留快照时项目统计来自旧原文，审计仍须如实显示本次扫描结果。
            if not wolf.get("retained"):
                extraction["wolf_summary"] = {**wolf, **counts}
            covered = counts["existing_translations"]
            missing = counts["untranslated"]
        else:
            covered = self.count_cached_sources(srcs) if srcs else 0
            missing = len(srcs) - covered
        cov_path = self.cover_path()
        upd = int(m.get("updated_at") or 0)
        created = int(m.get("created_at") or upd or 0)
        first_l = int(m.get("first_launched_at") or 0)
        last_l = int(m.get("last_launched_at") or 0)
        from adapters import BY_NAME
        from core.library.game_inspector import disambiguate_installations
        from core.library.import_hygiene import detect_external_translation_hint
        from core.library.cover_storage import summarize_cover
        insts = disambiguate_installations(self.get_installations(), m.get("engine", ""))
        active_inst_id = m.get("active_installation_id") or (insts[0]["id"] if insts else "")
        from .translation_sources import comparison_summary
        ext_tr_hint = detect_external_translation_hint(m.get("game_dir", ""), m.get("engine", ""))
        comparison = comparison_summary(m, extraction, len(srcs), covered, ext_tr_hint)
        for inst in insts:
            if inst.get('id') == active_inst_id:
                inst['chinese_localization'] = comparison['chinese_localization']
        adapter = BY_NAME.get(m.get("engine"))
        caps = adapter.get_capabilities(m.get("game_dir")) if adapter else {}
        block_reason = caps.get("mount_block_reason", "")
        from .title_candidates import display_original, project_title_summary
        from .store_provenance import id_sources
        return {
            "id": self.id,
            "name": display_original(m, "name") or self.id,
            **project_title_summary(m),
            "search_title_zh": str(m.get("search_title_zh") or ""),
            "internal_title": m.get("internal_title", ""),
            "original_title": display_original(m, "original_title"),
            "developer": m.get("developer", ""),
            "aliases": m.get("aliases") if isinstance(m.get("aliases"), list) else [],
            "rj_code": m.get("rj_code", ""),
            "steam_app_id": str(m.get("steam_app_id") or ""),
            "id_sources": id_sources(m),
            "release_links": m.get("release_links") or [],
            "installations": insts,
            "active_installation_id": active_inst_id,
            'extraction_undo_token': (m.get('extraction_undo') or {}).get('token', '')
                if (m.get('extraction_undo') or {}).get('installation') == active_inst_id else '',
            "version_count": len(insts),
            **comparison,
            "game_dir": m.get("game_dir", ""),
            "exe_path": m.get("exe_path", ""),
            "engine": m.get("engine", "unknown"),
            "fingerprint": m.get("fingerprint", ""),
            "mount_block_reason": block_reason,
            "hook_installed": m.get("hook_installed", False) and not block_reason and m.get("engine") not in ("kirikiri", "wolf"),
            "total_unique": len(srcs),
            "total_lines": len(srcs),
            "translated": covered,
            "translated_lines": covered,
            "missing": missing,
            "cache_size": cache_size,
            "locked_count": locked_count,
            "last_extract_at": int(m.get("last_extract_at") or 0),
            "last_extract_reason": str(m.get("last_extract_reason") or ""),
            **extraction,
            "context_cache_size": self.cache_store.context_count(),
            "scenes": scenes_cnt,
            "ui_items": ui_cnt,
            "failed": len(read_quality_map(self.failed_path)),
            "google_fallback": len(read_quality_map(self.google_path)),
            "tags": m.get("tags") if isinstance(m.get("tags"), list) else [],
            "note": m.get("note", ""),
            "favorite": bool(m.get("favorite", False)),
            **summarize_cover(m, cov_path, self.id, upd),
            "release_id": m.get("release_id", ""),
            "external_ids": m.get("external_ids") or {},
            "created_at": created,
            "updated_at": upd,
            "first_launched_at": first_l,
            "last_launched_at": last_l,
            "play_seconds": int(m.get("play_seconds") or 0),
            "launch_count": int(m.get("launch_count") or 0),
            "running": self._is_running(),
            "translation_mode": "pack_only" if m.get("translation_mode") == "pack_only" else "auto",
            "chinese_detect_reason": str(m.get("chinese_detect_reason") or ""),
            "has_external_translation": bool(ext_tr_hint),
            "external_translation_hint": ext_tr_hint,
            "display_verified": bool(m.get("display_verified", False)),
            "active_pack_id": m.get("active_pack_id", ""),
            "active_pack_name": m.get("active_pack_name", ""),
            "launch_args": str(m.get("launch_args") or ""),
            "backup_on_exit": m.get("backup_on_exit") if isinstance(m.get("backup_on_exit"), bool) else None,
            "play_status": m.get("play_status") or ("playing" if int(m.get("play_seconds") or 0) > 0 or int(m.get("launch_count") or 0) > 0 else "unplayed"),
        }

    def _is_running(self):
        try:
            from core.process_manager import GAME_PROCESSES
            return GAME_PROCESSES.is_running(self.id)
        except Exception:
            return False


def find_project_by_dir(game_dir):
    norm = canonical_path(game_dir)
    for record in iter_project_records(PROJECTS_DIR):
        if norm in record.paths:
            return Project(record.id)
    return None


def find_project_by_fingerprint(fingerprint, exclude_dir=""):
    if not fingerprint:
        return None
    ex_norm = os.path.abspath(exclude_dir).lower() if exclude_dir else ""
    for p in list_project_objects():
        m = p.meta
        g = (m.get("game_dir") or "").strip()
        if ex_norm and g and os.path.abspath(g).lower() == ex_norm:
            continue
        fp = m.get("fingerprint") or (compute_game_fingerprint(g, m.get("engine", "")) if g and os.path.isdir(g) else "")
        if fp and not m.get("fingerprint"):
            p.save_meta(fingerprint=fp)
        if fp == fingerprint:
            return p
    return None


def relocate_project(proj, new_game_dir, new_engine="", exe_path="", *, replace_active=False):
    """升级流水线保留旧版并自行添加新版，显式替换目录才释放旧安装。"""
    if replace_active:
        from .project_relocation import replace_active_installation
        replace_active_installation(proj, new_game_dir, new_engine, exe_path)
        return proj
    from core.identity import compute_content_signature_from_dir
    norm_dir = os.path.abspath(new_game_dir)
    eng = new_engine or proj.meta.get("engine", "renpy")
    fp = compute_game_fingerprint(norm_dir, eng) or proj.meta.get("fingerprint", "")
    csig = compute_content_signature_from_dir(norm_dir, eng)
    upd = {"game_dir": norm_dir, "engine": eng, "exe_path": os.path.abspath(exe_path) if exe_path else "", "fingerprint": fp, "hook_installed": False}
    if csig:
        upd["content_sig"] = csig
    proj.save_meta(**upd)
    return proj


def open_or_create_project(game_dir, engine_name, exe_path=""):
    from core.library.path_normalizer import normalize_game_root_dir
    norm_dir = normalize_game_root_dir(os.path.abspath(game_dir), engine_name)
    reject_reserved_installations(PROJECTS_DIR, {canonical_path(norm_dir)})
    existing = find_project_by_dir(norm_dir)
    if existing:
        proj = existing
    else:
        # 迁址后旧项目仍持有原 ID。缺少 meta.json 的目录也可能保留词库。
        base_id = make_project_id(norm_dir)
        pid = base_id
        suffix = 1
        while os.path.lexists(os.path.join(PROJECTS_DIR, pid)):
            suffix += 1
            pid = f"{base_id}_{suffix}"
        proj = Project(pid)
    from core.identity import compute_content_signature_from_dir
    now = int(time.time())
    fp = compute_game_fingerprint(norm_dir, engine_name)
    csig = compute_content_signature_from_dir(norm_dir, engine_name)
    if not os.path.exists(proj.meta_path):
        from core.library.import_hygiene import find_best_game_exe, resolve_meaningful_dir_name
        raw_base = resolve_meaningful_dir_name(norm_dir)
        parsed = parse_release_name(raw_base)
        canon = parsed.get("canonical_name") or raw_base
        aliases = [raw_base] if raw_base and raw_base != canon else []
        from core.library.game_inspector import detect_bundled_chinese, extract_local_chinese_title
        abs_exe = os.path.abspath(exe_path) if exe_path else find_best_game_exe(norm_dir, engine_name)
        init_ver = installation_version(norm_dir, engine_name, abs_exe, parsed)
        inst = {
            "id": _make_install_id(norm_dir),
            "game_dir": norm_dir,
            "exe_path": abs_exe,
            "engine": engine_name,
            "version": init_ver,
            "edition": parsed.get("edition") or "",
            "platform": parsed.get("platform") or "",
            "label": raw_base,
            "added_at": now,
        }
        inst["chinese_localization"] = detect_bundled_chinese(norm_dir, engine_name)
        from core.library.local_anchors import extract_local_game_anchors
        anchors = extract_local_game_anchors(norm_dir, engine_name)
        inst.update({k: anchors.get(k) for k in ("id_evidence", "internal_title", "developer")})
        init_rj = anchors.get("rj_code", "")
        init_steam_id = str(anchors.get("steam_app_id") or "").strip()
        init_dev = str(anchors.get("developer") or "").strip()
        internal_title = str(anchors.get("internal_title") or "").strip()
        if internal_title and internal_title not in aliases and internal_title != canon:
            aliases.append(internal_title)
        from .id_evidence import conflicts
        init_title_zh = "" if conflicts(anchors) else extract_local_chinese_title(norm_dir, engine_name)
        proj.save_meta(
            name=canon,
            title_zh=init_title_zh,
            title_zh_source="game_files" if init_title_zh else "",
            title_zh_kind="local" if init_title_zh else "",
            original_title=canon,
            internal_title=internal_title,
            developer=init_dev,
            aliases=aliases,
            rj_code=init_rj,
            steam_app_id=init_steam_id,
            installations=[inst],
            active_installation_id=inst["id"],
            game_dir=norm_dir,
            exe_path=abs_exe,
            engine=engine_name,
            fingerprint=fp,
            content_sig=csig,
            hook_installed=False,
            tags=[],
            note="",
            favorite=False,
            cover="",
            created_at=now,
            first_launched_at=0,
            last_launched_at=0,
            play_seconds=0,
            launch_count=0,
            translation_mode="auto",
            play_status="unplayed",
        )
    else:
        upd = {"game_dir": norm_dir, "engine": engine_name}
        if exe_path:
            upd["exe_path"] = os.path.abspath(exe_path)
        elif not proj.meta.get("exe_path"):
            from core.library.import_hygiene import find_best_game_exe
            found_exe = find_best_game_exe(norm_dir, engine_name)
            if found_exe:
                upd["exe_path"] = found_exe
        if fp:
            upd["fingerprint"] = fp
        if csig:
            upd["content_sig"] = csig
        if not proj.meta.get("created_at"):
            upd["created_at"] = int(proj.meta.get("updated_at") or now)
        proj.save_meta(**upd)
    return proj


def list_project_objects(*, project_ids=None, records=None):
    projects = []
    for record in records if records is not None else iter_project_records(PROJECTS_DIR):
        if project_ids is not None and record.id not in project_ids:
            continue
        try:
            projects.append(Project(record.id))
        except ProjectConflict:
            continue  # 项目在枚举后才被移出。
    return projects


def list_projects(*, project_ids=None):
    from .cover_storage import is_auto_icon, remember_shared_icons
    records = list(iter_project_records(PROJECTS_DIR))
    if any(is_auto_icon(r.meta) and (project_ids is None or r.id in project_ids) for r in records):
        remember_shared_icons(records)
    projects = list_project_objects(project_ids=project_ids, records=records)
    out = [project.stats() for project in projects]
    out.sort(key=lambda x: max(x.get("last_launched_at", 0), x.get("updated_at", 0), x.get("created_at", 0)), reverse=True)
    from .work_groups import annotate_grouped_projects
    return annotate_grouped_projects(out, PROJECTS_DIR, records)
