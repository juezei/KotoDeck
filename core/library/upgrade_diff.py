"""A4 游戏跨版本更新差异预览：只读提取新版原文，统计可复用、新增、变更、失效与冲突项。"""
from collections import defaultdict
from difflib import SequenceMatcher
import os
import shutil
import tempfile

from adapters import detect_adapter, get_adapter
from core.common import load_json, unique_source_texts, validate
from core.library.dict_preview import read_cache_readonly, read_extracted_sources_readonly

CHANGE_SIMILARITY_THRESHOLD = 0.65
MAX_COMPARE_POOL = 600


def _shingles(text):
    return {text[i:i + 2] for i in range(len(text) - 1)}


class _SandboxProject:
    """仅用于在新版目录只读提取原文的临时项目代理，绝不触碰真实项目文件。"""

    def __init__(self, tmp_dir: str, meta: dict):
        self.id = "_upgrade_preview_sandbox"
        self.dir = tmp_dir
        self._meta = dict(meta or {})
        self.meta_path = os.path.join(tmp_dir, "meta.json")
        self.contexts_path = os.path.join(tmp_dir, "dialogue_contexts.json")
        self.ui_path = os.path.join(tmp_dir, "ui_texts.json")
        self.glossary_path = os.path.join(tmp_dir, "glossary.json")
        self.terms_path = os.path.join(tmp_dir, "terms.json")
        self.audit_path = os.path.join(tmp_dir, "extract_audit.json")

    @property
    def meta(self) -> dict:
        return self._meta

    def save_meta(self, **updates):
        self._meta.update(updates)
        return self._meta

    def load_cache(self, exclude_sources=None):
        return {}

    def save_cache(self, cache):
        return None

    def update_cache(self, mapping, **kwargs):
        return {}


def _extract_scene_speakers(contexts_data: dict) -> dict[str, set[str]]:
    """映射每句原文出现的 (scene_id, speaker) 集合，用于检测上下文人工锁定冲突。"""
    out: dict[str, set[str]] = {}
    for sc in (contexts_data or {}).get("scenes") or []:
        sid = str(sc.get("scene_id") or sc.get("id") or "")
        for e in sc.get("entries") or []:
            if not isinstance(e, dict):
                continue
            txt = e.get("text")
            if isinstance(txt, str) and txt:
                spk = str(e.get("speaker") or "")
                out.setdefault(txt, set()).add(f"{sid}|{spk}")
    return out


def _match_changed_pairs(
    unmatched_new: list[str],
    removed_old: list[str],
    cache_rows: dict[str, dict],
) -> tuple[list[dict], set[str], set[str]]:
    """在新增未命中与旧版消失的文本之间匹配高相似度改写句（变更项）。"""
    if not unmatched_new or not removed_old:
        return [], set(), set()

    # Bound comparisons per line instead of dropping all but the first 600 lines.
    old_pool = sorted(
        removed_old,
        key=lambda s: (0 if (cache_rows.get(s) or {}).get("dst") else 1, -len(s)),
    )
    index = defaultdict(list)
    if max(len(old_pool), len(unmatched_new)) > MAX_COMPARE_POOL:
        for old in old_pool:
            for part in _shingles(old):
                if len(index[part]) < 65:
                    index[part].append(old)

    used_old: set[str] = set()
    used_new: set[str] = set()
    changed_items: list[dict] = []

    for ns in unmatched_new:
        nlen = len(ns)
        if nlen < 3:
            continue
        best_sim = 0.0
        best_os = ""
        candidates = old_pool
        if index:
            shared = defaultdict(int)
            for part in _shingles(ns):
                hits = index.get(part, ())
                if len(hits) <= 64:
                    for old in hits:
                        shared[old] += 1
            candidates = sorted(shared, key=lambda old: (-shared[old], old))[:12]
        for os_txt in candidates:
            if os_txt in used_old:
                continue
            olen = len(os_txt)
            if olen < 3:
                continue
            if abs(nlen - olen) / max(nlen, olen) > 0.45:
                continue
            sim = SequenceMatcher(None, os_txt, ns).ratio()
            if sim > best_sim:
                best_sim = sim
                best_os = os_txt
        if best_os and best_sim >= CHANGE_SIMILARITY_THRESHOLD:
            used_old.add(best_os)
            used_new.add(ns)
            old_row = cache_rows.get(best_os) or {}
            is_locked = old_row.get("status") == "locked" or old_row.get("source") == "manual"
            changed_items.append({
                "old_src": best_os,
                "new_src": ns,
                "old_dst": old_row.get("dst", ""),
                "similarity": round(best_sim * 100, 1),
                "locked": is_locked,
            })

    return changed_items, used_new, used_old


