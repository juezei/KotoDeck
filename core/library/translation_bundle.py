"""Cloud translation bundle serialization, validation and merging."""
import json
import time
import zipfile

from core.common import load_json, save_json

TRANSLATION_BUNDLE_NAME = "translation_bundle.zip"


def _pack_translation_bundle(proj):
    """将单个游戏的翻译资产（缓存/角色表/术语表/元数据子集）打包为内存 ZIP。"""
    import io
    cache = proj.load_cache()
    glossary = load_json(proj.glossary_path, [])
    terms = load_json(proj.terms_path, {})
    meta_sync = {
        k: proj.meta.get(k)
        for k in ("name", "engine", "tags", "notes", "fingerprint", "custom_prompt")
        if proj.meta.get(k) not in (None, "", [])
    }
    manifest = {
        "project_id": proj.id,
        "game_name": proj.meta.get("name", proj.id),
        "engine": proj.meta.get("engine", "unknown"),
        "updated_at": int(time.time()),
        "cache_count": len(cache),
        "glossary_count": len(glossary) if isinstance(glossary, list) else 0,
        "terms_count": len(terms) if isinstance(terms, dict) else 0,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("translation_cache.json", json.dumps(cache, ensure_ascii=False, indent=2))
        zf.writestr("glossary.json", json.dumps(glossary, ensure_ascii=False, indent=2))
        zf.writestr("terms.json", json.dumps(terms, ensure_ascii=False, indent=2))
        zf.writestr("meta_sync.json", json.dumps(meta_sync, ensure_ascii=False, indent=2))
    return buf.getvalue(), manifest


def _apply_translation_bundle(proj, raw_bytes, prefer="merge"):
    """将云端翻译包合并到本地项目（prefer='merge' 本地非空优先，'remote' 云端覆盖）。"""
    import io
    stats = {"cache_added": 0, "cache_updated": 0, "glossary_added": 0, "terms_added": 0}
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        if "translation_cache.json" in names:
            remote_cache = json.loads(zf.read("translation_cache.json").decode("utf-8"))
            if isinstance(remote_cache, dict):
                local_cache = proj.load_cache()
                changed = False
                for k, v in remote_cache.items():
                    if not isinstance(v, str) or not v.strip():
                        continue
                    if k not in local_cache or not (local_cache.get(k) or "").strip():
                        local_cache[k] = v
                        stats["cache_added"] += 1
                        changed = True
                    elif prefer == "remote" and local_cache[k] != v:
                        local_cache[k] = v
                        stats["cache_updated"] += 1
                        changed = True
                if changed:
                    proj.save_cache(local_cache)

        if "glossary.json" in names:
            rg = json.loads(zf.read("glossary.json").decode("utf-8"))
            if isinstance(rg, list):
                lg = load_json(proj.glossary_path, [])
                by_key = {(c.get("var") or c.get("name")): c for c in lg if isinstance(c, dict)}
                changed = False
                for c in rg:
                    if not isinstance(c, dict):
                        continue
                    key = c.get("var") or c.get("name")
                    if not key:
                        continue
                    if key not in by_key:
                        lg.append(c)
                        by_key[key] = c
                        stats["glossary_added"] += 1
                        changed = True
                    else:
                        cur = by_key[key]
                        for fld in ("zh", "style", "relations", "note"):
                            if c.get(fld) and (prefer == "remote" or not cur.get(fld)):
                                cur[fld] = c[fld]
                                changed = True
                if changed:
                    save_json(proj.glossary_path, lg)

        if "terms.json" in names:
            rt = json.loads(zf.read("terms.json").decode("utf-8"))
            if isinstance(rt, dict):
                lt = load_json(proj.terms_path, {})
                changed = False
                for k, v in rt.items():
                    if v and (k not in lt or prefer == "remote"):
                        if k not in lt:
                            stats["terms_added"] += 1
                        lt[k] = v
                        changed = True
                if changed:
                    save_json(proj.terms_path, lt)

        if "meta_sync.json" in names:
            rm = json.loads(zf.read("meta_sync.json").decode("utf-8"))
            if isinstance(rm, dict):
                upd = {}
                if rm.get("notes") and not proj.meta.get("notes"):
                    upd["notes"] = rm["notes"]
                if rm.get("tags") and not proj.meta.get("tags"):
                    upd["tags"] = rm["tags"]
                if rm.get("custom_prompt") and not proj.meta.get("custom_prompt"):
                    upd["custom_prompt"] = rm["custom_prompt"]
                if upd:
                    proj.save_meta(**upd)
    return stats
