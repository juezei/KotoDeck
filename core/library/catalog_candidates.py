"""将名称库记录转换为可核查的资料候选，并在人工采用前重新读取。"""
from core.library.catalog_identity import external_id_key
from core.library.chinese_detector import is_real_chinese_title


def title_provenance(candidate: dict) -> dict:
    """人工点选只表示采用，译名性质和证据仍取自原始条目。"""
    provider = str(candidate.get("source") or "").strip().lower()
    raw = candidate.get("title_zh_evidence")
    evidence = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    origin = evidence[0].get("source") if evidence else ""
    source = str(candidate.get("title_zh_source") or origin or provider or "manual").strip()
    kind = str(candidate.get("title_zh_kind") or ("unknown" if provider else "manual"))
    if not evidence:
        ids = candidate.get("external_ids") or {}
        source_id = ids.get(source) if isinstance(ids, dict) else None
        if provider == "local" and not source_id:
            evidence = [{"source": "local", "external_id": candidate["external_id"]}]
        else:
            evidence = [{
                "source": source,
                "external_id": str(source_id or candidate.get("external_id") or ""),
                "locale": str(candidate.get("title_zh_locale") or ""),
            }]
    return {"title_zh_kind": kind, "title_zh_source": source, "title_zh_evidence": evidence}


def local_candidate(work: dict) -> dict:
    title = str(work.get("title_zh") or "").strip()
    candidate = {
        "source": "local", "external_id": work["id"],
        "rj_code": work.get("rj_code", ""), "steam_app_id": work.get("steam_app_id", ""),
        "external_ids": work.get("external_ids") or {},
        "id_sources": work.get("id_sources") or {},
        "title_zh": title if is_real_chinese_title(title) else "",
        "original_title": work.get("original_title", ""), "canonical_title": work.get("canonical_title", ""),
        "developer": work.get("developer", ""), "aliases": work.get("aliases", []),
        "cover_url": work.get("cover_url", ""),
    }
    if candidate["title_zh"]:
        candidate.update(title_provenance({**work, **candidate}))
    return candidate


def confirmed_candidate(catalog, candidate: dict, meta: dict) -> dict:
    if str(candidate.get("source") or "").strip().lower() != "local":
        if candidate.get("title_zh"):
            return {**candidate, **title_provenance(candidate)}
        return candidate

    work = catalog.lookup_by_work_id(str(candidate.get("external_id") or ""))
    if not work:
        raise ValueError("本地名称库记录不存在或编号冲突，请重新搜索并查看名称库冲突清单")
    current = local_candidate(work)
    for key in ("title_zh", "original_title", "developer", "rj_code", "cover_url", "aliases", "steam_app_id", "external_ids"):
        if key in candidate and candidate[key] != current[key]:
            raise ValueError("本地名称库记录已变化，请重新搜索")
    # 旧客户端可能只回传空 kind。确认时使用数据库中的原始证据。
    for key in ("title_zh_kind", "title_zh_source", "title_zh_evidence", "id_sources"):
        if candidate.get(key) and candidate[key] != current.get(key):
            raise ValueError("本地名称库记录已变化，请重新搜索")
    project_ids = meta.get("external_ids") if isinstance(meta.get("external_ids"), dict) else {}
    anchors = {"dlsite": meta.get("rj_code"), "steam": meta.get("steam_app_id")}
    for source, value in current["external_ids"].items():
        for known in (project_ids.get(source), anchors.get(source)):
            if known and external_id_key(source, str(known).strip()) != value:
                raise ValueError("本地候选与项目编号冲突，请核对作品资料")
    return {**current, **{key: candidate[key] for key in ('cover_lookup_token', 'title_revision', 'relation', 'ineligible')
                          if key in candidate}}
