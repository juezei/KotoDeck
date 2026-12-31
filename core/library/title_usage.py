"""Validate community citations. User-supplied URLs are references only."""

import hashlib
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit


def _citation_url(value, *, existing=False):
    if (
        not isinstance(value, str)
        or len(value) > 1024
        or re.search(r"[\s\\\x00-\x1f]", value)
    ):
        raise ValueError("请填写有效的出处链接")
    try:
        parsed = urlsplit(value)
        host = (
            (parsed.hostname or "").removeprefix("www.").removeprefix("m.").rstrip(".")
        )
        port = parsed.port
    except ValueError:
        raise ValueError("请检查出处链接的域名和端口") from None
    if (
        parsed.scheme not in ("http", "https")
        or not re.fullmatch(r"(?:[\w-]+\.)+[\w-]+", host)
        or parsed.username is not None
    ):
        raise ValueError("请填写公开的 HTTP 或 HTTPS 出处链接")
    if host in ("chii.in", "bangumi.tv"):
        host = "bgm.tv"
    path = parsed.path.rstrip("/")
    if not existing and (
        (host == "bgm.tv" and re.fullmatch(r"/subject/\d+(?:/(?:reviews|board|comments))?", path))
        or (host == "vndb.org" and re.fullmatch(r"/v\d+", path))
        or (host == "ymgal.games" and re.fullmatch(r"/ga\d+", path))
        or (host == "store.steampowered.com" and path.startswith("/app/"))
        or (host == "dlsite.com" and "/work/" in path)
    ):
        raise ValueError("资料条目仅支持候选名称，请填写实际使用译名的文章链接")
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parsed.query)
        if not k.lower().startswith("utm_")
        and k.lower() not in {"spm", "from", "ref", "fbclid"}
    )
    if not path and not query:
        raise ValueError("请填写具体文章链接")
    authority = host if port in (None, 80, 443) else f"{host}:{port}"
    return authority + path + ("?" + urlencode(query) if query else "")


def _mentions_title(text, excerpt):
    # A prefix of a sequel title is not a mention of the original game.
    name = re.escape(unicodedata.normalize("NFKC", text))
    quote = unicodedata.normalize("NFKC", excerpt)
    sequel = (r"(?![\s:：._~～\-]*(?:[0-9]|(?:II|III|IV|V|VI|VII|VIII|IX|X|MV|EX|SS|HD|FD|DLC|"
              r"REFLECTION[ _-]+BLUE|REMAKE|REMASTER(?:ED)?)(?![a-z])|续作|續作|重制版|重製版|完全版))")
    start = r"(?:(?<!\w)|(?<=玩完)|(?<=通关)|(?<=通關)|(?<=推荐)|(?<=推薦))"
    boundary = r"(?=$|\W|攻略|评测|評測|汉化|漢化|之后|之後|的时候|的時候)"
    return re.search(rf"{start}{name}{sequel}{boundary}", quote, re.IGNORECASE)


def _quote_key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def _same_excerpt(title, first, second):
    a, b = _quote_key(first), _quote_key(second)
    if a == b:
        return True
    # Shared titles and short headings alone cannot establish copying.
    name = _quote_key(title)
    a, b = a.replace(name, ""), b.replace(name, "")
    if min(len(a), len(b)) < 12:
        return False
    left = {a[i:i + 3] for i in range(len(a) - 2)}
    right = {b[i:i + 3] for i in range(len(b) - 2)}
    common = len(left & right)
    return common >= 8 and common >= 0.7 * min(len(left), len(right))


def dismissal_key(url):
    return hashlib.sha256(_citation_url(url, existing=True).encode()).hexdigest()[:24]


def group_mentions(title, mentions):
    """Keep a stable representative and remember mirror URLs for subsequent removals."""
    groups = []
    for mention in mentions:
        for group in groups:
            if group["url"] == mention["url"] or _same_excerpt(title, group["excerpt"], mention["excerpt"]):
                if group["url"] != mention["url"]:
                    group.setdefault("mirror_keys", []).append(dismissal_key(mention["url"]))
                break
        else:
            if len(groups) < 20:
                groups.append({**mention, "collected": True})
    return groups


def merge_collected(item, incoming):
    """Recheck against current manual edits and removals while holding the project lock."""
    rows = list(item.get("usage_evidence") or [])
    dismissed = set(item.get("usage_dismissed") or [])
    for citation in incoming:
        keys = {dismissal_key(citation["url"]), *citation.get("mirror_keys", [])}
        if dismissed.intersection(keys):
            continue
        duplicate = next((index for index, row in enumerate(rows) if row.get("collected") and (
            dismissal_key(row["url"]) in keys or keys.intersection(row.get("mirror_keys", []))
            or _same_excerpt(item["text"], row["excerpt"], citation["excerpt"])
        )), None)
        if duplicate is not None:
            existing = rows[duplicate]
            mirrors = keys.union(existing.get("mirror_keys", [])) - {dismissal_key(existing["url"])}
            if mirrors:
                rows[duplicate] = {**existing, "mirror_keys": sorted(mirrors)}
            continue
        try:
            changed = edit_usage({**item, "usage_evidence": rows}, {"evidence": citation})
        except ValueError:
            continue  # Preserve manual citations and the per-candidate limit.
        if len(changed) > len(rows):
            rows = changed
            rows[-1]["collected"] = True
            if citation.get("mirror_keys"):
                rows[-1]["mirror_keys"] = sorted(set(citation["mirror_keys"]))
    return rows


def edit_usage(item, body):
    if item.get("kind") != "community":
        raise ValueError("仅社区译名可记录用法")
    rows = item.get("usage_evidence") or []
    if "remove_url" in body:
        return [row for row in rows if row["url"] != body["remove_url"]]
    evidence = body.get("evidence")
    if not isinstance(evidence, dict) or not evidence:
        raise ValueError("请填写用法依据")
    category = evidence.get("category")
    locale = evidence.get("locale")
    if category not in ("guide", "review", "translation", "discussion"):
        raise ValueError("请标注用法类别")
    if locale not in (
        "zh",
        "zh-Hans",
        "zh-Hant",
        "zh-CN",
        "zh-SG",
        "zh-TW",
        "zh-HK",
        "zh-MO",
    ):
        raise ValueError("请核对出处地区")
    excerpt = evidence.get("excerpt")
    if (
        not isinstance(excerpt, str)
        or len(excerpt) > 240
        or not _mentions_title(item["text"], excerpt)
    ):
        raise ValueError("请摘录包含完整候选名的原文，最多 240 字")
    if _quote_key(excerpt) == _quote_key(item["text"]):
        raise ValueError("请附上译名的实际使用语境")
    url = evidence.get("url")
    origin = evidence.get("origin_url") or ""
    key = _citation_url(url)
    original = _citation_url(origin) if origin else key
    if (evidence.get("repost") or origin) and original == key:
        raise ValueError("转载需填写不同的原发链接")
    citation = {
        "url": url,
        "category": category,
        "locale": locale,
        "excerpt": excerpt.strip(),
    }
    if origin:
        citation["origin_url"] = origin
    if citation in rows:
        return rows
    for row in rows:
        if {key, original}.intersection(
            _citation_url(link, existing=True)
            for link in (row["url"], row.get("origin_url") or row["url"])
        ):
            raise ValueError("已收录同一出处或其转载")
        if _same_excerpt(item["text"], row["excerpt"], excerpt):
            raise ValueError("摘录与已有出处高度相似，疑似同一出处的转载")
    if len(rows) >= 20:
        raise ValueError("每个候选最多保留 20 条出处，请先移除旧记录")
    return [*rows, citation]
