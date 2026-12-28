"""Cover validation, publication failure recovery, and explicit replacement."""

import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from core.library import batch_scrape, cover_storage, metadata_scraper
from core.library.import_hygiene import inspect_cover_quality, normalize_cover_bytes
from core.library.project import Project
from server.routes_project_media import handle_project_media_post


def _image(format="PNG"):
    with io.BytesIO() as buf:
        Image.effect_noise((420, 256), 60).save(buf, format=format)
        return buf.getvalue()


class CoverSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game_dir = self.root / "game"
        self.game_dir.mkdir()
        self.proj = Project("cover_submission", projects_dir=self.root)
        self.old_file = Path(self.proj.dir) / "cover.png"
        self.old_bytes = _image()
        self.old_file.write_bytes(self.old_bytes)
        self.proj.save_meta(
            game_dir=str(self.game_dir), engine="generic", cover=self.old_file.name,
            cover_is_icon=True, cover_source="icon", cover_url_remote="",
        )
        self.url = "https://covers.example.test/game.png"

    def _download(self, raw, **kwargs):
        with patch.object(metadata_scraper, "_urlopen_read", return_value=(raw, "image/png", self.url)):
            return metadata_scraper.download_cover_to_project(self.proj, self.url, **kwargs)

    def _assert_cover_unchanged(self, meta):
        self.assertEqual(self.proj.meta, meta)
        self.assertEqual(self.old_file.read_bytes(), self.old_bytes)
        self.assertEqual(list(Path(self.proj.dir).glob("cover.*")), [self.old_file])
        self.assertFalse(list(Path(self.proj.dir).glob(".cover-*.tmp")))

    def test_identity_change_and_cover_evidence(self):
        def changed(*args, **kwargs):
            self.proj.save_meta(steam_app_id='897220')
            return _image(), 'image/png', self.url
        with patch.object(metadata_scraper, '_urlopen_read', side_effect=changed), self.assertRaises(ValueError):
            metadata_scraper.download_cover_to_project(self.proj, self.url, cover_source='steam')
        self.assertEqual(self.proj.cover_path(), str(self.old_file))
        row = dict(source='steam', external_id='897220', release_id='r71942')
        self._download(_image(), cover_source='manual', candidate=row)
        info = self.proj.meta['cover_evidence']
        self.assertEqual((info['source'], info['method'], info['external_id'], info['release_id']),
                         ('steam', 'manual', '897220', 'r71942'))
        self.assertEqual(len(info['sha256']), 64)

    def test_truncated_pixels_rejected_by_quality_and_online_submission(self):
        raw = self.old_bytes[:100]
        with Image.open(io.BytesIO(raw)) as im:
            self.assertEqual(im.size, (420, 256))
        self.assertEqual(inspect_cover_quality(raw)["reason"], "decode_error")
        meta = self.proj.meta
        for reject_low_quality in (False, True):
            with self.subTest(reject_low_quality=reject_low_quality), self.assertRaises(ValueError):
                self._download(raw, reject_low_quality=reject_low_quality)
            self._assert_cover_unchanged(meta)

    def test_online_publish_failure_leaves_old_bytes_and_metadata(self):
        meta = self.proj.meta
        for owner, method in ((cover_storage.os, "replace"), (self.proj, "save_meta")):
            with self.subTest(method=method):
                with patch.object(owner, method, side_effect=OSError("simulated write error")):
                    with self.assertRaisesRegex(OSError, "simulated write error"):
                        self._download(_image())
                self._assert_cover_unchanged(meta)

    def test_online_publishes_unique_names_and_preserves_only_old_icon(self):
        first = _image()
        first_name = self._download(first, cover_source="steam", preserve_previous=True)
        self.assertRegex(first_name, r"^cover\.[0-9a-f]{32}\.png$")
        self.assertEqual(self.old_file.read_bytes(), self.old_bytes)
        first_file = Path(self.proj.cover_path())
        self.assertEqual(first_file.read_bytes(), first)
        self.assertFalse(self.proj.meta["cover_is_icon"])

        second_name = self._download(_image(), cover_source="steam", preserve_previous=True)
        self.assertRegex(second_name, r"^cover\.[0-9a-f]{32}\.png$")
        self.assertNotEqual(first_name, second_name)
        self.assertEqual(self.proj.meta["cover"], second_name)
        self.assertFalse(first_file.exists())
        self.assertTrue(self.old_file.is_file())

    def test_batch_undo_restores_original_icon_after_manual_title_clear(self):
        # 洗脳学園 RJ318008 的官方主图地址，使用本地生成的图片来检查写盘与撤销。
        url = "https://img.dlsite.jp/modpub/images2/work/doujin/RJ319000/RJ318008_img_main.jpg"
        self.proj.save_meta(original_title="洗脳学園 ~呪人の壺~", rj_code="RJ318008")
        candidate = {"source": "dlsite", "cover_url": url, "title_zh": "洗脑学园 ～咒人之壶～"}

        def finish_download(*args, **kwargs):
            self.proj.save_meta(title_zh="", title_zh_kind="manual", title_zh_source="manual")
            return _image(), "image/png", url

        with (
            patch.object(batch_scrape, "get_default_catalog"),
            patch.object(metadata_scraper, "_urlopen_read", side_effect=finish_download),
        ):
            applied = batch_scrape.apply_batch_scrape_plan(
                {self.proj.id: self.proj}, [{"project_id": self.proj.id, "candidate": candidate}],
                projects_dir=str(self.root),
            )
        self.assertEqual(applied["updated"], 1)
        online_cover = Path(self.proj.cover_path())
        self.assertNotEqual(online_cover, self.old_file)
        result = batch_scrape.undo_batch_scrape(applied["batch_id"], projects_dir=str(self.root))

        self.assertEqual(result["restored"], 1)
        self.assertEqual(self.proj.meta["title_zh"], "")
        self.assertEqual(self.proj.meta["title_zh_kind"], "manual")
        self.assertEqual(self.proj.meta["cover_source"], "icon")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), self.old_bytes)
        self.assertFalse(online_cover.exists())

    def test_late_online_download_protects_manual_cover_and_manual_can_replace(self):
        raw = _image()

        def finish_download(*args, **kwargs):
            self.proj.save_meta(cover_source="manual", cover_is_icon=False)
            return raw, "image/png", self.url

        with patch.object(metadata_scraper, "_urlopen_read", side_effect=finish_download):
            with self.assertRaisesRegex(ValueError, "手动封面"):
                metadata_scraper.download_cover_to_project(self.proj, self.url, cover_source="steam")
        self._assert_cover_unchanged(self.proj.meta)
        self.assertEqual(self.proj.meta["cover_source"], "manual")

        fname = self._download(raw, cover_source="manual")
        self.assertEqual(self.proj.meta["cover"], fname)
        self.assertEqual(self.proj.meta["cover_source"], "manual")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), raw)
        self.assertFalse(self.old_file.exists())

    def test_batch_candidate_cannot_mark_its_download_manual(self):
        url = "https://img.dlsite.jp/modpub/images2/work/doujin/RJ319000/RJ318008_img_main.jpg"
        self.proj.save_meta(original_title="洗脳学園 ~呪人の壺~", rj_code="RJ318008")

        def finish_download(*args, **kwargs):
            self.proj.save_meta(cover_source="manual", cover_is_icon=False)
            return _image(), "image/png", url

        candidate = {"source": "dlsite", "cover_source": " MANUAL ", "cover_url": url}
        with (
            patch.object(batch_scrape, "get_default_catalog"),
            patch.object(metadata_scraper, "_urlopen_read", side_effect=finish_download),
        ):
            applied = batch_scrape.apply_batch_scrape_plan(
                {self.proj.id: self.proj}, [{"project_id": self.proj.id, "candidate": candidate}],
                projects_dir=str(self.root),
            )
        self.assertEqual(applied["updated"], 0)
        self.assertEqual(applied["skipped"], 1)
        self.assertEqual(self.proj.meta["cover_source"], "manual")
        self._assert_cover_unchanged(self.proj.meta)

    def test_steam_thumbnail_lookup_preserves_cover_published_while_waiting(self):
        tiny_url = "https://cdn.example.test/steam/apps/42/capsule_231x87.jpg"
        new_cover = {}

        def publish_while_waiting(*args, **kwargs):
            new_cover["name"] = self._download(_image(), cover_source="dlsite")
            return self.url

        with (
            patch.object(metadata_scraper, "_fetch_steam_header_image", side_effect=publish_while_waiting),
            patch.object(metadata_scraper, "_urlopen_read", return_value=(_image(), "image/png", self.url)),
            self.assertRaisesRegex(ValueError, "封面已更改"),
        ):
            metadata_scraper.download_cover_to_project(self.proj, tiny_url, cover_source="steam")

        self.assertEqual(self.proj.meta["cover"], new_cover["name"])
        self.assertEqual(self.proj.meta["cover_source"], "dlsite")
        self.assertEqual(list(Path(self.proj.dir).glob("cover.*")), [Path(self.proj.cover_path())])

    def test_metadata_apply_can_replace_manual_cover_after_validation(self):
        self.proj.save_meta(cover_source="manual", cover_is_icon=False)
        handler = Mock()
        meta = self.proj.meta
        raw = _image()
        with (
            patch("server.routes_project_media.get_default_catalog"),
            patch.object(metadata_scraper, "_urlopen_read", side_effect=[
                (raw[:100], "image/png", self.url), (raw, "image/png", self.url),
            ]),
        ):
            handle_project_media_post(handler, self.proj, str(self.game_dir), "metadata-apply", {"cover_url": self.url})
            status, body = handler._send_json.call_args.args
            self.assertEqual(status, 200)
            self.assertFalse(body["result"]["cover"])
            self.assertTrue(body["result"]["cover_error"])
            self._assert_cover_unchanged(meta)

            handle_project_media_post(handler, self.proj, str(self.game_dir), "metadata-apply", {"cover_url": self.url})

        status, body = handler._send_json.call_args.args
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["cover"], self.proj.meta["cover"])
        self.assertEqual(body["result"]["cover_error"], "")
        self.assertEqual(self.proj.meta["cover_source"], "manual")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), raw)
        self.assertFalse(self.old_file.exists())

    def test_detail_reextract_keeps_old_cover_until_candidate_publishes(self):
        handler = Mock()
        candidate = self.game_dir / "title.png"
        candidate.write_bytes(self.old_bytes[:6000])
        meta = self.proj.meta
        handle_project_media_post(handler, self.proj, str(self.game_dir), "auto-cover", {})
        self.assertEqual(handler._send_json.call_args.args[0], 400)
        self._assert_cover_unchanged(meta)

        raw = _image()
        candidate.write_bytes(raw)
        self.proj.save_meta(cover_source="manual")
        with self.assertRaisesRegex(ValueError, "手动封面"):
            handle_project_media_post(handler, self.proj, str(self.game_dir), "auto-cover", {})
        self.assertEqual(self.old_file.read_bytes(), self.old_bytes)

        self.proj.save_meta(cover_source="icon", cover_url_remote=self.url)
        with patch.object(self.proj, "save_meta", side_effect=OSError("simulated write error")):
            with self.assertRaises(OSError):
                handle_project_media_post(handler, self.proj, str(self.game_dir), "auto-cover", {})
        self.assertEqual(self.old_file.read_bytes(), self.old_bytes)
        handle_project_media_post(handler, self.proj, str(self.game_dir), "auto-cover", {})
        status, body = handler._send_json.call_args.args
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["cover"], self.proj.meta["cover"])
        self.assertEqual(self.proj.meta["cover_source"], "local")
        self.assertEqual(self.proj.meta["cover_url_remote"], "")
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), raw)
        self.assertFalse(self.old_file.exists())

    def test_local_path_uses_decoded_format_and_rejects_bad_bytes(self):
        handler = Mock()
        candidate = self.game_dir / "image.png"
        raw = _image("JPEG")
        candidate.write_bytes(raw[:100])
        meta = self.proj.meta
        with self.assertRaises(ValueError):
            handle_project_media_post(handler, self.proj, str(self.game_dir), "cover", {"path": str(candidate)})
        self._assert_cover_unchanged(meta)

        candidate.write_bytes(raw)
        handle_project_media_post(handler, self.proj, str(self.game_dir), "cover", {"path": str(candidate)})
        self.assertTrue(self.proj.meta["cover"].endswith(".jpg"))
        self.assertEqual(Path(self.proj.cover_path()).read_bytes(), raw)
        self.assertEqual(normalize_cover_bytes(raw, ".png"), (raw, ".jpg"))
