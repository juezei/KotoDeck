"""Thread-safe staging and persistence of per-job translations."""
from core.common import save_json


class TranslationCacheMixin:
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
        with self.lock:
            self.cache.update(mapping)
            self._dirty.update({k: (v, source) for k, v in mapping.items()})
            if ctx_items:
                for ci in ctx_items:
                    row = dict(ci)
                    row.setdefault("source", source)
                    row.setdefault("status", "auto")
                    self._dirty_ctx.append(row)
            if self.polish_all or getattr(self, "preserve_names_retranslate", False):
                self.polished_set.update(mapping.keys())
            self.translated += len(mapping)
            self.unsaved += len(mapping)
            for s in mapping:
                self.failed.pop(s, None)
            if self.unsaved >= self.cfg.get("save_every", 50):
                self._flush_locked()

    def _flush_locked(self):
        if self._dirty:
            by_src = {}
            for k, (v, src_t) in self._dirty.items():
                by_src.setdefault(src_t, {})[k] = v
            for src_t, mp in by_src.items():
                self.proj.update_cache(mp, source=src_t, status="auto", respect_locked=True)
            self._dirty.clear()
        if self._dirty_ctx:
            self.proj.update_context_cache(self._dirty_ctx, respect_locked=True)
            self._dirty_ctx.clear()
        if self.polish_all or getattr(self, "preserve_names_retranslate", False):
            save_json(self.polished_path, sorted(self.polished_set))
        self.unsaved = 0

    def save(self):
        with self.lock:
            self._flush_locked()
