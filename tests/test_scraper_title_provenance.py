"""Replay the fields used by the scrapers from public site responses, without network access."""
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from core.library import extra_scrapers, metadata_scraper, steam_scraper, vndb_bangumi_scrapers


# Steam appdetails and storesearch responses for AppIDs 845880 and 2358720.
_STEAM_NAMES = {
    845880: {"schinese": "東方紅輝心", "tchinese": "東方紅輝心", "english": "Touhou: Scarlet Curiosity", "japanese": "東方紅輝心"},
    2358720: {"schinese": "黑神话：悟空", "tchinese": "黑神話：悟空", "english": "Black Myth: Wukong", "japanese": "黒神話：悟空"},
}

# DLsite /maniax/api/=/product.json, recorded for RJ01055128.
_DLSITE_CODE = "RJ01055128"
_DLSITE_NAMES = {
    "": "返品うさぎ4-私、ミミチューバーになります!?-",
    "zh_CN": "【日文版】退货兔子4-我要成为咪管博主了！？",
    "zh_TW": "【日文版】退貨兔子4-我要成為MimiTuber了！？",
}
_DLSITE_COVER = "//img.dlsite.jp/modpub/images2/work/doujin/RJ01056000/RJ01055128_img_main.jpg"

# Relevant HTML from the 月幕 search response for 十三機兵, with unrelated markup omitted.
_YMGAL_HTML = """
<a class="game-view-card" title="十三支演義~偃月三国伝~" score="0.253302962" href="/ga30761" target="_blank">
    <div class="game-img-wrap">
        <img class="lazy" data-original="https://cdn.ymgal.games/archive/main/2a/2a99a25e075a47159362a638c33052c2.webp">
    </div>
    <div class="game-info">
        <div>
            <h3>十三支演義~偃月三国伝~</h3>
            <div class="subtitle">十三支演义 ～偃月三国传</div>
        </div>
    </div>
</a>
<a class="game-view-card" title="十三支演義～偃月三国伝～２" score="0.202642366" href="/ga33017" target="_blank">
    <div class="game-info">
        <div><h3>十三支演義～偃月三国伝～２</h3></div>
    </div>
</a>
"""


class ScraperTitleProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(metadata_scraper, "_DLSITE_GEO_BLOCKED_UNTIL", 0.0))

    def assert_no_chinese_title(self, candidate):
        self.assertEqual(candidate["title_zh"], "")
        self.assertNotIn("title_zh_kind", candidate)
        self.assertNotIn("title_zh_locale", candidate)

    def test_steam_appid_compares_both_non_chinese_locales(self):
        def get_json(url, *, timeout):
            query = parse_qs(urlsplit(url).query)
            aid, lang = query["appids"][0], query["l"][0]
            return {aid: {"success": True, "data": {"steam_appid": int(aid), "type": "game", "name": _STEAM_NAMES[int(aid)][lang]}}}

        fallback, = steam_scraper.scrape_steam_by_appid("845880", get_json_fn=get_json)
        self.assert_no_chinese_title(fallback)
        self.assertEqual(fallback["original_title"], "Touhou: Scarlet Curiosity")
        self.assertIn("東方紅輝心", fallback["aliases"])

        official, = steam_scraper.scrape_steam_by_appid("2358720", get_json_fn=get_json)
        self.assertEqual(official["title_zh"], "黑神话：悟空")
        self.assertEqual(official["title_zh_kind"], "official")
        self.assertEqual(official["title_zh_locale"], "zh-CN")
        self.assertEqual([(row["text"], row["language"], row["external_id"]) for row in official["title_candidates"]],
                         [("黑神话：悟空", "zh-CN", "2358720"), ("黑神話：悟空", "zh-TW", "2358720")])

        def mismatched_traditional(url, *, timeout):
            response = get_json(url, timeout=timeout)
            if "l=tchinese" in url:
                response["2358720"]["data"]["steam_appid"] = 845880
            return response

        official, = steam_scraper.scrape_steam_by_appid("2358720", get_json_fn=mismatched_traditional)
        self.assertEqual([row["language"] for row in official["title_candidates"]], ["zh-CN"])

    def test_steam_search_matches_localized_names_by_appid(self):
        for term, aid in (("Touhou", 845880), ("Black Myth: Wukong", 2358720)):
            with self.subTest(term=term):
                def get_json(url, *, timeout, aid=aid):
                    lang = parse_qs(urlsplit(url).query)["l"][0]
                    return {"items": [{"id": aid, "name": _STEAM_NAMES[aid][lang]}]}

                candidate, = steam_scraper.fetch_steam_candidates(term, get_json_fn=get_json, header_image_fn=Mock())
                if aid == 845880:
                    self.assert_no_chinese_title(candidate)
                    self.assertIn("東方紅輝心", candidate["aliases"])
                else:
                    self.assertEqual(candidate["title_zh"], "黑神话：悟空")
                    self.assertEqual(candidate["title_zh_kind"], "official")
                    self.assertEqual(candidate["title_zh_locale"], "zh-CN")
                    self.assertEqual([row["language"] for row in candidate["title_candidates"]], ["zh-CN", "zh-TW"])

    def test_steam_search_missing_same_appid_in_japanese_response(self):
        responses = [
            {"items": [{"id": 845880, "name": "東方紅輝心"}]},
            {"items": [{"id": 845880, "name": "Touhou: Scarlet Curiosity"}]},
            {"items": [{"id": 2358720, "name": "黒神話：悟空"}]},
        ]
        candidate, = steam_scraper.fetch_steam_candidates(
            "Touhou", get_json_fn=Mock(side_effect=responses), header_image_fn=Mock(),
        )
        self.assert_no_chinese_title(candidate)
        self.assertTrue(candidate["cover_url"])

    def test_dlsite_chinese_title_uses_same_work_and_records_locale(self):
        for preferred_locale, expected_locale in (("zh_CN", "zh-CN"), ("zh_TW", "zh-TW")):
            with self.subTest(locale=preferred_locale):
                # For the traditional case, substitute a mismatched simplified response.
                def get_json(url, *, timeout, preferred_locale=preferred_locale):
                    locale = parse_qs(urlsplit(url).query).get("locale", [""])[0]
                    code = "RJ01069883" if locale == "zh_CN" and preferred_locale == "zh_TW" else _DLSITE_CODE
                    return [{"workno": code, "work_name": _DLSITE_NAMES[locale], "image_main": {"url": _DLSITE_COVER}}]

                with patch.object(metadata_scraper, "_http_get_json", side_effect=get_json):
                    candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
                self.assertEqual(candidate["title_zh"], _DLSITE_NAMES[preferred_locale].removeprefix("【日文版】"))
                self.assertNotIn(_DLSITE_NAMES[preferred_locale], candidate["aliases"])
                self.assertEqual(candidate["title_zh_locale"], expected_locale)
                self.assertEqual(candidate["title_zh_kind"], "official")
                self.assertEqual(candidate["original_title"], _DLSITE_NAMES[""])
                self.assertEqual(candidate["rj_code"], _DLSITE_CODE)
                self.assertEqual(candidate["cover_url"], "https:" + _DLSITE_COVER)
                expected = ("zh_CN", "zh_TW") if preferred_locale == "zh_CN" else ("zh_TW",)
                self.assertEqual([(row["language"], row["original_text"], row["edition"]) for row in candidate["title_candidates"]],
                                 [(locale.replace("_", "-"), _DLSITE_NAMES[locale], "【日文版】") for locale in expected])

    def test_dlsite_rejects_unchanged_original_and_edition_prefix(self):
        # Synthetic fallback for a kanji-only original, with and without the site's edition label.
        original = [{"workno": _DLSITE_CODE, "work_name": "東方紅輝心"}]
        localized = [{"workno": _DLSITE_CODE, "work_name": "【日文版】東方紅輝心"}]
        with patch.object(metadata_scraper, "_http_get_json", side_effect=[original, localized, original]):
            candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
        self.assert_no_chinese_title(candidate)
        self.assertEqual(candidate["original_title"], "東方紅輝心")

    def test_dlsite_strips_verified_edition_labels_in_chinese_responses(self):
        # Replay the B-1 work_name variants on the recorded product.json response.
        original = [{"workno": _DLSITE_CODE, "work_name": _DLSITE_NAMES[""], "image_main": {"url": _DLSITE_COVER}}]
        for label in ("【英文版】", "【DLsite版】"):
            for locale in ("zh_CN", "zh_TW"):
                with self.subTest(label=label, locale=locale):
                    title = _DLSITE_NAMES[locale].removeprefix("【日文版】")
                    localized = [{"workno": _DLSITE_CODE, "work_name": label + title}]
                    wrong_work = [{"workno": "RJ01069883", "work_name": "【英文版】退货兔子4"}]
                    responses = [original, localized] if locale == "zh_CN" else [original, wrong_work, localized]
                    with patch.object(metadata_scraper, "_http_get_json", side_effect=responses):
                        candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
                    self.assertEqual(candidate["title_zh"], title)
                    self.assertEqual(candidate["title_zh_locale"], locale.replace("_", "-"))
                    self.assertEqual(candidate["title_zh_kind"], "official")
                    self.assertEqual(candidate["original_title"], _DLSITE_NAMES[""])
                    self.assertEqual(candidate["rj_code"], _DLSITE_CODE)
                    self.assertEqual(candidate["cover_url"], "https:" + _DLSITE_COVER)

    def test_dlsite_preserves_title_brackets_and_rejects_english_fallback(self):
        original = [{"workno": _DLSITE_CODE, "work_name": _DLSITE_NAMES[""]}]
        cases = (
            ("【完全版】退货兔子4-我要成为咪管博主了！？", "【完全版】退货兔子4-我要成为咪管博主了！？"),
            ("退货兔子4【DLsite版】", "退货兔子4【DLsite版】"),
            ("【英文版】Return Rabbit 4", ""),
        )
        for work_name, expected_title in cases:
            with self.subTest(title=work_name):
                localized = [{"workno": _DLSITE_CODE, "work_name": work_name}]
                with patch.object(metadata_scraper, "_http_get_json", side_effect=[original, localized, localized]):
                    candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
                self.assertEqual(candidate["title_zh"], expected_title)
                if not expected_title:
                    self.assert_no_chinese_title(candidate)

    def test_dlsite_requires_verifiable_localized_work_number(self):
        original = [{"workno": _DLSITE_CODE, "work_name": _DLSITE_NAMES[""], "image_main": {"url": _DLSITE_COVER}}]
        missing_id = [{"work_name": _DLSITE_NAMES["zh_CN"]}]
        wrong_id = [{"workno": "RJ01069883", "work_name": _DLSITE_NAMES["zh_TW"]}]
        with patch.object(metadata_scraper, "_http_get_json", side_effect=[original, missing_id, wrong_id]):
            candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
        self.assert_no_chinese_title(candidate)
        self.assertEqual(candidate["original_title"], _DLSITE_NAMES[""])
        self.assertEqual(candidate["cover_url"], "https:" + _DLSITE_COVER)

    def test_dlsite_preserves_cover_when_base_work_number_is_unknown(self):
        original = [{"work_name": _DLSITE_NAMES[""], "image_main": {"url": _DLSITE_COVER}}]
        with patch.object(metadata_scraper, "_http_get_json", return_value=original) as get_json:
            candidate, = metadata_scraper.scrape_dlsite(_DLSITE_CODE)
        self.assert_no_chinese_title(candidate)
        self.assertEqual(candidate["cover_url"], "https:" + _DLSITE_COVER)
        get_json.assert_called_once()

    def test_bangumi_explicit_chinese_field_is_community(self):
        # Bangumi v0 search responses. Legacy search carries the same title fields under list.
        rows = [
            {"id": 146598, "name": "十三機兵防衛圏", "name_cn": "十三机兵防卫圈"},
            {"id": 526722, "name": "爆乳保健女教師", "name_cn": ""},
            # Synthetic community field that repeats the kanji-only original.
            {"id": 900001, "name": "東方紅輝心", "name_cn": "東方紅輝心！"},
        ]
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                post = Mock(return_value={} if legacy else {"data": rows})
                get = Mock(return_value={"list": rows})
                translated, original, repeated = vndb_bangumi_scrapers.fetch_bangumi_candidates(
                    "十三機兵防衛圏", post_json_fn=post, get_json_fn=get,
                )
                self.assertEqual(translated["title_zh"], "十三机兵防卫圈")
                self.assertEqual(translated["title_zh_kind"], "community")
                self.assert_no_chinese_title(original)
                self.assertIn("爆乳保健女教師", original["aliases"])
                self.assert_no_chinese_title(repeated)

    def test_vndb_language_tagged_chinese_title_is_community(self):
        # VNDB Kana search for Summer Pockets returns both v20424 and v50957.
        rows = [
            {"id": "v20424", "title": "Summer Pockets", "titles": [{"lang": "zh-Hans", "title": "Summer Pockets"}]},
            {"id": "v50957", "title": "Summer Pockets: Xiari Xuanlan Zhi Zhong",
             "titles": [{"lang": "zh-Hans", "title": "夏日口袋：夏日绚烂之中"}]},
        ]
        fallback, translated = vndb_bangumi_scrapers.fetch_vndb_candidates(
            "Summer Pockets", post_json_fn=Mock(return_value={"results": rows}),
        )
        self.assert_no_chinese_title(fallback)
        self.assertEqual(translated["title_zh"], "夏日口袋：夏日绚烂之中")
        self.assertEqual(translated["title_zh_kind"], "community")
        self.assertEqual([(row["language"], row["external_id"]) for row in translated["title_candidates"]], [("zh-Hans", "v50957")])

    def test_ymgal_uses_subtitle_and_keeps_kanji_original(self):
        with patch.object(extra_scrapers, "_http_get_text_retry", return_value=_YMGAL_HTML):
            translated, original = extra_scrapers.scrape_ymgal("十三機兵")
        self.assertEqual(translated["external_id"], "ga30761")
        self.assertEqual(translated["title_zh"], "十三支演义 ～偃月三国传")
        self.assertEqual(translated["title_zh_kind"], "community")
        self.assertEqual(translated["original_title"], "十三支演義~偃月三国伝~")
        self.assertTrue(translated["cover_url"])
        self.assert_no_chinese_title(original)
        self.assertEqual(original["original_title"], "十三支演義～偃月三国伝～２")
