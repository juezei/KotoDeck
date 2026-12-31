"""游戏多版本归并防误配门槛：标题/路径相似度评分与低置信待确认分流（问题 60）。"""
from __future__ import annotations

import difflib
import re

from core.library.import_hygiene import resolve_meaningful_dir_name
from core.library.name_parser import normalize_title_key, parse_release_name
from core.library.scrape_matcher import normalize_developer, parse_work_title
from .work_identity import conflicting_ids, observed_ids

AUTO_MERGE_TITLE_THRESHOLD = 0.55
AUTO_MERGE_CONFIDENCE_THRESHOLD = 0.85

_RE_LATIN_WORD = re.compile(r"[a-z0-9]+")
_RE_CJK_CHAR = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_RE_TRAILING_SEQ = re.compile(r"^(.+?)(\d{1,2})$")
_TITLE_STOP_WORDS = {
    "the", "a", "an", "of", "and", "to", "in", "on", "for",
    "pt", "br", "ptbr", "portuguese", "es", "esp", "spanish", "fr", "french",
    "de", "german", "ru", "russian", "en", "eng", "english", "jp", "jpn",
    "cn", "zh", "chs", "cht", "kr", "kor", "win", "pc", "mac", "linux",
    "ver", "version", "edition", "demo", "trial", "full", "final", "game",
}


def _extract_title_words(text: str) -> set[str]:
    return {
        w
        for w in _RE_LATIN_WORD.findall(str(text or "").lower())
        if len(w) >= 2 and w not in _TITLE_STOP_WORDS
    }


def _is_sequel_pair(key_a: str, key_b: str) -> bool:
    if not key_a or not key_b or key_a == key_b:
        return False
    ma = _RE_TRAILING_SEQ.fullmatch(key_a)
    mb = _RE_TRAILING_SEQ.fullmatch(key_b)
    base_a, num_a = (ma.group(1), ma.group(2)) if ma else (key_a, "")
    base_b, num_b = (mb.group(1), mb.group(2)) if mb else (key_b, "")
    return len(base_a) >= 3 and base_a == base_b and num_a != num_b


def _pair_title_similarity(raw_a: str, raw_b: str) -> float:
    pa = parse_release_name(raw_a)
    pb = parse_release_name(raw_b)
    ka = pa.get("normalized_key") or normalize_title_key(raw_a)
    kb = pb.get("normalized_key") or normalize_title_key(raw_b)
    if not ka or not kb:
        return 0.0
    if _is_sequel_pair(ka, kb):
        return 0.0
    if ka == kb and len(ka) >= 3:
        return 1.0

    prefix_score = 0.0
    short_k, long_k = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short_k) >= 3 and long_k.startswith(short_k):
        suffix = long_k[len(short_k):]
        if suffix and not suffix.isdigit() and (len(short_k) / len(long_k)) >= 0.45:
            prefix_score = max(0.78, len(short_k) / len(long_k))

    ca = pa.get("canonical_name") or raw_a
    cb = pb.get("canonical_name") or raw_b
    wa, wb = _extract_title_words(ca), _extract_title_words(cb)
    seq_ratio = difflib.SequenceMatcher(None, ka, kb).ratio()
    if wa and wb and not (_RE_CJK_CHAR.search(ka) or _RE_CJK_CHAR.search(kb)):
        inter = len(wa & wb)
        if inter == 0:
            return round(max(prefix_score, min(0.30, seq_ratio * 0.4)), 4)
        w_jacc = inter / len(wa | wb)
        w_cov = inter / min(len(wa), len(wb))
        word_score = max(0.5 * w_jacc + 0.5 * w_cov, seq_ratio * 0.85)
        return round(max(prefix_score, word_score), 4)
    if prefix_score > 0.0:
        return round(prefix_score, 4)
    if (_RE_CJK_CHAR.search(ka) and not _RE_CJK_CHAR.search(kb)) or (
        _RE_CJK_CHAR.search(kb) and not _RE_CJK_CHAR.search(ka)
    ):
        return 0.0
    return round(seq_ratio, 4)


def compute_title_path_similarity(game_dir: str, parsed: dict, proj) -> float:
    """计算待入库游戏目录与已有项目的最高标题/路径相似度（0.0 ~ 1.0）。"""
    cands = []
    for s in (parsed.get("canonical_name"), resolve_meaningful_dir_name(game_dir)):
        if isinstance(s, str) and s.strip() and s.strip() not in cands:
            cands.append(s.strip())
    proj_names = []
    m = proj.meta
    for field in ("name", "title_zh", "original_title"):
        val = m.get(field)
        if isinstance(val, str) and val.strip():
            proj_names.append(val.strip())
    for al in m.get("aliases") or []:
        if isinstance(al, str) and al.strip():
            proj_names.append(al.strip())
    dirs = [m.get("game_dir") or ""]
    for inst in (m.get("installations") or []):
        if isinstance(inst, dict) and inst.get("game_dir"):
            dirs.append(inst["game_dir"])
    for d in dirs:
        if d:
            dn = resolve_meaningful_dir_name(d)
            if dn:
                proj_names.append(dn)

    best = 0.0
    for ca in cands:
        for cb in proj_names:
            sim = _pair_title_similarity(ca, cb)
            if sim > best:
                best = sim
                if best >= 1.0:
                    return 1.0
    return round(best, 4)


