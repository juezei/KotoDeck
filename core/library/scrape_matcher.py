"""C1 作品同一性判定与候选元数据安全合并（防止续作、FD、重制版与本篇混淆）。"""
from difflib import SequenceMatcher
import re
import unicodedata

from core.library.chinese_detector import is_polluted_dir_title

AUTO_SCRAPE_MIN_SCORE = 80

_RJ_RE = re.compile(r"\b([RVB]J\d{6,8})\b", re.I)
_VERSION_RE = re.compile(r"(?:^|[\s_\-\[(（])(?:ver\.?|v)\s*\d+(?:\.\d+)*[a-z]?(?=$|[\s_\-\])）])", re.I)
_YEAR_RE = re.compile(r"[\[(（]?\b(?:19|20)\d{2}\b[\])）]?")
_NOISE_TAG_RE = re.compile(
    r"[\[(（【][^\]\)）】]*(?:pc|win|windows|steam|dl|dlsite|jp|cn|chs|cht|eng|patch|uncensored|魔改|整合|rj\d+|vj\d+|bj\d+)[^\]\)）】]*[\])）】]",
    re.I,
)

# 派生版本标识（严格区分 FD 与重制/高清版）
_FD_PATTERNS = (
    re.compile(r"(?<![a-z0-9])(?:fd|fan\s*disc|fandisc|after\s*story|after|append|encore|plus\s*disc)(?![a-z0-9])", re.I),
    re.compile(r"(?:ファンディスク|アフターストーリー|アフター|アペンド|外伝|番外編|ミニファンディスク)"),
)
_REMAKE_PATTERNS = (
    re.compile(
        r"(?<![a-z0-9])(?:remake|remastered|remaster|hd(?:\s*edition|\s*remaster)?|full\s*hd|"
        r"reboot|revival|renewal|renew|definitive|extended|deluxe|dx|re:)(?![a-z0-9])",
        re.I,
    ),
    re.compile(r"(?:リメイク|リマスター|完全版|決定版|新装版|hd版)"),
)
# 派生外传/试玩版/原声集/画集/后缀强化版（严防 NTRaholic 错配 NTRaholic SS、本篇错配 EX/Demo/OST）
_EXTRA_EDITION_PATTERNS = (
    ("spinoff_ss", re.compile(r"(?:(?<=\s)|(?<=[\-_]))ss(?=$|[\s\-_!！?？])", re.I)),
    ("spinoff_ex", re.compile(r"(?:(?<=\s)|(?<=[\-_])|(?<=[\u3040-\u30ff\u4e00-\u9fff]))ex(?=$|[\s\-_!！?？])", re.I)),
    ("spinoff_sp", re.compile(r"(?:(?<=\s)|(?<=[\-_])|(?<=[\u3040-\u30ff\u4e00-\u9fff]))sp(?=$|[\s\-_!！?？])", re.I)),
    ("demo", re.compile(r"(?<![a-z0-9])(?:demo|trial|prologue|体験版|体验版|试玩版)(?![a-z0-9])", re.I)),
    ("ost", re.compile(r"(?<![a-z0-9])(?:ost|soundtrack|art\s*book|artbook|dlc|supporter\s*pack)(?![a-z0-9])", re.I)),
)