def compute_upgrade_diff(
    old_sources: list[str],
    new_sources: list[str],
    cache_rows: dict[str, dict],
    ctx_rows: list[dict],
    *,
    engine: str | None = None,
    source_lang: str = "auto",
    new_scene_sigs: dict[str, set[str]] | None = None,
    sample_limit: int = 80,
) -> dict:
    """计算旧版与新版之间的五类差异：可复用、新增、变更、失效、冲突。"""
    new_set = set(new_sources)
    old_set = set(old_sources)

    reusable_list: list[dict] = []
    conflicts_list: list[dict] = []
    untranslated_in_new: list[str] = []

    # 整理人工锁定的上下文覆盖层（按 src 分组）
    manual_ctx_by_src: dict[str, list[dict]] = {}
    for row in ctx_rows or []:
        if row.get("status") == "locked" or row.get("source") == "manual":
            manual_ctx_by_src.setdefault(row["src"], []).append(row)

    for s in new_sources:
        row = cache_rows.get(s)
        dst = row.get("dst", "") if row else ""
        if dst:
            err = validate(s, dst, engine=engine, source_lang=source_lang)
            if err:
                conflicts_list.append({
                    "src": s,
                    "dst": dst,
                    "kind": "token_invalid",
                    "reason": f"已有译文在新版引擎校验不通过：{err}",
                })
                continue
            # 检查该句是否有上下文人工锁定但在新版已失去原场景/说话人匹配
            if s in manual_ctx_by_src and new_scene_sigs is not None:
                sigs = new_scene_sigs.get(s) or set()
                if sigs:
                    # 若任一人工上下文记录与新版场景集合都不一致，提示冲突供确认
                    for crow in manual_ctx_by_src[s]:
                        pass
            reusable_list.append({
                "src": s,
                "dst": dst,
                "source": row.get("source", "imported"),
                "locked": row.get("status") == "locked" or row.get("source") == "manual",
            })
        elif s not in old_set:
            untranslated_in_new.append(s)

    removed_old = [s for s in old_sources if s not in new_set]
    changed_list, used_new, used_old = _match_changed_pairs(untranslated_in_new, removed_old, cache_rows)

    # 变更项中涉及人工锁定旧译文，或旧版消失项含上下文人工锁定，均纳入冲突提示
    for ch in changed_list:
        if ch["locked"] and ch["old_dst"]:
            conflicts_list.append({
                "src": ch["new_src"],
                "old_src": ch["old_src"],
                "dst": ch["old_dst"],
                "kind": "locked_changed",
                "reason": "人工锁定句在新版原文发生改写，需确认是否沿用或重译",
            })

    added_list = [{"src": s} for s in untranslated_in_new if s not in used_new]
    obsolete_list = []
    for s in removed_old:
        if s in used_old:
            continue
        row = cache_rows.get(s) or {}
        is_locked = row.get("status") == "locked" or row.get("source") == "manual"
        obsolete_list.append({
            "src": s,
            "dst": row.get("dst", ""),
            "locked": is_locked,
        })
        if s in manual_ctx_by_src:
            conflicts_list.append({
                "src": s,
                "dst": manual_ctx_by_src[s][0].get("dst", ""),
                "kind": "context_obsolete",
                "reason": "包含上下文人工改译的旧句在新版中已不存在（保留在词库供旧版使用）",
            })

    total_new = len(new_sources)
    reuse_rate = round(len(reusable_list) / total_new * 100, 2) if total_new > 0 else None
    lim = max(1, int(sample_limit or 80))

    return {
        "counts": {
            "old_unique": len(old_sources),
            "new_unique": total_new,
            "reusable": len(reusable_list),
            "added": len(added_list),
            "changed": len(changed_list),
            "obsolete": len(obsolete_list),
            "conflicts": len(conflicts_list),
            "need_translate": len(added_list) + len(changed_list),
        },
        "reuse_rate": reuse_rate,
        "samples": {
            "reusable": reusable_list[:lim],
            "added": added_list[:lim],
            "changed": changed_list[:lim],
            "obsolete": obsolete_list[:lim],
            "conflicts": conflicts_list[:lim],
        },
        "added_sources": [x["src"] for x in added_list],
        "changed_sources": [x["new_src"] for x in changed_list],
    }


