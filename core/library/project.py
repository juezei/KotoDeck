"""多游戏项目管理：每个游戏拥有独立目录 projects/<project_id>/，词库跨版本复用。"""
import hashlib
import os
import re
import secrets
import time

from core.cache_store import CacheStore
from core.common import PROJECTS_DIR, load_json, save_json, unique_source_texts
from core.library import storage_migration as _sm
from core.library.chinese_detector import normalize_local_chinese_title
from core.library.name_parser import parse_release_name
from core.library.quality_files import read_quality_map
from .installations import EXTRACTION_PREFIX, ProjectInstallations, _make_install_id, compute_game_fingerprint
from .project_cache import ProjectCache, get_cache_lock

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
    def __init__(self, project_id, *, projects_dir=None):
        root = projects_dir or PROJECTS_DIR
        self.id = validate_project_id(project_id, projects_dir=root)
        self.dir = os.path.realpath(os.path.join(root, self.id))
        os.makedirs(self.dir, exist_ok=True)
        self.meta_path = os.path.join(self.dir, "meta.json")
        with get_cache_lock(self.id):
            _sm.recover_interrupted_journal(self.dir)
            _sm.migrate_project_meta_file(self.meta_path)
            self._preserve_unknown_snapshot()
        self._bind_extraction_files(self.meta)
        self.glossary_path = os.path.join(self.dir, "glossary.json")
        self.terms_path = os.path.join(self.dir, "terms.json")
        self.rules_path = os.path.join(self.dir, "rules.json")
        self.cache_path = os.path.join(self.dir, "translation_cache.json")
        self.cache_db_path = os.path.join(self.dir, "cache.db")
        self.cache_store = CacheStore(self.cache_db_path, legacy_json_path=self.cache_path)
        self.failed_path = os.path.join(self.dir, "failed_items.json")
        self.google_path = os.path.join(self.dir, "google_fallback.json")
        self.qa_path = os.path.join(self.dir, "qa_report.json")
        self.mtool_path = os.path.join(self.dir, "mtool_export.json")

    @property
    def meta(self):
        return load_json(self.meta_path, {})

    def save_meta(self, **updates):
        with get_cache_lock(self.id):
            _sm.migrate_project_meta_file(self.meta_path)
            m = self.meta
            _sm.check_json_schema_version(m, "meta.json", _sm.PROJECT_META_SCHEMA_VERSION)
            # 老项目切换安装前，先将无后缀的原文归给切换前的目录。
            prefix = EXTRACTION_PREFIX.get(m.get("engine"), "text")
            if prefix and m.get("game_dir") and "game_dir" in updates:
                m.setdefault(f"{prefix}_primary_installation", _make_install_id(m["game_dir"]))
            if prefix == 'text' and not m.get('text_primary_installation') and m.get('game_dir') and 'installations' in updates:
                m['text_primary_installation'] = _make_install_id(m['game_dir'])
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

    def cover_path(self):
        cov = self.meta.get("cover", "")
        if not cov:
            return ""
        p = os.path.join(self.dir, cov)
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
        has_cov = bool(cov_path)
        upd = int(m.get("updated_at") or 0)
        created = int(m.get("created_at") or upd or 0)
        first_l = int(m.get("first_launched_at") or 0)
        last_l = int(m.get("last_launched_at") or 0)
        from adapters import BY_NAME
        from core.library.game_inspector import disambiguate_installations
        from core.library.import_hygiene import detect_external_translation_hint
        insts = disambiguate_installations(self.get_installations(), m.get("engine", ""))
        active_inst_id = m.get("active_installation_id") or (insts[0]["id"] if insts else "")
        ext_tr_hint = detect_external_translation_hint(m.get("game_dir", ""), m.get("engine", ""))
        adapter = BY_NAME.get(m.get("engine"))
        caps = adapter.get_capabilities(m.get("game_dir")) if adapter else {}
        block_reason = caps.get("mount_block_reason", "")
        return {
            "id": self.id,
            "name": m.get("name", self.id),
            "title_zh": normalize_local_chinese_title(m.get("title_zh") or "")
            if m.get("title_zh_kind") == "local" else m.get("title_zh", ""),
            "title_zh_kind": m.get("title_zh_kind", ""),
            "title_zh_source": m.get("title_zh_source", ""),
            "title_zh_evidence": m.get("title_zh_evidence") or [],
            "search_title_zh": str(m.get("search_title_zh") or ""),
            "internal_title": m.get("internal_title", ""),
            "original_title": m.get("original_title", ""),
            "developer": m.get("developer", ""),
            "aliases": m.get("aliases") if isinstance(m.get("aliases"), list) else [],
            "rj_code": m.get("rj_code", ""),
            "steam_app_id": str(m.get("steam_app_id") or ""),
            "installations": insts,
            "active_installation_id": active_inst_id,
            "version_count": len(insts),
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
            "cover": os.path.basename(cov_path) if has_cov else "",
            "cover_is_icon": bool(m.get("cover_is_icon", False)) if has_cov else False,
            "cover_evidence": m.get("cover_evidence") or {},
            "cover_contain": bool(m.get("cover_contain")),
            "release_id": m.get("release_id", ""),
            "external_ids": m.get("external_ids") or {},
            "cover_source": (
                str(m.get("cover_source") or "").strip().lower()
                or ("icon" if m.get("cover_is_icon") else ("remote" if str(m.get("cover_url_remote") or "").strip() else "local"))
            ) if has_cov else "",
            "auth_cover_checked_at": float(m.get("auth_cover_checked_at") or 0.0),
            "has_cover": has_cov,
            "cover_url": f"/api/projects/{self.id}/cover?t={upd}" if has_cov else "",
            "created_at": created,
            "updated_at": upd,
            "first_launched_at": first_l,
            "last_launched_at": last_l,
            "play_seconds": int(m.get("play_seconds") or 0),
            "launch_count": int(m.get("launch_count") or 0),
            "running": self._is_running(),
            "translation_mode": m.get("translation_mode") or "auto",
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


def _norm_fp_token(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(s or "").lower())


def _iter_project_ids():
    if not os.path.isdir(PROJECTS_DIR):
        return
    for name in sorted(os.listdir(PROJECTS_DIR)):
        if name.startswith("_"):
            continue
        full = os.path.join(PROJECTS_DIR, name)
        if os.path.isdir(full) and os.path.isfile(os.path.join(full, "meta.json")):
            yield name


def find_project_by_dir(game_dir):
    norm = os.path.normcase(os.path.abspath(game_dir))
    for name in _iter_project_ids():
        p = Project(name)
        m = p.meta
        g = (m.get("game_dir") or "").strip()
        if g and os.path.normcase(os.path.abspath(g)) == norm:
            return p
        for inst in (m.get("installations") or []):
            ig = (inst.get("game_dir") or "").strip() if isinstance(inst, dict) else ""
            if ig and os.path.normcase(os.path.abspath(ig)) == norm:
                return p
    return None


def find_project_by_fingerprint(fingerprint, exclude_dir=""):
    if not fingerprint:
        return None
    ex_norm = os.path.abspath(exclude_dir).lower() if exclude_dir else ""
    for name in _iter_project_ids():
        p = Project(name)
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


def relocate_project(proj, new_game_dir, new_engine="", exe_path=""):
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


def merge_project_data(target_proj, source_proj, overwrite=False):
    """将 source_proj 的词库缓存、固定术语表、角色人设卡无损合并到 target_proj。"""
    src_cache = source_proj.load_cache()
    dst_cache = target_proj.load_cache()
    added_cache = 0
    for k, v in src_cache.items():
        if isinstance(v, str) and v and (overwrite or k not in dst_cache):
            dst_cache[k] = v
            added_cache += 1
    target_proj.save_cache(dst_cache)

    src_terms = load_json(source_proj.terms_path, {})
    dst_terms = load_json(target_proj.terms_path, {})
    added_terms = 0
    for k, v in src_terms.items():
        if overwrite or k not in dst_terms:
            dst_terms[k] = v
            added_terms += 1
    save_json(target_proj.terms_path, dst_terms)

    src_gloss = load_json(source_proj.glossary_path, [])
    dst_gloss = load_json(target_proj.glossary_path, [])
    by_key = {(c.get("var") or c.get("name") or "").lower(): i for i, c in enumerate(dst_gloss) if isinstance(c, dict)}
    added_gloss = 0
    for c in src_gloss:
        if not isinstance(c, dict):
            continue
        ck = (c.get("var") or c.get("name") or "").lower()
        if not ck:
            continue
        if ck in by_key:
            cur = dst_gloss[by_key[ck]]
            for f in ("zh", "style", "relations", "note"):
                if c.get(f) and (overwrite or not cur.get(f)):
                    cur[f] = c[f]
                    added_gloss += 1
        else:
            dst_gloss.append(c)
            by_key[ck] = len(dst_gloss) - 1
            added_gloss += 1
    save_json(target_proj.glossary_path, dst_gloss)
    return {"merged_cache": added_cache, "merged_terms": added_terms, "merged_glossary": added_gloss}


def open_or_create_project(game_dir, engine_name, exe_path=""):
    from core.library.path_normalizer import normalize_game_root_dir
    norm_dir = normalize_game_root_dir(os.path.abspath(game_dir), engine_name)
    existing = find_project_by_dir(norm_dir)
    if existing:
        proj = existing
    else:
        pid = make_project_id(norm_dir)
        proj = Project(pid)
        # 若该 ID 已被迁移到其他目录的老项目占用，则生成不冲突的新 ID
        if os.path.exists(proj.meta_path) and os.path.abspath(proj.meta.get("game_dir", "")).lower() != norm_dir.lower():
            pid = f"{pid}_{hashlib.sha1(f'{norm_dir}:{time.time()}'.encode()).hexdigest()[:4]}"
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
        from core.library.version_detector import detect_binary_game_version
        abs_exe = os.path.abspath(exe_path) if exe_path else find_best_game_exe(norm_dir, engine_name)
        bin_ver = detect_binary_game_version(norm_dir, engine_name, main_exe=abs_exe)
        parsed_ver = parsed.get("version") or ""
        if not parsed_ver:
            parent_base = os.path.basename(os.path.dirname(norm_dir))
            if parent_base:
                parsed_ver = parse_release_name(parent_base).get("version") or ""
        init_ver = bin_ver if (bin_ver and (not parsed_ver or bin_ver.startswith(parsed_ver + "."))) else (parsed_ver or bin_ver)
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
        zh_det = detect_bundled_chinese(norm_dir, engine_name)
        init_mode = "official_zh" if zh_det["has_chinese"] else "auto"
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
            translation_mode=init_mode,
            chinese_checked=True,
            chinese_detect_reason=zh_det["reason"],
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


def list_project_objects():
    return [Project(name) for name in _iter_project_ids()]


def list_projects():
    out = [Project(name).stats() for name in _iter_project_ids()]
    out.sort(key=lambda x: max(x.get("last_launched_at", 0), x.get("updated_at", 0), x.get("created_at", 0)), reverse=True)
    return out
