"""多游戏项目管理：每个游戏拥有独立目录 projects/<project_id>/，词库跨版本复用。"""
import hashlib
import os
import re
import secrets
import threading
import time

_CACHE_LOCKS = {}
_CACHE_LOCKS_GUARD = threading.Lock()


def get_cache_lock(project_id):
    with _CACHE_LOCKS_GUARD:
        lk = _CACHE_LOCKS.get(project_id)
        if lk is None:
            lk = threading.RLock()
            _CACHE_LOCKS[project_id] = lk
        return lk
from core.cache_store import CacheStore
from core.common import PROJECTS_DIR, load_json, save_json, unique_source_texts


def make_project_id(game_dir):
    norm = os.path.abspath(game_dir)
    base = os.path.basename(norm.rstrip("\\/")) or "game"
    slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", base).strip("_")[:32] or "game"
    h = hashlib.sha1(norm.lower().encode("utf-8")).hexdigest()[:6]
    return f"{slug}_{h}"


PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff-]{1,80}$")


def validate_project_id(project_id):
    """严格校验 project_id，阻止 ../、绝对路径、盘符与非法分隔符。"""
    if not isinstance(project_id, str):
        raise ValueError("无效的 project_id")
    pid = project_id.strip()
    if not pid or pid in (".", "..") or not PROJECT_ID_RE.fullmatch(pid):
        raise ValueError(f"非法的 project_id：{project_id!r}")
    root_real = os.path.realpath(PROJECTS_DIR)
    target_real = os.path.realpath(os.path.join(root_real, pid))
    try:
        if os.path.commonpath([root_real, target_real]) != root_real or target_real == root_real:
            raise ValueError(f"project_id 路径越界：{project_id!r}")
    except ValueError as e:
        raise ValueError(f"project_id 路径越界：{project_id!r}") from e
    return pid


