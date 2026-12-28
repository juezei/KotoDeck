"""C1 批量元数据刮削辅助：查询词清洗、无损字段补丁计算与候选相关性重排。"""
import re

from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.metadata_selection import collect_external_ids
from core.library.name_parser import parse_release_name
from core.library.project_cache import get_cache_lock

_SCRAPE_BRACKET_NOISE_RE = re.compile(
    r"[\[(（【][^\]\)）】]*(?:dl|汉化|漢化|中文|官中|机翻|精翻|无修|無修|步兵|修正|魔改|整合|完整版|正式版|体験版|体验版|pc|win|steam|patch|ver\.?\d|v\d)[^\]\)）】]*[\])）】]",
    re.I,
)


_ENGINE_PREFIX_RE = re.compile(
    r"^(?:renpy\d*|rpgm(?:v|z|vx|xp)?|rpgmv|rpgmz|rpgvx|rpgxp|rgss\d*|tyrano|"
    r"unity(?:[-_\s]+(?:mono|il2cpp))?|godot\d*|wolf|kirikiri|krkr|nscripter|onscripter)"
    r"(?:[-_\s]+)",
    re.I,
)


def strip_engine_query_prefix(text: str) -> str:
    """剥离测试/归档目录常见的引擎前缀（如 kirikiri-true-remembrance → true remembrance）。"""
    s = str(text or "").strip()
    if not s:
        return ""
    cleaned = _ENGINE_PREFIX_RE.sub("", s, count=1).strip(" -_")
    return cleaned or s


def _clean_scrape_query(meta: dict) -> tuple[str, str]:
    gdir = str(meta.get("game_dir") or "").strip()
    raw_q = ""
    for k in ("internal_title", "original_title", "name", "title_zh"):
        v = str(meta.get(k) or "").strip()
        if v and not is_polluted_dir_title(v, gdir):
            raw_q = v
            break
    rj = (meta.get("rj_code") or "").strip().upper()
    parsed = parse_release_name(raw_q) if raw_q else {}
    if not rj and parsed.get("rj_code"):
        rj = str(parsed["rj_code"]).upper()
    clean_q = strip_engine_query_prefix((parsed.get("canonical_name") or raw_q).strip())
    stripped = re.sub(r"\s+", " ", _SCRAPE_BRACKET_NOISE_RE.sub(" ", clean_q)).strip()
    if raw_q and raw_q == meta.get("internal_title"):
        return raw_q, rj
    return (stripped or clean_q or raw_q), rj


def query_variants(meta):
    primary, _ = _clean_scrape_query(meta)
    folder, _ = _clean_scrape_query({**meta, 'internal_title': ''})
    cleaned = parse_release_name(primary).get('canonical_name') or ''
    return list(dict.fromkeys(filter(None, [primary, cleaned, folder])))[:3]


def has_display_title(meta: dict) -> bool:
    title = str(meta.get("title_zh") or "").strip()
    return meta.get("title_zh_kind") == "manual" or bool(
        title and not is_polluted_dir_title(title, str(meta.get("game_dir") or ""))
    )


def save_missing_display_title(proj, title: str, *, source: str, kind: str) -> bool:
    with get_cache_lock(proj.id):
        meta = proj.meta
        if has_display_title(meta) or not is_real_chinese_title(title) or is_polluted_dir_title(
            title, str(meta.get("game_dir") or "")
        ):
            return False
        proj.save_meta(title_zh=title, title_zh_source=source, title_zh_kind=kind, title_zh_evidence=[])
        return True


def apply_safe_meta_patch(proj, candidate: dict, **options) -> tuple[dict, dict]:
    with get_cache_lock(proj.id):
        before = proj.meta
        patch = compute_safe_meta_patch(proj, candidate, **options)
        if patch["meta_updates"]:
            proj.save_meta(**patch["meta_updates"])
        return patch, before


