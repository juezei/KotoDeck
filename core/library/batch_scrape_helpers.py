"""C1 批量元数据刮削辅助：查询词清洗、无损字段补丁计算与候选相关性重排。"""
import re

from core.library.cover_storage import identity_snapshot
from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.cover_storage import cover_protected
from core.library.metadata_selection import collect_external_ids
from core.library.name_parser import parse_release_name, strip_channel_promo
from core.library.project_cache import get_cache_lock
from core.library.store_provenance import apply_candidate_sources, validate_store_ids
from core.library.title_candidates import (
    adoption_patch, merge_records, needs_machine_review, records_from_rows, title_is_protected, title_revision,
)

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
        v = strip_channel_promo(str(meta.get(k) or "").strip())
        if v and not is_polluted_dir_title(v, gdir):
            raw_q = v
            break
    rj = (meta.get("rj_code") or "").strip().upper()
    parsed = parse_release_name(raw_q) if raw_q else {}
    if not rj and parsed.get("rj_code"):
        rj = str(parsed["rj_code"]).upper()
    clean_q = strip_engine_query_prefix((parsed.get("canonical_name") or raw_q).strip())
    stripped = re.sub(r"\s+", " ", _SCRAPE_BRACKET_NOISE_RE.sub(" ", clean_q)).strip()
    if raw_q and raw_q == strip_channel_promo(str(meta.get("internal_title") or "").strip()):
        return raw_q, rj
    return (stripped or clean_q or raw_q), rj


def query_variants(meta):
    primary, _ = _clean_scrape_query(meta)
    folder, _ = _clean_scrape_query({**meta, 'internal_title': ''})
    cleaned = parse_release_name(primary).get('canonical_name') or ''
    return list(dict.fromkeys(filter(None, [primary, cleaned, folder])))[:3]


def has_display_title(meta: dict) -> bool:
    from .title_candidates import display_title
    title = display_title(meta).strip()
    return title_is_protected(meta) or bool(
        title and not is_polluted_dir_title(title, str(meta.get("game_dir") or ""))
    )


def save_missing_display_title(proj, title: str, *, source: str, kind: str, searched_meta=None) -> bool:
    title = strip_channel_promo(title or '')
    with get_cache_lock(proj.id):
        meta = proj.meta
        if searched_meta is not None and (identity_snapshot(meta) != identity_snapshot(searched_meta)
                                          or title_revision(meta) != title_revision(searched_meta)):
            return False
        if kind != "local" or has_display_title(meta) or needs_machine_review(meta) or not is_real_chinese_title(title) or is_polluted_dir_title(
            title, str(meta.get("game_dir") or "")
        ):
            return False
        proj.save_meta(title_zh=title, title_zh_source=source, title_zh_kind=kind, title_zh_evidence=[])
        return True


def apply_safe_meta_patch(proj, candidate: dict, *, searched_meta=None, catalog=None, **options) -> tuple[dict, dict]:
    with get_cache_lock(proj.id):
        before = proj.meta
        if searched_meta is not None and identity_snapshot(before) != identity_snapshot(searched_meta):
            raise ValueError("查询期间作品或发行版已变化，请重新搜索")
        revision = title_revision(before)
        allow_title = (searched_meta is None or revision == title_revision(searched_meta)) and candidate.get(
            "title_revision", revision) == revision
        patch = compute_safe_meta_patch(proj, candidate, allow_title=allow_title, **options)
        if searched_meta is not None and before.get("cover_revision") != searched_meta.get("cover_revision"):
            patch["cover_url"] = ""
        if catalog is not None:
            catalog.check_project_ids(before | patch["meta_updates"])
        if patch["meta_updates"]:
            saved = proj.save_meta(**patch["meta_updates"])
            for key in ("release_id", "release_links", "id_sources"):
                if saved.get(key) != before.get(key):
                    patch["meta_updates"][key] = saved.get(key)
            if "title_zh" in patch["meta_updates"]:
                patch["meta_updates"]["title_zh_revision"] = saved["title_zh_revision"]
        return patch, before


def compute_safe_meta_patch(
    proj,
    candidate: dict,
    *,
    apply_cover: bool = True,
    allow_upgrade_local: bool = False,
    confirmed: bool = False,
    allow_title: bool = True,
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
    related = {**candidate, "relation": candidate.get("relation") or ("same" if not confirmed else "uncertain")}
    records = records_from_rows(m, [related])
    upd = merge_records(m, records)
    cand_zh = strip_channel_promo(str(candidate.get("title_zh") or "").strip())
    kind = candidate.get("title_zh_kind")
    if (allow_title and not has_display_title(m) and not needs_machine_review(m)
            and is_real_chinese_title(cand_zh) and not is_polluted_dir_title(cand_zh, gdir)
            and (confirmed or kind == "official")):
        if confirmed:
            record = next((row for row in records if row["text"] == cand_zh), None)
            if record and record["kind"] != "machine" and record["relation"] != "conflict":
                upd.update(adoption_patch({**m, **upd}, record, evidence=candidate.get("title_zh_evidence")))
        else:
            upd.update(title_zh=cand_zh, title_zh_source=candidate.get("title_zh_source") or candidate.get("source") or "",
                       title_zh_kind=kind, title_zh_locale=candidate.get("title_zh_locale") or "",
                       title_zh_evidence=candidate.get("title_zh_evidence") or [])
    if not candidate.get("cover_only") and not (m.get("original_title") or "").strip() and (candidate.get("original_title") or "").strip():
        upd["original_title"] = str(candidate["original_title"]).strip()
    if not candidate.get('cover_only') and not (m.get("developer") or "").strip() and (candidate.get("developer") or "").strip():
        upd["developer"] = str(candidate["developer"]).strip()
    # 在项目锁内重新检查预览后出现的冲突，保留其他来源及历史扩展字段。
    incoming = collect_external_ids([candidate])
    if incoming:
        validate_store_ids(m, incoming)
        ids = collect_external_ids([m, candidate])
        for site in pending_sites(m) - incoming.keys():
            ids.pop(site, None)
        current = m.get("external_ids") if isinstance(m.get("external_ids"), dict) else {}
        merged = current | ids
        if merged != current:
            upd["external_ids"] = merged
        for key, source in (("rj_code", "dlsite"), ("steam_app_id", "steam")):
            if source in ids and not str(m.get(key) or "").strip():
                upd[key] = ids[source]
        if not candidate.get("cover_only"):
            apply_candidate_sources(m, upd, candidate, incoming, confirmed=confirmed)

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
    is_manual_cover = cover_protected(m, has_cov)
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
    from core.library.cover_candidates import ranked_candidate

    target = meta if isinstance(meta, dict) else {}
    rows, _ = evaluate_candidate_rows(target, results or [], has_rj=bool(target.get("rj_code")))
    return [
        {**ranked_candidate(target, row["raw"]), "relation": row["relation"], "match_score": row["score"], "reasons": row["reasons"]}
        for row in rows
    ]
