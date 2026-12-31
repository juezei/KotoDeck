"""Thread-safe staging and persistence of per-job translations."""
import os

from core.common import load_json, save_json
from core.library.quality_files import read_quality_map
from .name_locks import name_conflicts_path
from .translation_scope import checked_scope, failed_map, protected_sources


class TranslationCacheMixin:
    def save_outcome(self):
        with self.lock, self.proj.write_scope(), checked_scope(self.proj, self.cfg):
            try:
                self._persist_locked()
            except Exception as exc:
                # A cache/sidecar write can fail independently of the failed-items file.
                self._mark_failed(self._dirty, exc)
                self._merge_outcome()
                raise
            self._merge_outcome()

    def _mark_failed(self, sources, exc):
        for src in sorted(sources):
            self.failed.setdefault(src, f'worker_error: {type(exc).__name__}: {exc}')

    def record_worker_failure(self, sources, exc):
        targets = {src for src in sources if src}
        with self.lock, checked_scope(self.proj, self.cfg):
            if self.cfg.get('runtime_installation'):
                targets.difference_update(protected_sources(self.proj, targets))
            self._mark_failed(targets.difference(self.completed), exc)

    def pending_for_dispatch(self, items):
        with checked_scope(self.proj, self.cfg):
            if self.stopped:
                return []
            if not self.cfg.get('runtime_installation'):
                return items
            targets = {item['src'] for item in items}
            targets.difference_update(protected_sources(self.proj, targets))
            if self.cfg.get('_retry_failed_only'):
                targets.intersection_update(failed_map(self.proj))
            return [item for item in items if item['src'] in targets]

    def _merge_outcome(self):
        attempted = self.completed.union(self.failed)
        if not attempted and not self.google_used:
            return
        originals = [load_json(path, {}) for path in (self.proj.failed_path, name_conflicts_path(self.proj))]
        if any(not isinstance(data, dict) for data in originals):
            raise ValueError('失败清单或人名冲突清单格式无效，已保留原文件')
        old_failures, old_names = originals
        failures = {src: reason for src, reason in old_failures.items()
                    if src not in attempted}
        failures.update(self.failed)
        path = name_conflicts_path(self.proj)
        old = old_names.get('conflicts')
        conflicts = []
        if isinstance(old, list):
            conflicts = [row for row in old if isinstance(row, dict) and row.get('src') not in attempted]
        conflicts.extend(self.name_conflicts)
        if failures:
            save_json(self.proj.failed_path, failures)
        elif os.path.exists(self.proj.failed_path):
            os.remove(self.proj.failed_path)
        if '_failed_sources' in self.cfg:
            self.cfg['_failed_sources'].extend(self.failed)
        if conflicts:
            save_json(path, {'conflicts': conflicts})
        elif os.path.exists(path):
            os.remove(path)
        if self.google_used:
            save_json(self.proj.google_path, read_quality_map(self.proj.google_path) | self.google_used)

    def get(self, src):
        with self.lock:
            return self.cache.get(src)

    def get_context_ref(self, src):
        """获取上下文参考译文：保留旧人名重译且不沿用旧文风时，绝不引用旧机翻正文。"""
        with self.lock:
            if getattr(self, "preserve_names_retranslate", False) and not getattr(self, "keep_old_style", False):
                if src not in self.polished_set:
                    return ""
            return self.cache.get(src) or ""

    def is_done(self, src):
        with self.lock:
            if self.polish_all or getattr(self, "preserve_names_retranslate", False):
                return src in self.polished_set
            return src in self.cache

    def commit(self, mapping, source="llm", ctx_items=None):
        with self.lock, checked_scope(self.proj, self.cfg):
            if self.cfg.get('runtime_installation'):
                existing = protected_sources(self.proj, mapping)
                mapping = {src: dst for src, dst in mapping.items() if src not in existing}
            if not mapping:
                return {}
            self.cache.update(mapping)
            self._dirty.update({k: (v, source) for k, v in mapping.items()})
            if ctx_items:
                for ci in ctx_items:
                    if ci['src'] not in mapping:
                        continue
                    row = dict(ci)
                    row.setdefault("source", source)
                    row.setdefault("status", "auto")
                    self._dirty_ctx.append(row)
            if self.polish_all or getattr(self, "preserve_names_retranslate", False):
                self.polished_set.update(mapping.keys())
            self.unsaved += len(mapping)
            if self.cfg.get("runtime_installation") or self.unsaved >= self.cfg.get("save_every", 50):
                self._flush_locked()
            return mapping

    def _flush_locked(self):
        with checked_scope(self.proj, self.cfg):
            self._persist_locked()

    def _persist_locked(self):
        if self._dirty:
            by_src = {}
            for k, (v, src_t) in self._dirty.items():
                by_src.setdefault(src_t, {})[k] = v
            for src_t, mp in by_src.items():
                self.proj.update_cache(mp, source=src_t, status="auto", respect_locked=True, return_dict=False)
                self.translated += len(mp)
                if '_attempt' in self.cfg:
                    self.cfg['_attempt']['translated'] = self.translated
                self.completed.update(mp)
                if src_t == 'google':
                    self.google_used.update(mp)
                for src in mp:
                    self.failed.pop(src, None)
                    del self._dirty[src]
                if callback := self.cfg.get('_checkpoint_sources'):
                    callback(mp)
        if self._dirty_ctx:
            self.proj.update_context_cache(self._dirty_ctx, respect_locked=True)
            self._dirty_ctx.clear()
        if self.polish_all or getattr(self, "preserve_names_retranslate", False):
            save_json(self.polished_path, sorted(self.polished_set))
        self.unsaved = 0

    def save(self):
        with self.lock:
            self._flush_locked()