_ROMAN_MAP = {
    "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
    "Ⅱ": "2", "Ⅲ": "3", "Ⅳ": "4", "Ⅴ": "5", "Ⅵ": "6", "Ⅶ": "7", "Ⅷ": "8", "Ⅸ": "9", "Ⅹ": "10",
    "②": "2", "③": "3", "④": "4", "⑤": "5", "⑥": "6",
}
_CN_NUM_MAP = {"二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}

_SEQUEL_PATTERNS = (
    re.compile(r"(?:part|vol\.?|volume|ep\.?|episode|chapter|act|season)\s*(\d{1,2})\b", re.I),
    re.compile(r"第\s*(\d{1,2}|[二三四五六七八九十])\s*(?:作|部|章|話|话|弾|弹|期)"),
    re.compile(r"(?:^|[\s\-:：・_])(ii|iii|iv|vi|vii|viii|ix|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ|②|③|④|⑤|⑥)(?=$|[\s\-:：・_!！?？~～])", re.I),
    re.compile(r"(?:^|[\s\-:：・_])([2-9]|1\d)(?=$|[\s\-:：・_!！?？~～])"),
    re.compile(r"(?<=[\u3040-\u30ff\u4e00-\u9fff])([2-9])(?=$|[\s\-:：・_!！?？~～])"),
)
_DEV_SUFFIX_RE = re.compile(
    r"(?:株式会社|有限会社|合同会社|同人サークル|サークル|"
    r"\b(?:inc\.?|ltd\.?|llc|corp\.?|co\.?|soft|studio|works|games|project|circle)\b)",
    re.I,
)
_STRIP_PUNCT_RE = re.compile(r"[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]+")


def _nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip()


def extract_rj_code(*texts) -> str:
    for t in texts:
        m = _RJ_RE.search(str(t or ""))
        if m:
            return m.group(1).upper()
    return ""


def normalize_developer(dev: str) -> str:
    s = _nfkc(dev).lower()
    if not s:
        return ""
    s = _DEV_SUFFIX_RE.sub("", s)
    return _STRIP_PUNCT_RE.sub("", s)


def _extract_edition_and_clean(text: str) -> tuple[str, str]:
    found = []
    cleaned = text
    for rx in _FD_PATTERNS:
        if rx.search(cleaned):
            if "fd" not in found:
                found.append("fd")
            cleaned = rx.sub(" ", cleaned)
    for rx in _REMAKE_PATTERNS:
        if rx.search(cleaned):
            if "remake" not in found:
                found.append("remake")
            cleaned = rx.sub(" ", cleaned)
    for tag, rx in _EXTRA_EDITION_PATTERNS:
        if rx.search(cleaned):
            if tag not in found:
                found.append(tag)
            cleaned = rx.sub(" ", cleaned)
    if "fd" in found and "remake" in found:
        return "fd_remake", cleaned
    return (found[0] if found else ""), cleaned


def _extract_sequel_and_clean(text: str) -> tuple[str, str]:
    cleaned = text
    for rx in _SEQUEL_PATTERNS:
        m = rx.search(cleaned)
        if not m:
            continue
        tok = m.group(1).strip()
        num = _ROMAN_MAP.get(tok.lower()) or _ROMAN_MAP.get(tok) or _CN_NUM_MAP.get(tok) or tok
        if num == "1":
            continue
        cleaned = cleaned[: m.start()] + " " + cleaned[m.end() :]
        return str(num), cleaned
    if re.search(r"(?:^|[\s・])続(?=[\u3040-\u30ff\u4e00-\u9fffA-Za-z])", cleaned):
        cleaned = re.sub(r"(?:^|[\s・])続", " ", cleaned, count=1)
        return "sequel", cleaned
    return "", cleaned


def parse_work_title(raw_title: str) -> dict:
    """从单个标题中提取规范化基准名、续作标识与派生版本标识（本篇/FD/重制版）。"""
    s = _nfkc(raw_title)
    rj = extract_rj_code(s)
    s = _NOISE_TAG_RE.sub(" ", s)
    s = _RJ_RE.sub(" ", s)
    s = _VERSION_RE.sub(" ", s)
    s = _YEAR_RE.sub(" ", s)
    edition, s = _extract_edition_and_clean(s)
    sequel, s = _extract_sequel_and_clean(s)
    base = _STRIP_PUNCT_RE.sub("", s.lower())
    return {
        "raw": raw_title,
        "base": base,
        "sequel": sequel,
        "edition": edition,
        "rj_code": rj,
    }


def extract_work_identity(item: dict) -> dict:
    """从项目 meta 或刮削候选中提取作品身份特征（编号、原名集合、续作标识、版本标识、开发商）。"""
    from core.library.extra_scrapers import decircle_censored_jp

    titles_raw = []
    for k in ("original_title", "canonical_title", "name", "title_zh"):
        v = str(item.get(k) or "").strip()
        if v and v not in titles_raw:
            titles_raw.append(v)
    for al in item.get("aliases") or []:
        s = str(al or "").strip()
        if s and s not in titles_raw:
            titles_raw.append(s)
    for t in list(titles_raw):
        dec = decircle_censored_jp(t)
        if dec and dec != t and dec not in titles_raw:
            titles_raw.append(dec)

    rj = extract_rj_code(item.get("rj_code"), item.get("external_id"), *titles_raw)
    steam_app_id = str(item.get("steam_app_id") or "").strip()
    if not steam_app_id and str(item.get("source") or "").strip().lower() == "steam":
        ext_id = str(item.get("external_id") or "").strip()
        if ext_id.isdigit():
            steam_app_id = ext_id
    if not steam_app_id.isdigit():
        steam_app_id = ""
    dev_raw = str(item.get("developer") or "").strip()
    dev_norm = normalize_developer(dev_raw)

    parsed_list = [parse_work_title(t) for t in titles_raw]
    # 续作/版本标识优先以 original_title / canonical_title / name / title_zh 为主
    primary_parsed = parsed_list[:4]
    sequel = next((p["sequel"] for p in primary_parsed if p["sequel"]), "")
    edition = next((p["edition"] for p in primary_parsed if p["edition"]), "")
    bases = []
    for p in parsed_list:
        if p["base"] and p["base"] not in bases:
            bases.append(p["base"])

    return {
        "rj_code": rj,
        "steam_app_id": steam_app_id,
        "developer": dev_raw,
        "developer_norm": dev_norm,
        "sequel": sequel,
        "edition": edition,
        "bases": bases,
        "primary_base": bases[0] if bases else "",
        "primary_raw": titles_raw[0] if titles_raw else "",
    }


def _edition_label(ed: str) -> str:
    return {"": "本篇", "fd": "FD/外传", "remake": "重制/高清版", "fd_remake": "FD重制版"}.get(ed, ed)


def _sequel_label(sq: str) -> str:
    return "本篇/初代" if not sq else f"第{sq}作"


_LATIN_STOPWORDS = {"the", "a", "an", "of", "and", "in", "on", "to", "for", "at", "by", "with"}
_LATIN_WORD_RE = re.compile(r"[a-z]{2,}")


def _latin_content_words(raw_title: str) -> list[str]:
    """提取纯拉丁标题的实词列表（用于拦截 The Pet Whisperer vs The Puppet Whisperer 等单字母差错配）。"""
    s = _nfkc(raw_title)
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", s):
        return []
    s = _NOISE_TAG_RE.sub(" ", s)
    s = _VERSION_RE.sub(" ", s)
    words = [w for w in _LATIN_WORD_RE.findall(s.lower()) if w not in _LATIN_STOPWORDS]
    return words


def _has_latin_word_conflict(raw_a: str, raw_b: str) -> bool:
    wa, wb = _latin_content_words(raw_a), _latin_content_words(raw_b)
    if not wa or not wb:
        return False
    sa, sb = set(wa), set(wb)
    if sa == sb:
        return False
    # 单词标题与多词标题对比（如 NTRaholic vs NTRaholic SS / HOME vs HOME Alone）视为冲突
    if len(wa) == 1 or len(wb) == 1:
        return True
    diff_a = sorted(sa - sb)
    diff_b = sorted(sb - sa)
    if not diff_a or not diff_b:
        return False
    # 只要存在无法高置信近似匹配的实词替换（如 pet vs puppet ratio=0.67），视为冲突
    if len(diff_a) == len(diff_b):
        for xa, xb in zip(diff_a, diff_b):
            if SequenceMatcher(None, xa, xb).ratio() < 0.82:
                return True
        return False
    return True


def _best_title_similarity(bases_a: list[str], bases_b: list[str]) -> float:
    best = 0.0
    for a in bases_a:
        for b in bases_b:
            if not a or not b:
                continue
            if a == b:
                return 1.0
            ratio = SequenceMatcher(None, a, b).ratio()
            if ratio > best:
                best = ratio
    return best


def classify_work_relation(target_id: dict, cand_id: dict) -> dict:
    """判断目标作品与候选条目是否同一作品：返回 same / uncertain / conflict 及原因。"""
    reasons: list[str] = []
    rj_a, rj_b = target_id["rj_code"], cand_id["rj_code"]
    if rj_a and rj_b:
        if rj_a == rj_b:
            return {"relation": "same", "score": 100, "reasons": [f"作品编号一致（{rj_a}）"]}
        return {"relation": "conflict", "score": 0, "reasons": [f"作品编号不同（{rj_a} vs {rj_b}）"]}
    sa_a = str(target_id.get("steam_app_id") or "")
    sa_b = str(cand_id.get("steam_app_id") or "")
    if sa_a and sa_b:
        if sa_a == sa_b:
            return {"relation": "same", "score": 100, "reasons": [f"Steam AppID 一致（{sa_a}）"]}
        return {"relation": "conflict", "score": 0, "reasons": [f"Steam AppID 不同（{sa_a} vs {sa_b}）"]}

    # 续作与派生版本（FD / 重制版）强校验
    if target_id["sequel"] != cand_id["sequel"]:
        reasons.append(f"续作标识不一致（{_sequel_label(target_id['sequel'])} vs {_sequel_label(cand_id['sequel'])}）")
    if target_id["edition"] != cand_id["edition"]:
        reasons.append(f"版本类型不一致（{_edition_label(target_id['edition'])} vs {_edition_label(cand_id['edition'])}）")

    # 开发商/社团校验
    da, db = target_id["developer_norm"], cand_id["developer_norm"]
    dev_match = False
    if da and db:
        if da == db or da in db or db in da:
            dev_match = True
        else:
            reasons.append(f"开发商/社团不一致（{target_id['developer']} vs {cand_id['developer']}）")

    if reasons:
        return {"relation": "conflict", "score": 10, "reasons": reasons}

    sim = _best_title_similarity(target_id["bases"], cand_id["bases"])
    raw_a = target_id.get("primary_raw") or ""
    raw_b = cand_id.get("primary_raw") or ""
    latin_word_conflict = (
        bool(raw_a and raw_b)
        and sim < 0.999
        and _has_latin_word_conflict(raw_a, raw_b)
    )
    min_base_len = min(
        (min(len(a), len(b)) for a in target_id["bases"] for b in cand_id["bases"] if a and b),
        default=0,
    )
    # 短标题（<=6 字符）在无开发商交叉验证时要求完全一致，防止如「神樹の館」错配长标题
    if sim >= 0.88 and not latin_word_conflict and (sim >= 0.999 or dev_match or min_base_len > 6):
        score = int(round(sim * 90)) + (10 if dev_match else 0)
        return {"relation": "same", "score": min(100, score), "reasons": ["原名与续作/版本标识一致"]}
    if sim >= 0.62:
        reason = (
            "核心英文词不一致，需人工确认是否同一作品"
            if latin_word_conflict
            else f"标题相似度偏低（{int(round(sim * 100))}%），需人工确认是否同一作品"
        )
        return {
            "relation": "uncertain",
            "score": int(round(sim * 70)) + (10 if dev_match else 0),
            "reasons": [reason],
        }
    return {"relation": "conflict", "score": int(round(sim * 40)), "reasons": ["标题差异过大，疑似不同作品"]}


def evaluate_scrape_candidates(target_meta: dict | None, results: list[dict], *, has_rj: bool = False) -> dict:
    """安全筛选并合并同作品候选；疑似冲突时不自动合并，交由用户确认。"""
    if not results:
        return {"status": "empty", "best": None, "candidates": [], "conflicts": []}

    priority = {
        "steam": 1 if not has_rj else 2,
        "dlsite": 1 if has_rj else 2,
        "ymgal": 3,
        "bangumi": 4,
        "vndb": 5,
        "booth": 6,
        "itchio": 7,
        "local": 8,
        "bing_img": 9,
    }
    target_id = extract_work_identity(target_meta) if isinstance(target_meta, dict) else None
    target_gdir = str((target_meta or {}).get("game_dir") or "").strip() if isinstance(target_meta, dict) else ""

    evaluated = []
    for raw in results:
        if not isinstance(raw, dict):
            continue
        item_copy = dict(raw)
        if item_copy.get("title_zh") and is_polluted_dir_title(str(item_copy.get("title_zh") or ""), target_gdir):
            item_copy["title_zh"] = ""
        cid = extract_work_identity(item_copy)
        if target_id is not None:
            rel = classify_work_relation(target_id, cid)
        else:
            rel = {"relation": "same", "score": 80, "reasons": []}
        evaluated.append({
            "item": item_copy,
            "identity": cid,
            "relation": rel["relation"],
            "score": rel["score"],
            "reasons": rel["reasons"],
        })

    def _sort_key(row: dict):
        it = row["item"]
        src = str(it.get("source") or "").lower()
        has_zh = 1 if (it.get("title_zh") or "").strip() else 0
        has_cov = 1 if (it.get("cover_url") or "").strip() else 0
        return (-row["score"], -has_zh, priority.get(src, 9), -has_cov)

    matched = sorted([r for r in evaluated if r["relation"] == "same"], key=_sort_key)
    uncertain = sorted([r for r in evaluated if r["relation"] == "uncertain"], key=_sort_key)
    rejected = sorted([r for r in evaluated if r["relation"] == "conflict"], key=_sort_key)

    def _pack_cand(r: dict) -> dict:
        it = r["item"]
        return {
            "source": str(it.get("source") or ""),
            "external_id": str(it.get("external_id") or ""),
            "title_zh": str(it.get("title_zh") or ""),
            "original_title": str(it.get("original_title") or it.get("canonical_title") or ""),
            "developer": str(it.get("developer") or ""),
            "rj_code": str(it.get("rj_code") or r["identity"]["rj_code"] or ""),
            "cover_url": str(it.get("cover_url") or ""),
            "aliases": list(it.get("aliases") or []),
            "relation": r["relation"],
            "score": r["score"],
            "reasons": list(r["reasons"]),
        }

    if not matched:
        all_cands = [_pack_cand(r) for r in (uncertain + rejected)[:6]]
        return {
            "status": "needs_confirm" if all_cands else "empty",
            "best": None,
            "candidates": all_cands,
            "conflicts": [c for c in all_cands if c["relation"] != "same"],
        }

    # 低置信度结果（无精确编号锚点且最高分 < 80）严禁自动落库，转入待确认队列（宁可留空）
    has_anchor = has_rj or bool((target_id or {}).get("steam_app_id"))
    if not has_anchor and matched[0]["score"] < AUTO_SCRAPE_MIN_SCORE:
        all_cands = []
        for r in (matched + uncertain + rejected)[:6]:
            c = _pack_cand(r)
            if c["relation"] == "same":
                c["relation"] = "uncertain"
                c["reasons"] = list(c["reasons"]) + [f"匹配置信度偏低（{c['score']} < {AUTO_SCRAPE_MIN_SCORE}），请人工确认"]
            all_cands.append(c)
        return {
            "status": "needs_confirm",
            "best": None,
            "candidates": all_cands,
            "conflicts": [c for c in all_cands if c["relation"] != "same"],
        }

    # 若同批 matched 候选之间存在不同 RJ 号或明确冲突（如同名不同社团），不贸然合并，交由用户确认
    primary = matched[0]
    best = dict(primary["item"])
    primary_id = primary["identity"]
    cross_conflicts = []

    for sec in matched[1:]:
        rel_pair = classify_work_relation(primary_id, sec["identity"])
        if rel_pair["relation"] != "same":
            cross_conflicts.append({**_pack_cand(sec), "relation": "conflict", "reasons": rel_pair["reasons"]})
            continue
        cand = sec["item"]
        if not (best.get("title_zh") or "").strip() and (cand.get("title_zh") or "").strip():
            best["title_zh"] = cand["title_zh"]
        if not (best.get("cover_url") or "").strip() and (cand.get("cover_url") or "").strip():
            best["cover_url"] = cand["cover_url"]
        if not (best.get("developer") or "").strip() and (cand.get("developer") or "").strip():
            best["developer"] = cand["developer"]
        if not (best.get("original_title") or "").strip() and (cand.get("original_title") or "").strip():
            best["original_title"] = cand["original_title"]
        if not (best.get("rj_code") or "").strip() and (cand.get("rj_code") or "").strip():
            best["rj_code"] = cand["rj_code"]
        aliases = list(best.get("aliases") or [])
        for al in cand.get("aliases") or []:
            s = str(al or "").strip()
            if s and s not in aliases:
                aliases.append(s)
        best["aliases"] = aliases

    # 如果目标未指定开发商/RJ 且两个 matched 候选互为冲突，标记待确认
    if target_id is not None and cross_conflicts and not target_id["rj_code"] and not target_id["developer_norm"]:
        all_cands = [_pack_cand(primary)] + cross_conflicts + [_pack_cand(r) for r in uncertain[:3]]
        return {
            "status": "needs_confirm",
            "best": None,
            "candidates": all_cands[:6],
            "conflicts": cross_conflicts,
        }

    return {
        "status": "matched",
        "best": best,
        "candidates": [_pack_cand(r) for r in (matched + uncertain + rejected)[:6]],
        "conflicts": [_pack_cand(r) for r in rejected[:4]] + cross_conflicts,
    }
