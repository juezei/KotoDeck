"""Collect title mentions from public, work-scoped discussion and review listings."""
import json
import re
from functools import partial
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request

from .http_client import run_source_tasks
from .title_candidates import row_titles
from .title_usage import _mentions_title, group_mentions

_LANGUAGES = {"schinese": "zh-Hans", "tchinese": "zh-Hant"}
_REPOST = re.compile(r"转载|轉載|转自|轉自|搬运|搬運|原文[链連]接|原文出[处處]|原文連結")
_REGIONS = {"cn", "sg", "tw", "hk", "mo"}
_SCRIPT_PAIRS = "汤湯 评評 测測 发發 汉漢 体體 为為 后後 开開 这這 个個 说說 译譯 话話 剧劇 结結 过過 关關 戏戲 选選 读讀".split()


def _locale(text, language):
    parts = language.lower().replace("_", "-").split("-")
    if parts[0] == "zh" and parts[-1] in _REGIONS:
        return "zh-" + parts[-1].upper()
    if len(parts) == 2 and parts[0] == "zh" and parts[1] in ("hans", "hant"):
        return "zh-" + parts[1].title()
    simplified = any(pair[0] in text for pair in _SCRIPT_PAIRS)
    traditional = any(pair[1] in text for pair in _SCRIPT_PAIRS)
    if simplified == traditional:
        return "zh"
    return "zh-Hans" if simplified else "zh-Hant"


def _read(url, timeout):
    from .metadata_scraper import USER_AGENT, _urlopen_read

    request = Request(url, headers={"User-Agent": USER_AGENT})
    raw, _, final = _urlopen_read(request, timeout=timeout, retries=0, max_bytes=384 * 1024)
    if final != url:
        raise ValueError("用法页面跳转，无法核对作品编号")
    return raw.decode("utf-8", errors="replace")


class _SubjectLinks(HTMLParser):
    """Read titles of linked blog entries or threads on the subject listing."""

    def __init__(self, prefix):
        super().__init__()
        self.pattern = re.compile(prefix + r"/[1-9][0-9]*/?")
        self.links = []
        self.path = ""
        self.language = ""
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        self.path = ""
        attributes = dict(attrs)
        href = attributes.get("href") or ""
        try:
            parsed = urlsplit(href)
        except ValueError:
            return
        if parsed.netloc not in ("", "bgm.tv", "bangumi.tv", "chii.in") or parsed.scheme not in ("", "https", "http"):
            return
        if len(parsed.path) <= 80 and self.pattern.fullmatch(parsed.path) and not parsed.fragment:
            self.path = parsed.path.rstrip("/")
            self.language = attributes.get("lang") or ""
            self.parts = []

    def handle_data(self, data):
        if self.path:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.path:
            self.links.append(("https://bgm.tv" + self.path, "".join(self.parts), self.language))
            self.path = ""


def _bangumi(subject, section, timeout):
    reviews = section == "reviews"
    parser = _SubjectLinks("/blog" if reviews else "/subject/topic")
    parser.feed(_read(f"https://bgm.tv/subject/{subject}/{section}", timeout))
    parser.close()
    articles = []
    for url, heading, language in parser.links[:60]:
        category = "review" if reviews else "discussion"
        if "攻略" in heading:
            category = "guide"
        elif re.search(r"[汉漢]化(?:补丁|補丁|发布|發佈|發表)", heading):
            category = "translation"
        articles.append(dict(url=url, category=category, excerpt=heading, locale=_locale(heading, language)))
    return articles


def _steam(app_id, language, timeout):
    url = f"https://store.steampowered.com/appreviews/{app_id}?json=1&language={language}&num_per_page=20"
    data = json.loads(_read(url, timeout))
    if not isinstance(data, dict) or data.get("success") != 1 or not isinstance(data.get("reviews"), list):
        raise ValueError("Steam 评测响应无效")
    articles = []
    for row in data["reviews"][:20]:
        if not isinstance(row, dict) or row.get("language") != language or not isinstance(row.get("author"), dict):
            continue
        author = str(row["author"].get("steamid") or "")
        if not re.fullmatch(r"[0-9]{17}", author) or not isinstance(row.get("review"), str):
            continue
        if str(row.get("appid", app_id)) != app_id:
            continue
        link = f"https://steamcommunity.com/profiles/{author}/recommended/{app_id}/"
        articles.append(dict(url=link, category="review", locale=_LANGUAGES[language], excerpt=row["review"]))
    return articles


def _mentions(title, articles):
    found = []
    for article in articles:
        text = " ".join(article["excerpt"].split())
        if _REPOST.search(text):
            continue
        match = _mentions_title(title, text)
        if not match:
            continue
        start = max(0, min(match.start() - 80, len(text) - 240))
        excerpt = text[start:start + 240]
        context = excerpt.replace(title, "")
        if len(re.findall(r"[一-鿿]", context)) < 2:
            continue
        found.append({**article, "excerpt": excerpt})
    return group_mentions(title, found)


def collect_usage(meta, results, errors, timeout):
    from .scrape_matcher import evaluate_candidate_rows

    if not meta or not any(row.get("title_zh_kind") == "community" for row in results):
        return
    _, accepted = evaluate_candidate_rows(meta, results, has_rj=bool(meta.get("rj_code")))
    sources = {}
    targets = []
    for match in accepted:
        row = match["raw"]
        source, key = row.get("source"), str(row.get("external_id") or "")
        if row.get("cover_only") or (row.get("release_id") and meta.get("release_id") and row["release_id"] != meta["release_id"]):
            continue
        if source in ("steam", "bangumi") and re.fullmatch(r"[1-9][0-9]{0,9}", key):
            sources[source] = key
        if source in ("bangumi", "vndb", "ymgal") and key and row.get("title_zh_kind") == "community":
            targets.append(row)
    if not targets or not sources:
        return

    tasks = {}
    timeout = min(timeout, 3.0)
    if "bangumi" in sources:
        for section in ("reviews", "board"):
            tasks["bangumi_" + section] = partial(_bangumi, sources["bangumi"], section, timeout)
    if "steam" in sources:
        for language in _LANGUAGES:
            tasks["steam_reviews_" + language] = partial(_steam, sources["steam"], language, timeout)
    articles = []
    run_source_tasks(tasks, articles, errors)
    articles.sort(key=lambda article: article["url"])
    for row in targets:
        variants = [dict(variant) for variant in row_titles(row)]
        for variant in variants:
            if (variant.get("kind") == "community" and variant.get("source") == row["source"]
                    and str(variant.get("external_id")) == str(row["external_id"])):
                mentions = _mentions(variant["text"], articles)
                if mentions:
                    variant["usage_evidence"] = mentions
        if any(variant.get("usage_evidence") for variant in variants):
            row["title_candidates"] = variants
