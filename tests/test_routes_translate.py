"""提取统计字段对齐、缓存失效与 MTool JSON 导出回归测试。"""
import http.server
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from unittest import mock

import core.common as common_mod
import core.library.project as project_mod
import server.app as app_mod
from adapters import RENPY_BUILTIN_ZH, get_adapter
from core.library.analytics import compute_library_analytics
from core.project import Project
from core.translation.budget import estimate_project_translation
from core.translator import translate_project
from server.tasks import get_task


class TestTranslateExtractAndMtoolExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.p1 = mock.patch.object(common_mod, "PROJECTS_DIR", self.projects_dir)
        self.p2 = mock.patch.object(project_mod, "PROJECTS_DIR", self.projects_dir)
        self.p1.start()
        self.p2.start()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app_mod.Handler)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p2.stop()
        self.p1.stop()
        project_mod._EXTRACTED_SRCS_CACHE.clear()
        self.tmp.cleanup()

    def _post(self, path: str, payload: dict):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-NT-Token": app_mod.API_TOKEN,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_renpy_extract_populates_line_count_aliases_and_export_mtool_include_empty(self):
        gdir = os.path.join(self.tmp.name, "ScarletDemo")
        os.makedirs(os.path.join(gdir, "game"), exist_ok=True)
        with open(os.path.join(gdir, "game", "script.rpy"), "w", encoding="utf-8") as f:
            f.write(
                'define a = Character("Alice")\n'
                'label start:\n'
                '    a "Good morning, traveler."\n'
                '    a "Welcome to Scarlet Demo."\n'
            )

        proj = Project("scarlet_demo_001")
        proj.save_meta(name="ScarletDemo", engine="renpy", game_dir=gdir)

        code, body = self._post("/api/projects/scarlet_demo_001/extract", {})
        self.assertEqual(code, 200)
        pstats = body["project"]
        self.assertGreater(pstats["total_unique"], 0)
        self.assertEqual(pstats["total_lines"], pstats["total_unique"])
        self.assertEqual(pstats["translated_lines"], pstats["translated"])

        # export-mtool with include_empty=True exports untranslated strings as src->src
        code2, body2 = self._post(
            "/api/projects/scarlet_demo_001/export-mtool",
            {"include_empty": True},
        )
        self.assertEqual(code2, 200)
        res = body2["result"]
        self.assertTrue(os.path.isfile(res["out"]))
        self.assertGreaterEqual(res["total"], 2)
        with open(res["out"], "r", encoding="utf-8") as fh:
            exported = json.load(fh)
        self.assertEqual(exported.get("Good morning, traveler."), "Good morning, traveler.")
        self.assertEqual(exported.get("Welcome to Scarlet Demo."), "Welcome to Scarlet Demo.")

    def test_legacy_and_verified_official_use_normal_workbench_routes(self):
        game = Path(self.tmp.name) / "OfficialGame"
        (game / "game").mkdir(parents=True)
        (game / "game" / "script.rpy").write_text('label start:\n    "Hello traveler."\n', encoding="utf-8")
        proj = Project("official_routes")
        install = proj.add_or_update_installation(str(game), engine="renpy")
        proj.save_meta(translation_mode="official_zh")
        code, preview = self._post("/api/library/chinese-localization-migration", {"action": "preview"})
        self.assertEqual(code, 200)
        self.assertEqual(preview["legacy_official_count"], 1)
        code, extracted = self._post(f"/api/projects/{proj.id}/extract", {})
        self.assertEqual((code, extracted["project"]["total_lines"]), (200, 1))
        _, reviewed = self._post(f"/api/projects/{proj.id}/chinese-localization", {
            "action": "review", "installation_id": install["id"],
            "has_chinese": True, "source": "official", "evidence": "同版发行说明与内置语言核对",
            "expected_game_dir": str(game),
        })
        self.assertEqual(reviewed["project"]["chinese_localization"]["manual_source"], 'official')
        self.assertIs(reviewed["project"]["chinese_localization"]["has_chinese"], False)
        self.assertEqual(reviewed["project"]["translation_mode"], "auto")
        code, missed = self._post(f"/api/projects/{proj.id}/import-missed", {})
        self.assertEqual((code, missed["result"]["imported"]), (200, 0))
        code, _ = self._post(f"/api/projects/{proj.id}/chinese-localization", {
            "action": "preview", "installation_id": install["id"],
        })
        self.assertEqual(code, 200)
        with mock.patch("server.routes_translate._start_queued_translation", return_value=("task", "queue")) as queue:
            code, queued = self._post(f"/api/projects/{proj.id}/auto-pipeline", {"engine": "google"})
            self.assertEqual((code, queued["task_id"]), (200, "task"))
            self.assertEqual(queue.call_args.args[1], "auto-pipeline")

    def test_real_butterfly_and_witch_house_counts(self):
        """2026-12-26 全面测试报告 #108。仅复制两份游戏归档，在临时目录提取。"""
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES") or "D:/download/KotoDeck测试")
        butterfly = root / "renpy-butterfly-soup/ButterflySoup-2.20-pc/game/archive.rpa"
        witch = root / "rpgvx-witchhouse/Game.rgss2a"
        if not butterfly.is_file() or not witch.is_file():
            self.skipTest("Butterfly Soup 2.20 / Witch House sample archives unavailable")

        def extract(pid, engine, archive, relative_dir):
            game = Path(self.tmp.name) / pid
            target = game / relative_dir
            target.mkdir(parents=True)
            shutil.copyfile(archive, target / archive.name)
            proj = Project(pid)
            proj.save_meta(engine=engine, game_dir=str(game))
            get_adapter(engine).extract(proj, str(game))
            return proj

        soup = extract("butterfly", "renpy", butterfly, "game")
        house = extract("witch_house", "rpgmaker_rgss", witch, ".")
        official = Project("official")
        official_dir = os.path.join(self.tmp.name, "official_install")
        official.save_meta(installations=[{
            "id": "official_copy", "game_dir": official_dir, "engine": "renpy",
            "chinese_localization": {"has_chinese": True, "source": "official", "verified": True},
        }], game_dir=official_dir, hook_installed=True)
        games = [official, soup, house]
        self.assertEqual(compute_library_analytics(games)["overview"]["translated_games"], 2)
        house.update_cache(soup.load_cache(), source="imported")
        for game, expected in ((soup, (5202, 4713, 4718)), (house, (967, 2, 4718))):
            from tests.extraction_counts import current_count
            sample = 'renpy-butterfly-soup' if game is soup else 'rpgvx-witchhouse'
            expected = (current_count(sample, expected[0]), *expected[1:])
            if game is house:
                expected = (expected[0], expected[1] + 1, expected[2])  # Recovered ASCII reaction matches the imported cache.
            stats = game.stats()
            self.assertEqual((stats["total_unique"], stats["translated"], stats["cache_size"]), expected)
        overview = compute_library_analytics(games)["overview"]
        self.assertEqual(overview["translated_games"], 3)
        self.assertEqual(overview["dict_translated_games"], 2)
        for action, total in (("patch", 4718), ("ntpack", 4718), ("renpy-tl", 4718), ("mtool", 4713)):
            with self.subTest(action=action):
                _, body = self._post(f"/api/projects/butterfly/export-{action}", {})
                result = body["result"]
                self.assertEqual(result["matched_extracted_count"], 4713)
                self.assertEqual(result["extra_entries_count"], total - 4713)
                self.assertEqual(result["entries_count"], total)
                self.assertEqual(result["total" if action == "mtool" else "entries"], total)

    def test_export_counts_use_written_entries_and_keep_snapshot_totals(self):
        proj = Project("export_counts")
        proj.save_meta(engine="renpy", game_dir=self.tmp.name)
        common_mod.save_json(proj.contexts_path, {"scenes": [{"entries": [{"text": "Yes"}]}]})
        common_mod.save_json(proj.ui_path, {"items": [{"text": s} for s in ("Yes", "Save", "Hi [mc]", "Skip")]})
        proj.update_cache({"Save": "保存", "Hi [mc]": "你好 [mc]", "Previous version": "旧版"})
        proj.update_cache({"Skip": "跳过"}, source="ocr")
        for action in ("patch", "ntpack", "renpy-tl"):
            with self.subTest(action=action):
                _, body = self._post(f"/api/projects/{proj.id}/export-{action}", {})
                result = body["result"]
                if action == "patch":
                    with zipfile.ZipFile(result["out"]) as archive:
                        written = json.loads(zlib.decompress(archive.read("game/nexttrans_dict.zlib")))
                    written_sources = set(written)
                    self.assertEqual(result["entries"], 3)  # 历史字段只计通过校验的用户词条
                elif action == "ntpack":
                    with zipfile.ZipFile(result["out"]) as archive:
                        entries = json.loads(archive.read("entries.json"))
                        written_sources = {entry["src"] for entry in entries}
                        self.assertEqual(json.loads(archive.read("manifest.json"))["summary"]["entries"], 3)
                    written = entries
                    self.assertEqual(result["entries"], 3)
                else:
                    text = Path(result["out"]).read_text(encoding="utf-8")
                    old_lines = [line for line in text.splitlines() if line.startswith("    old ")]
                    written_sources = {line[9:-1] for line in old_lines}
                    written = old_lines
                    self.assertEqual(result["entries"], len(RENPY_BUILTIN_ZH) + 3)
                extracted = {"Yes", "Save", "Hi [mc]", "Skip"}
                matched = len(extracted & written_sources)
                self.assertEqual(result["entries_count"], len(written))
                self.assertEqual(result["matched_extracted_count"], matched)
                self.assertEqual(result["extra_entries_count"], len(written) - matched)

    def test_mtool_template_separates_missing_sources_and_glossary(self):
        proj = Project("template_counts")
        proj.save_meta(engine="renpy", game_dir=self.tmp.name)
        common_mod.save_json(proj.ui_path, {"items": [{"text": "Save"}, {"text": "Skip"}]})
        common_mod.save_json(proj.glossary_path, [{"name": "Alice", "zh": "爱丽丝"}])
        _, body = self._post(f"/api/projects/{proj.id}/export-mtool", {"include_empty": True})
        result = body["result"]
        self.assertEqual((result["total"], result["translated"], result["missing"]), (3, 0, 2))
        self.assertEqual(result["matched_extracted_count"], 0)
        self.assertEqual(result["untranslated_count"], 2)
        self.assertEqual(result["extra_entries_count"], 1)

    def test_extracted_srcs_cache_invalidates_on_file_update(self):
        proj = Project("cache_inval_001")
        proj.save_meta(name="CacheTest", engine="renpy", game_dir=self.tmp.name)

        # Write >= 32KB contexts so cache activates
        entries = [{"id": f"e{i}", "speaker": "a", "text": f"Unique line {i} " + ("x" * 60)} for i in range(400)]
        dc = {"scenes": [{"scene_id": "s1", "entries": entries}]}
        with open(proj.contexts_path, "w", encoding="utf-8") as f:
            json.dump(dc, f)
        self.assertEqual(proj.stats()["total_lines"], 400)
        self.assertEqual(proj.stats()["total_unique"], 400)

        # Append one more entry with a strictly newer mtime / different size
        time.sleep(0.02)
        entries.append({"id": "e400", "speaker": "a", "text": "Brand new line after update"})
        with open(proj.contexts_path, "w", encoding="utf-8") as f:
            json.dump(dc, f)
        self.assertEqual(proj.stats()["total_lines"], 401)
        self.assertEqual(proj.stats()["total_unique"], 401)

    def test_empty_exports_do_not_write_files(self):
        proj = Project("empty_export")
        proj.save_meta(engine="rpgmaker", game_dir=self.tmp.name)
        with open(proj.ui_path, "w", encoding="utf-8") as stream:
            json.dump({"items": [{"text": "Untranslated text"}]}, stream)
        target = os.path.join(self.tmp.name, "export.out")
        for action in ("export-patch", "export-ntpack", "export-mtool"):
            with self.subTest(action=action), self.assertRaises(urllib.error.HTTPError) as error:
                self._post(f"/api/projects/{proj.id}/{action}", {"out_path": target})
            self.assertEqual(error.exception.code, 400)
            self.assertFalse(os.path.exists(target))

    def test_kag_encoding_retry_from_legacy_project(self):
        proj = Project("legacy_kag")
        game = Path(self.tmp.name) / "KAG"
        data = game / "data"
        data.mkdir(parents=True)
        (data / "first.ks").write_bytes(b"\xc2\xa1test[p]")
        proj.save_meta(engine="kirikiri", game_dir=str(game), last_extract_at=1)
        path = f"/api/projects/{proj.id}/extract"
        with self.assertRaises(urllib.error.HTTPError) as error:
            self._post(path, {"encoding": "unsafe"})
        self.assertEqual(error.exception.code, 400)
        _, first = self._post(path, {})
        self.assertIn("歧义", first["project"]["last_extract_reason"])
        _, retry = self._post(path, {"encoding": "utf-8"})
        self.assertEqual(retry["project"]["extraction_summary"]["state"], "script")
        self.assertEqual(proj.extracted_sources(), ("¡test",))

    def test_background_extract_persists_zero_result_and_blocks_auto(self):
        proj = Project("empty_extract")
        proj.save_meta(engine="rpgmaker", game_dir=self.tmp.name)
        status, body = self._post(f"/api/projects/{proj.id}/extract", {"background": True})
        self.assertEqual(status, 200)
        deadline = time.monotonic() + 5
        task = get_task(body["task_id"])
        while task["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
            task = get_task(body["task_id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        self.assertEqual(task["result"]["project"]["total_lines"], 0)
        self.assertGreater(task["result"]["project"]["last_extract_at"], 0)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self._post(f"/api/projects/{proj.id}/auto-pipeline", {})
        self.assertEqual(error.exception.code, 400)

    def _open_wolf(self):
        game = Path(self.tmp.name) / "Wolf"
        folder = game / "Data" / "Chinese"
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text("一起踏上旅程吧", encoding="utf-8")
        (game / "Data.wolf").touch()
        self.enterContext(mock.patch.object(app_mod, "SETTINGS_PATH", str(Path(self.tmp.name) / "settings.json")))
        _, opened = self._post("/api/projects/open", {"game_dir": str(game)})
        self.assertEqual(opened["project"]["engine"], "wolf")
        return game, Project(opened["project"]["id"])

    def test_wolf_progress_and_deliberately_empty_general_snapshot(self):
        _, proj = self._open_wolf()
        path = f"/api/projects/{proj.id}/extract"
        _, first = self._post(path, {"source_language": "zh"})
        project = first["project"]
        self.assertEqual((project["total_unique"], project["translated"], project["missing"]), (1, 1, 0))
        self.assertEqual(project["wolf_summary"]["skipped_localized"], 0)
        self.assertEqual(project["wolf_summary"]["translation_total"], 1)
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/projects/{proj.id}/estimate",
                                         headers={"X-NT-Token": app_mod.API_TOKEN})
        with urllib.request.urlopen(request, timeout=5) as resp:
            self.assertEqual(json.load(resp)["missing_lines"], project["missing"])
        proj.update_cache({"旅の記録": "旅行记录"}, source="manual", status="locked")
        _, empty = self._post(path, {"source_language": "unlocalized"})
        self.assertFalse(empty["result"]["retained"])
        self.assertEqual(empty["project"]["total_unique"], 0)
        self.assertEqual(proj.extracted_sources(), ())
        self.assertEqual(proj.get_cached("旅の記録"), "旅行记录")
        self.assertEqual(translate_project(proj, {})["total_items"], 0)

    def test_wolf_missing_language_requires_current_confirmation_and_clean_rescan(self):
        game, proj = self._open_wolf()
        path = f"/api/projects/{proj.id}/extract"
        (game / "Data" / "Chinese" / "a.txt").unlink()
        source = game / "Data" / "Japanese" / "a.txt"
        source.parent.mkdir()
        source.write_text("旅に出かけましょう", encoding="utf-8")
        self._post(path, {"source_language": "ja"})
        source.unlink()
        _, auto = self._post(path, {})
        self.assertTrue(auto["result"]["retained"])
        self.assertNotIn("empty_confirmation", auto["result"])
        _, first = self._post(path, {"source_language": "en"})
        self.assertTrue(first["result"]["retained"])
        self.assertEqual(proj.extracted_sources(), ("旅に出かけましょう",))
        confirm = {"source_language": "en", "confirm_empty": first["result"]["empty_confirmation"]}
        with self.assertRaises(urllib.error.HTTPError) as err:
            self._post(path, {**confirm, "source_language": "ko"})
        self.assertEqual(err.exception.code, 400)
        damaged = game / "Data" / "broken.json"
        damaged.write_text("{", encoding="utf-8")
        with self.assertRaises(urllib.error.HTTPError) as err:
            self._post(path, confirm)
        self.assertEqual(err.exception.code, 400)
        _, failed = self._post(path, {"source_language": "en"})
        self.assertTrue(failed["result"]["retained"])
        self.assertNotIn("empty_confirmation", failed["result"])
        damaged.unlink()
        _, latest = self._post(path, {"source_language": "en"})
        with self.assertRaises(urllib.error.HTTPError) as err:
            self._post(path, confirm)
        self.assertEqual(err.exception.code, 400)
        self.assertEqual(proj.extracted_sources(), ("旅に出かけましょう",))
        confirm["confirm_empty"] = latest["project"]["wolf_summary"]["empty_confirmation"]
        _, empty = self._post(path, confirm)
        self.assertFalse(empty["result"]["retained"])
        self.assertEqual(proj.extracted_sources(), ())

    def test_wolf_game_directory_deleted_after_open_is_bad_request(self):
        game, proj = self._open_wolf()
        path = f"/api/projects/{proj.id}/extract"
        self._post(path, {"source_language": "zh"})
        shutil.rmtree(game)
        for background in (False, True):
            with self.assertRaises(urllib.error.HTTPError) as err:
                self._post(path, {"background": background})
            self.assertEqual(err.exception.code, 400)
            with err.exception as resp:
                self.assertIn("重新定位游戏目录", json.load(resp)["error"])
        self.assertEqual(proj.extracted_sources(), ("一起踏上旅程吧",))

    def test_wolf_language_background_counts_and_installation_isolation(self):
        proj = Project("wolf_language")
        game = Path(self.tmp.name) / "Wolf"
        for language, source in (("Japanese", "旅に出かけましょう"), ("Chinese", "一起踏上旅程吧")):
            folder = game / "Data" / language
            folder.mkdir(parents=True)
            (folder / "dialogue.txt").write_text(source, encoding="utf-8")
        (game / "Data" / "MapData.wolf").touch()
        proj.save_meta(engine="wolf", game_dir=str(game))
        path = f"/api/projects/{proj.id}/extract"
        with self.assertRaises(urllib.error.HTTPError) as error:
            self._post(path, {"source_language": ["ja"]})
        self.assertEqual(error.exception.code, 400)

        proj.update_cache({"旅に出かけましょう": "出发吧"}, source="manual", status="locked")
        _, job = self._post(path, {"source_language": "ja", "background": True})
        deadline = time.monotonic() + 5
        task = get_task(job["task_id"])
        while task["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
            task = get_task(job["task_id"])
        self.assertEqual(task["status"], "done", task.get("error"))
        summary = task["result"]["project"]["wolf_summary"]
        self.assertEqual((summary["source_language"], summary["existing_translations"], summary["untranslated"]), ("ja", 1, 0))
        self.assertEqual(proj.extracted_sources(), ("旅に出かけましょう",))
        self.assertEqual(translate_project(proj, {})["reused"], 1)

        _, selected = self._post(path, {"source_language": "zh"})
        self.assertEqual(selected["project"]["wolf_summary"]["existing_translations"], 1)
        self.assertEqual(estimate_project_translation(proj, {})["missing_lines"], 0)
        self.assertEqual(translate_project(proj, {})["total_items"], 0)
        line = {"src": "一起踏上旅程吧", "dst": "一起出发吧"}
        with mock.patch("server.routes_translate.retranslate_single_line", return_value=line) as translate:
            _, response = self._post(f"/api/projects/{proj.id}/live-retranslate", {"src": line["src"]})
            self.assertEqual(response["dst"], line["dst"])
            translate.assert_called_once()

        _, failed = self._post(path, {"source_language": "ko"})
        self.assertTrue(failed["project"]["wolf_summary"]["retained"])
        self.assertEqual(proj.extracted_sources(), ("一起踏上旅程吧",))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self._post(f"/api/projects/{proj.id}/translate", {})
        self.assertEqual(error.exception.code, 400)

        other = Path(self.tmp.name) / "Wolf2"
        other.mkdir()
        (other / "Data.wolf").touch()
        proj.save_meta(game_dir=str(other))
        self.assertEqual(proj.extracted_sources(), ())
        _, empty = self._post(path, {})
        self.assertEqual(empty["project"]["wolf_summary"]["unique_sources"], 0)
        self.assertEqual(proj.get_cached("旅に出かけましょう"), "出发吧")
        proj.save_meta(game_dir=str(game))
        self.assertTrue(proj.stats()["wolf_summary"]["retained"])


if __name__ == "__main__":
    unittest.main()
