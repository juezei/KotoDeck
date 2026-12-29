"""Merge translation data between library projects."""
from core.common import load_json, save_json


def merge_project_data(target_proj, source_proj, overwrite=False):
    """将 source_proj 的词库缓存、固定术语表、角色人设卡无损合并到 target_proj。"""
    source_proj.assert_active()
    src_cache = source_proj.load_cache()
    with target_proj.write_scope():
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