class Project:
    def __init__(self, project_id):
        self.id = validate_project_id(project_id)
        self.dir = os.path.realpath(os.path.join(PROJECTS_DIR, self.id))
        os.makedirs(self.dir, exist_ok=True)
        self.meta_path = os.path.join(self.dir, "meta.json")
        self.contexts_path = os.path.join(self.dir, "dialogue_contexts.json")
        self.ui_path = os.path.join(self.dir, "ui_texts.json")
        self.glossary_path = os.path.join(self.dir, "glossary.json")
        self.terms_path = os.path.join(self.dir, "terms.json")
        self.rules_path = os.path.join(self.dir, "rules.json")
        self.cache_path = os.path.join(self.dir, "translation_cache.json")
        self.cache_db_path = os.path.join(self.dir, "cache.db")
        self.cache_store = CacheStore(self.cache_db_path, legacy_json_path=self.cache_path)
        self.failed_path = os.path.join(self.dir, "failed_items.json")
        self.google_path = os.path.join(self.dir, "google_fallback.json")
        self.qa_path = os.path.join(self.dir, "qa_report.json")
        self.audit_path = os.path.join(self.dir, "extract_audit.json")
        self.mtool_path = os.path.join(self.dir, "mtool_export.json")

    @property
    def meta(self):
        return load_json(self.meta_path, {})

    def save_meta(self, **updates):
        m = self.meta
        m.update(updates)
        m.setdefault("id", self.id)
        m["updated_at"] = int(time.time())
        save_json(self.meta_path, m)
        return m

    def load_cache(self, exclude_sources=None):
        with get_cache_lock(self.id):
            return self.cache_store.load_dict(exclude_sources=exclude_sources)

    def get_cached(self, src):
        with get_cache_lock(self.id):
            return self.cache_store.get(src)

    def get_cached_many(self, sources):
        with get_cache_lock(self.id):
            return self.cache_store.get_many(sources)

    def count_cache(self):
        with get_cache_lock(self.id):
            return self.cache_store.count_entries()

    def count_cached_sources(self, sources):
        with get_cache_lock(self.id):
            return self.cache_store.count_existing(sources)

    def ensure_runtime_token(self) -> str:
        """获取或生成当前游戏的独立 Runtime Token（与全局管理 API_TOKEN 隔离）。"""
        m = self.meta
        tok = (m.get("runtime_token") or "").strip()
        if not tok:
            tok = secrets.token_urlsafe(24)
            self.save_meta(runtime_token=tok)
        return tok

    def save_cache(self, cache):
        with get_cache_lock(self.id):
            self.cache_store.replace_all(cache)

    def update_cache(self, mapping, source="llm", status="auto", respect_locked=False, return_dict=True):
        if not mapping:
            return self.load_cache() if return_dict else {}
        with get_cache_lock(self.id):
            return self.cache_store.update_many(
                mapping,
                source=source,
                status=status,
                respect_locked=respect_locked,
                return_dict=return_dict,
            )

    def get_locked_keys(self):
        with get_cache_lock(self.id):
            return self.cache_store.get_locked_keys()

    def get_cache_meta(self):
        with get_cache_lock(self.id):
            return self.cache_store.get_meta_map()
    def resolve_cached(self, src, speaker="", scene_id="", prev_src="", next_src="", engine="", source_lang="", target_lang="zh-CN", exclude_sources=None):
        with get_cache_lock(self.id):
            return self.cache_store.resolve_translation(
                src, speaker=speaker, scene_id=scene_id,
                prev_src=prev_src, next_src=next_src,
                engine=engine or self.meta.get("engine", ""),
                source_lang=source_lang, target_lang=target_lang,
                exclude_sources=exclude_sources,
            )

    def update_context_cache(self, items, source="llm", status="auto", respect_locked=True):
        if not items:
            return 0
        eng = self.meta.get("engine", "")
        norm_items = []
        for it in items:
            if isinstance(it, dict):
                row = dict(it)
                if not row.get("engine") and eng:
                    row["engine"] = eng
                norm_items.append(row)
        with get_cache_lock(self.id):
            return self.cache_store.upsert_context_many(norm_items, source=source, status=status, respect_locked=respect_locked)
    def list_context_entries(self, src=None, limit=500):
        with get_cache_lock(self.id):
            return self.cache_store.list_context_entries(src=src, limit=limit)

    def delete_context_entry(self, context_hash):
        with get_cache_lock(self.id):
            return self.cache_store.delete_context_entry(context_hash)

    def cover_path(self):
        cov = self.meta.get("cover", "")
        if not cov:
            return ""
        p = os.path.join(self.dir, cov)
        return p if os.path.isfile(p) else ""

    def stats(self):
        m = self.meta
        cache_size = self.count_cache()
        dc = load_json(self.contexts_path, {"scenes": []})
        ui = load_json(self.ui_path, {"items": []})
        srcs = unique_source_texts(dc, ui)
        covered = self.count_cached_sources(srcs) if srcs else 0
        has_cov = bool(self.cover_path())
        upd = int(m.get("updated_at") or 0)
        created = int(m.get("created_at") or upd or 0)
        first_l = int(m.get("first_launched_at") or 0)
        last_l = int(m.get("last_launched_at") or 0)
        return {
            "id": self.id,
            "name": m.get("name", self.id),
            "game_dir": m.get("game_dir", ""),
            "exe_path": m.get("exe_path", ""),
            "engine": m.get("engine", "unknown"),
            "fingerprint": m.get("fingerprint", ""),
            "hook_installed": m.get("hook_installed", False),
            "total_unique": len(srcs),
            "translated": covered,
            "missing": len(srcs) - covered,
            "cache_size": cache_size,
            "context_cache_size": self.cache_store.context_count(),
            "coverage_pct": round(covered / len(srcs) * 100, 2) if srcs else 0.0,
            "scenes": len(dc.get("scenes", [])),
            "ui_items": len(ui.get("items", [])),
            "failed": len(load_json(self.failed_path, {})),
            "google_fallback": len(load_json(self.google_path, {})),
            "tags": m.get("tags") if isinstance(m.get("tags"), list) else [],
            "note": m.get("note", ""),
            "favorite": bool(m.get("favorite", False)),
            "has_cover": has_cov,
            "cover_url": f"/api/projects/{self.id}/cover?t={upd}" if has_cov else "",
            "created_at": created,
            "updated_at": upd,
            "first_launched_at": first_l,
            "last_launched_at": last_l,
            "play_seconds": int(m.get("play_seconds") or 0),
            "launch_count": int(m.get("launch_count") or 0),
            "running": self._is_running(),
            "translation_mode": m.get("translation_mode") or ("official_zh" if m.get("engine") == "generic" else "auto"),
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


def compute_game_fingerprint(game_dir, engine_name):
    """提取引擎内部唯一指纹（不受文件夹改名/版本号影响），委托至 core.identity.compute_hard_fingerprint。"""
    from core.identity import compute_hard_fingerprint
    return compute_hard_fingerprint(game_dir, engine_name)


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
    norm = os.path.abspath(game_dir).lower()
    for name in _iter_project_ids():
        p = Project(name)
        g = (p.meta.get("game_dir") or "").strip()
        if g and os.path.abspath(g).lower() == norm:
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
    """原地升级版本 / 更换游戏目录：保留全部词库、人设、术语、封面与标签，并刷新内容指纹。"""
    from core.identity import compute_content_signature_from_dir
    norm_dir = os.path.abspath(new_game_dir)
    eng = new_engine or proj.meta.get("engine", "renpy")
    fp = compute_game_fingerprint(norm_dir, eng) or proj.meta.get("fingerprint", "")
    csig = compute_content_signature_from_dir(norm_dir, eng)
    upd = {
        "game_dir": norm_dir,
        "engine": eng,
        "exe_path": os.path.abspath(exe_path) if exe_path else "",
        "fingerprint": fp,
        "hook_installed": False,
    }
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
    norm_dir = os.path.abspath(game_dir)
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
        proj.save_meta(
            name=os.path.basename(norm_dir.rstrip("\\/")),
            game_dir=norm_dir,
            exe_path=os.path.abspath(exe_path) if exe_path else "",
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
            translation_mode="official_zh" if engine_name == "generic" else "auto",
            play_status="unplayed",
        )
    else:
        upd = {"game_dir": os.path.abspath(game_dir), "engine": engine_name}
        if exe_path:
            upd["exe_path"] = os.path.abspath(exe_path)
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
