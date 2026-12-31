"""Serialized access to a project's global and context-specific cache."""
from contextlib import contextmanager
import os
import threading

from .translation_sources import ignores_mtool

_CACHE_LOCKS = {}
_CACHE_LOCKS_GUARD = threading.Lock()


def get_cache_lock(project_id):
    project_id = os.path.normcase(project_id)
    with _CACHE_LOCKS_GUARD:
        lk = _CACHE_LOCKS.get(project_id)
        if lk is None:
            lk = threading.RLock()
            _CACHE_LOCKS[project_id] = lk
        return lk


class ProjectCache:
    @contextmanager
    def write_scope(self):
        with get_cache_lock(self.id):
            self.assert_active()
            yield

    def load_cache(self, exclude_sources=None, *, include_inactive=False):
        with get_cache_lock(self.id):
            cache = self.cache_store.load_dict(exclude_sources=exclude_sources)
            if not include_inactive and ignores_mtool(self.meta):
                for key in self.cache_store.mtool_keys():
                    cache.pop(key, None)
            return cache

    def load_archival_cache(self):
        return self.load_cache(include_inactive=True)

    def get_cached(self, src):
        with get_cache_lock(self.id):
            if ignores_mtool(self.meta):
                return self.get_cached_many([src]).get(src)
            return self.cache_store.get(src)

    def get_live_ocr_cache_entry(self, src):
        with get_cache_lock(self.id):
            return self.cache_store.get_live_ocr_entry(src)

    def get_cached_many(self, sources):
        with get_cache_lock(self.id):
            if ignores_mtool(self.meta):
                return {src: dst for src, (dst, origin, locked) in self.cache_store.translation_rows(sources).items()
                        if origin != 'mtool' or locked}
            return self.cache_store.get_many(sources)

    def count_cache(self):
        with get_cache_lock(self.id):
            return self.cache_store.count_entries()

    def count_cached_sources(self, sources):
        with get_cache_lock(self.id):
            if ignores_mtool(self.meta):
                return len(self.get_nonempty_cached_keys(sources))
            return self.cache_store.count_existing(sources)


    def get_nonempty_cached_keys(self, sources=None):
        with get_cache_lock(self.id):
            keys = self.cache_store.get_nonempty_keys(sources=sources)
            if ignores_mtool(self.meta):
                keys.difference_update(self.cache_store.mtool_keys())
            return keys

    def find_cached_dst_matches(self, query_text: str):
        with get_cache_lock(self.id):
            keys = self.cache_store.find_dst_matches(query_text)
            if ignores_mtool(self.meta):
                keys.difference_update(self.cache_store.mtool_keys())
            return keys

    def get_cached_entries_page(self, sources):
        with get_cache_lock(self.id):
            if ignores_mtool(self.meta):
                return {src: (dst, locked) for src, (dst, origin, locked) in self.cache_store.translation_rows(sources).items()
                        if origin != 'mtool' or locked}
            return self.cache_store.get_entries_page(sources)

    def get_context_entries_by_hashes(self, context_hashes):
        with get_cache_lock(self.id):
            return self.cache_store.get_context_by_hashes(context_hashes)
    def save_cache(self, cache):
        with get_cache_lock(self.id):
            if ignores_mtool(self.meta):
                inactive = self.cache_store.get_many(self.cache_store.mtool_keys())
                cache = inactive | cache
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
            meta = self.meta
            if ignores_mtool(meta):
                exclude_sources = tuple(exclude_sources or ()) + ('mtool',)
            return self.cache_store.resolve_translation(
                src, speaker=speaker, scene_id=scene_id,
                prev_src=prev_src, next_src=next_src,
                engine=engine or meta.get("engine", ""),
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