def compute_safe_meta_patch(
    proj,
    candidate: dict,
    *,
    apply_cover: bool = True,
    allow_upgrade_local: bool = False,
    confirmed: bool = False,
) -> dict:
    """仅补全缺失字段，绝不覆盖用户已手工填写的非空字段；默认不覆盖本地已有封面（权威库自动升级时可显式开启）。"""
    m = proj.meta
    from .id_evidence import conflicts, pending_sites
    if not confirmed and pending_sites(m).intersection(collect_external_ids([candidate])):
        from .scrape_matcher import evaluate_candidate_rows
        _, accepted = evaluate_candidate_rows(m, [candidate])
        if not accepted:
            return {"meta_updates": {}, "cover_url": ""}
    if conflicts(m) and not confirmed:
        return {"meta_updates": {}, "cover_url": ""}
    gdir = str(m.get("game_dir") or "").strip()
    upd: dict = {}
    cand_zh = str(candidate.get("title_zh") or "").strip()
    if not has_display_title(m) and is_real_chinese_title(cand_zh) and not is_polluted_dir_title(cand_zh, gdir):
        upd["title_zh"] = cand_zh
        upd["title_zh_source"] = str(candidate.get("title_zh_source") or candidate.get("source") or "")
        upd["title_zh_kind"] = str(candidate.get("title_zh_kind") or ("manual" if confirmed else ""))
        upd["title_zh_evidence"] = candidate.get("title_zh_evidence") or []
    if not (m.get("original_title") or "").strip() and (candidate.get("original_title") or "").strip():
        upd["original_title"] = str(candidate["original_title"]).strip()
    if not (m.get("developer") or "").strip() and (candidate.get("developer") or "").strip():
        upd["developer"] = str(candidate["developer"]).strip()
    # 在项目锁内重新检查预览后出现的冲突，保留其他来源及历史扩展字段。
    if collect_external_ids([candidate]):
        ids = collect_external_ids([m, candidate])
        for site in pending_sites(m) - collect_external_ids([candidate]).keys():
            ids.pop(site, None)
        current = m.get("external_ids") if isinstance(m.get("external_ids"), dict) else {}
        merged = current | ids
        if merged != current:
            upd["external_ids"] = merged
        for key, source in (("rj_code", "dlsite"), ("steam_app_id", "steam")):
            if source in ids and not str(m.get(key) or "").strip():
                upd[key] = ids[source]

    existing_aliases = list(m.get("aliases") or [])
    new_aliases = list(existing_aliases)
    added_alias = False
    for al in candidate.get("aliases") or []:
        s = str(al or "").strip()
        if s and s not in new_aliases:
            new_aliases.append(s)
            added_alias = True
    if added_alias:
        upd["aliases"] = new_aliases

    cover_url = ""
    has_cov = bool(proj.cover_path())
    is_manual_cover = has_cov and str(m.get("cover_source") or "").strip().lower() == "manual"
    is_local_cover = (
        has_cov and not is_manual_cover and not bool(m.get("cover_is_icon", False))
        and not str(m.get("cover_url_remote") or "").strip()
    )
    need_better_cover = (not is_manual_cover) and (
        not has_cov or bool(m.get("cover_is_icon", False)) or (allow_upgrade_local and is_local_cover)
    )
    if apply_cover and need_better_cover and (candidate.get("cover_url") or "").strip():
        cover_url = str(candidate["cover_url"]).strip()

    return {"meta_updates": upd, "cover_url": cover_url}


def rank_metadata_results_for_project(meta: dict, results: list[dict]) -> list[dict]:
    """手选保留全部候选与原始字段，只有核验通过的行标为同一作品。"""
    from core.library.scrape_matcher import evaluate_candidate_rows

    target = meta if isinstance(meta, dict) else {}
    rows, _ = evaluate_candidate_rows(target, results or [], has_rj=bool(target.get("rj_code")))
    return [
        {**row["raw"], "relation": row["relation"], "match_score": row["score"], "reasons": row["reasons"]}
        for row in rows
    ]
