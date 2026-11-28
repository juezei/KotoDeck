"""多游戏项目管理：每个游戏拥有独立目录 projects/<project_id>/，词库跨版本复用。"""
import hashlib
import os
import re
import time

from core.common import PROJECTS_DIR, load_json, save_json, unique_source_texts


def make_project_id(game_dir):
    norm = os.path.abspath(game_dir)
    base = os.path.basename(norm.rstrip("\\/")) or "game"
    slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", base).strip("_")[:32] or "game"
    h = hashlib.sha1(norm.lower().encode("utf-8")).hexdigest()[:6]
    return f"{slug}_{h}"


class Project:
    def __init__(self, project_id):
        self.id = project_id
        self.dir = os.path.join(PROJECTS_DIR, project_id)
        os.makedirs(self.dir, exist_ok=True)
        self.meta_path = os.path.join(self.dir, "meta.json")
        self.contexts_path = os.path.join(self.dir, "dialogue_contexts.json")
        self.ui_path = os.path.join(self.dir, "ui_texts.json")
        self.glossary_path = os.path.join(self.dir, "glossary.json")
        self.terms_path = os.path.join(self.dir, "terms.json")
        self.cache_path = os.path.join(self.dir, "translation_cache.json")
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

    def load_cache(self):
        return load_json(self.cache_path, {})

    def save_cache(self, cache):
        save_json(self.cache_path, cache)

    def stats(self):
        m = self.meta
        cache = self.load_cache()
        dc = load_json(self.contexts_path, {"scenes": []})
        ui = load_json(self.ui_path, {"items": []})
        srcs = unique_source_texts(dc, ui)
        covered = sum(1 for s in srcs if s in cache)
        return {
            "id": self.id,
            "name": m.get("name", self.id),
            "game_dir": m.get("game_dir", ""),
            "engine": m.get("engine", "unknown"),
            "hook_installed": m.get("hook_installed", False),
            "total_unique": len(srcs),
            "translated": covered,
            "missing": len(srcs) - covered,
            "cache_size": len(cache),
            "coverage_pct": round(covered / len(srcs) * 100, 2) if srcs else 0.0,
            "scenes": len(dc.get("scenes", [])),
            "ui_items": len(ui.get("items", [])),
            "failed": len(load_json(self.failed_path, {})),
            "google_fallback": len(load_json(self.google_path, {})),
        }


def open_or_create_project(game_dir, engine_name):
    pid = make_project_id(game_dir)
    proj = Project(pid)
    if not os.path.exists(proj.meta_path):
        proj.save_meta(
            name=os.path.basename(os.path.abspath(game_dir).rstrip("\\/")),
            game_dir=os.path.abspath(game_dir),
            engine=engine_name,
            hook_installed=False,
        )
    else:
        proj.save_meta(game_dir=os.path.abspath(game_dir), engine=engine_name)
    return proj


def list_projects():
    if not os.path.isdir(PROJECTS_DIR):
        return []
    out = []
    for name in sorted(os.listdir(PROJECTS_DIR)):
        p = Project(name)
        if os.path.exists(p.meta_path):
            out.append(p.stats())
    return out