def _same_script_family(name_a: str, name_b: str) -> bool:
    return bool(_RE_CJK_CHAR.search(str(name_a or ""))) == bool(_RE_CJK_CHAR.search(str(name_b or "")))


def candidate_summary(project, meta, conflict_reason=''):
    ids = observed_ids(meta)
    active = next((row for row in meta.get('installations') or [] if isinstance(row, dict)
                   and row.get('id') == meta.get('active_installation_id')), {})
    return {
        'id': project.id, 'name': meta.get('name') or project.id,
        'title_zh': meta.get('title_zh', ''), 'developer': meta.get('developer', ''),
        'engine': meta.get('engine', ''), 'game_dir': meta.get('game_dir', ''),
        'rj_code': ' / '.join(sorted(ids.get('dlsite', ()))),
        'steam_app_id': ' / '.join(sorted(ids.get('steam', ()))),
        'candidate_version': active.get('version') or meta.get('version') or '',
        'conflict_reason': conflict_reason or conflicting_ids(meta),
    }


def match_store_ids(rj: str, app_id: str, projects_with_meta) -> tuple[dict | None, list]:
    """先收集各编号的全部归属，避免另一编号冲突把多义命中筛成唯一。"""
    compatible = []
    hits = []
    for project, meta in projects_with_meta:
        ids = observed_ids(meta)
        rjs, apps = ids.get('dlsite', set()), ids.get('steam', set())
        owner = observed_ids(meta, include_installation_hints=False)
        conflicts = []
        if rj and rjs - {rj}:
            conflicts.append("作品编号不同")
        if app_id and apps - {app_id}:
            conflicts.append("Steam AppID 不同")
        if not conflicts:
            compatible.append(project)
        if rj in owner.get('dlsite', ()) or app_id in owner.get('steam', ()):
            hits.append((project, candidate_summary(project, meta, '、'.join(conflicts))))
    if not hits:
        return None, compatible
    if len(hits) == 1 and not hits[0][1]["conflict_reason"]:
        project, candidate = hits[0]
        return {
            "match_type": "rj_code" if rj and rj == candidate["rj_code"] else "steam_app_id",
            "confidence": 0.98, "project": project, "reason": "命中同一商店作品编号",
        }, compatible
    numbers = "、".join(filter(None, [rj, f"Steam AppID {app_id}" if app_id else ""]))
    return {
        "match_type": "ambiguous_ids", "confidence": 0.0, "project": None,
        "candidate_projects": [candidate for _, candidate in hits],
        "reason": f"{numbers} 的归属存在冲突，请核对项目和安装目录",
    }, compatible


def _review_reason(res: dict, parsed: dict, anchors: dict, meta: dict) -> str:
    dev = normalize_developer(anchors.get("developer"))
    existing_dev = normalize_developer(meta.get("developer"))
    if dev and existing_dev and dev != existing_dev:
        return f"开发商/社团不同（{anchors['developer']} 与 {meta['developer']}）"
    title = anchors.get("internal_title") or parsed.get("canonical_name") or ""
    previous = meta.get("internal_title") or meta.get("original_title") or meta.get("name") or ""
    current, old = parse_work_title(title), parse_work_title(previous)
    if current["edition"] != old["edition"] or current["sequel"] != old["sequel"]:
        return "续作或版本类型不同"
    # 引擎可能在试玩版和正式版中沿用相同的内部标题与项目 ID。
    if meta.get("game_dir"):
        incoming = parse_work_title(parsed.get("raw_name") or "")
        installed = parse_work_title(resolve_meaningful_dir_name(meta["game_dir"]))
        if incoming["edition"] != installed["edition"] or incoming["sequel"] != installed["sequel"]:
            return "安装目录的续作或版本类型不同"

    # 引擎可能直接把标题用作构建名、存档目录或项目 ID，不能再算一份旁证。
    fp = res.get("fingerprint") or ""
    title_only = fp.startswith(("renpy:name:", "rpgmaker:title:", "tyrano:title:", "unity:data:"))
    if fp.startswith(("renpy:save:", "renpy:build:", "tyrano:pid:")):
        title_only = fp.split(":", 2)[2] in {normalize_title_key(title), parsed.get("normalized_key")}
    if fp.startswith("unity:app:") and (not dev or not anchors.get("internal_title")):
        title_only = True
    if not title_only and res["match_type"] not in ("title_alias", "generic_exe_title"):
        return ""
    if not dev or dev != existing_dev or not anchors.get("internal_title"):
        return "缺少一致的商店编号或原名与开发商/社团证据"
    if not current["base"] or current["base"] != old["base"]:
        return "引擎内原名与已有作品不一致"
    return ""