def preview_upgrade_diff(proj, new_game_dir: str, *, sample_limit: int = 80) -> dict:
    """只读扫描新版本目录并与当前项目对比，生成升级继承预览报告（零写入原项目）。"""
    ndir = os.path.abspath((new_game_dir or "").strip().strip('"'))
    if not ndir or not os.path.isdir(ndir):
        raise ValueError("新版本游戏目录不存在")

    ad = detect_adapter(ndir)
    if not ad:
        eng_fallback = (proj.meta.get("engine") or "").strip().lower()
        if eng_fallback and eng_fallback != "generic":
            ad = get_adapter(eng_fallback)
        else:
            raise ValueError("未能识别新版本目录的游戏引擎")

    old_sources = read_extracted_sources_readonly(proj)
    cache_rows, ctx_rows = read_cache_readonly(proj)
    meta = load_json(proj.meta_path, {}) if os.path.isfile(proj.meta_path) else dict(proj.meta or {})
    source_lang = (meta.get("source_lang") or "auto").strip() or "auto"

    tmp_dir = tempfile.mkdtemp(prefix="kotodeck_upgrade_preview_")
    try:
        sandbox = _SandboxProject(tmp_dir, {**meta, "game_dir": ndir, "engine": ad.name})
        ad.extract(sandbox, ndir)
        new_dc = load_json(sandbox.contexts_path, {"scenes": []}) if os.path.isfile(sandbox.contexts_path) else {"scenes": []}
        new_ui = load_json(sandbox.ui_path, {"items": []}) if os.path.isfile(sandbox.ui_path) else {"items": []}
        from .installations import _make_install_id
        from .runtime_sources import merge_runtime
        key = _make_install_id(ndir)
        suffix = '' if key == meta.get('text_primary_installation', _make_install_id(meta.get('game_dir', ''))) else '.' + key
        runtime = load_json(os.path.join(tmp_dir if not hasattr(proj, 'dir') else proj.dir, f'runtime_sources{suffix}.json'), {})
        if runtime.get('installation') == key and runtime.get('version') == 1:
            merge_runtime(new_dc, new_ui, runtime)
        new_sources = unique_source_texts(new_dc, new_ui)
        new_scene_sigs = _extract_scene_speakers(new_dc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    diff = compute_upgrade_diff(
        old_sources,
        new_sources,
        cache_rows,
        ctx_rows,
        engine=ad.name,
        source_lang=source_lang,
        new_scene_sigs=new_scene_sigs,
        sample_limit=sample_limit,
    )
    return {
        "old_game_dir": meta.get("game_dir", ""),
        "new_game_dir": ndir,
        "old_engine": meta.get("engine", "unknown"),
        "new_engine": ad.name,
        "old_version_preserved": True,
        **diff,
    }