def finalize_match(res: dict, game_dir: str, parsed: dict, anchors: dict | None = None) -> dict:
    """统一补齐 title_similarity、auto_merge 与 needs_confirm 门槛（不同名或低置信严禁自动归并）。"""
    proj = res.get("project")
    mtype = res.get("match_type") or "none"
    if not res.get("matched") or proj is None:
        res.update({"title_similarity": 0.0, "auto_merge": False, "needs_confirm": bool(res.get("candidate_projects"))})
        return res
    if mtype == "exact_dir":
        res.update({"title_similarity": 1.0, "auto_merge": False, "needs_confirm": False})
        return res

    title_sim = compute_title_path_similarity(game_dir, parsed, proj)
    conf = float(res.get("confidence") or 0.0)
    reason = str(res.get("reason") or "")
    anchors = anchors or {}
    left, right = anchors.get('internal_title'), proj.meta.get('internal_title')
    if left and right and mtype in ('hard_fingerprint', 'content_similarity', 'title_alias'):
        title_sim = max(title_sim, _pair_title_similarity(left, right))

    if mtype in ("rj_code", "steam_app_id"):
        from .id_evidence import confirmed, conflicts
        site = "steam" if mtype == "steam_app_id" else "dlsite"
        rows = (anchors or {}).get("id_evidence", [])
        if any(r['site'] == 'steam' and r['kind'] == 'config' and r['value'] == confirmed(proj.meta, 'steam') for r in rows):
            site = 'steam'
        config = any(row["site"] == site and row["kind"] == "config" for row in rows)
        same_title = normalize_title_key(anchors.get("internal_title")) == normalize_title_key(proj.meta.get("internal_title"))
        dev = normalize_developer(anchors.get("developer"))
        verified = same_title and bool(anchors.get("internal_title")) and dev and dev == normalize_developer(proj.meta.get("developer"))
        review = _review_reason(res, parsed, anchors, proj.meta) or conflicts(proj.meta) or conflicting_ids(proj.meta, anchors)
        if anchors.get('internal_title') and proj.meta.get('internal_title') and not same_title:
            review = '两份安装的内部原名不同'
        if not same_title and anchors.get('internal_title') and proj.meta.get('original_title'):
            if normalize_title_key(anchors['internal_title']) != normalize_title_key(proj.meta['original_title']):
                review = '安装内部原名与已有作品不一致'
        auto_merge = bool(config and (confirmed(proj.meta, site) or verified) and not review)
        if not auto_merge:
            reason += "，" + (review or "编号来源待核对") + "：" + "；".join(f"{r['value']} ({r['file']})" for r in rows)
    elif mtype == "catalog_alias":
        auto_merge = False
        reason = f"{reason}（请核对商店编号或安装版本）"
    elif mtype in ("title_alias", "generic_exe_title"):
        auto_merge = conf >= AUTO_MERGE_CONFIDENCE_THRESHOLD and title_sim >= AUTO_MERGE_TITLE_THRESHOLD
    elif mtype in ("hard_fingerprint", "content_similarity"):
        auto_merge = (
            conf >= AUTO_MERGE_CONFIDENCE_THRESHOLD
            and title_sim >= AUTO_MERGE_TITLE_THRESHOLD
        )
        if not auto_merge:
            proj_title = proj.meta.get("original_title") or proj.meta.get("name") or ""
            cand_title = parsed.get("canonical_name") or resolve_meaningful_dir_name(game_dir)
            if mtype == "hard_fingerprint" and title_sim < 0.35 and _same_script_family(cand_title, proj_title):
                conf = min(conf, 0.58)
                reason = f"{reason}（标题差异较大，禁止自动归并，请人工确认）"
            else:
                reason = f"{reason}（标题与已有作品不同，禁止自动归并，已转入待确认）"
    else:
        auto_merge = False

    if mtype not in ("rj_code", "steam_app_id"):
        review = conflicting_ids(proj.meta, anchors) or _review_reason(res, parsed, anchors, proj.meta)
        if review:
            auto_merge = False
            conf = min(conf, 0.78)
            reason = f"{reason}（{review}，请人工确认）"

    if auto_merge and anchors.get('engine') and proj.meta.get('engine') not in (None, '', anchors['engine']):
        auto_merge = False
        reason += '，引擎不同，请人工核对'
    res["confidence"] = round(conf, 4)
    res["reason"] = reason
    res["title_similarity"] = title_sim
    res["auto_merge"] = bool(auto_merge)
    res["needs_confirm"] = not bool(auto_merge)
    return res
