"""从真实路由和临时安装目录回放入库身份冲突，核对磁盘中的作品和安装。"""
import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from adapters import detect_adapter
from core import common
from core.library import project
from core.library.batch_scrape import rank_metadata_results_for_project
from core.library.scrape_matcher import evaluate_scrape_candidates
from server import app


class InstallationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        projects = self.root / "projects"
        projects.mkdir()
        self.enterContext(patch.object(common, "PROJECTS_DIR", str(projects)))
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(projects)))
        self.enterContext(patch.object(app, "SETTINGS_PATH", str(self.root / "settings.json")))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def post(self, path, **payload):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {"Content-Type": "application/json", "X-NT-Token": app.API_TOKEN}
            conn.request("POST", "/api/" + path, json.dumps(payload), headers)
            resp = conn.getresponse()
            data = json.loads(resp.read())
            self.assertEqual(resp.status, 200, data)
            return data
        finally:
            conn.close()

    def renpy(self, folder, *, app_id="", config=""):
        game = self.root / folder
        (game / "game").mkdir(parents=True)
        (game / "game/options.rpy").write_text(config, encoding="utf-8")
        if app_id:
            (game / "steam_appid.txt").write_text(app_id, encoding="ascii")
        return str(game)

    def open(self, game, **kwargs):
        return self.post("projects/open", game_dir=game, **kwargs)

    def batch(self, game, **kwargs):
        return self.post("library/batch-open", items=[{"game_dir": game, **kwargs}])

    def digital_sample(self):
        samples = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        sample = samples / "renpy-old-digital"
        if not sample.is_dir():
            self.skipTest("需要 Digital: A Love Story 的授权样本")
        return sample

    def test_digital_outer_launcher_scans_opens_and_extracts_as_renpy(self):
        game = self.root / "renpy-old-digital"
        inner = game / "game"
        shutil.copytree(self.digital_sample() / "game", inner)
        # C-1: the launcher is at the scan root, with the original scripts one level down.
        (inner / "Digital.exe").rename(game / "Digital.exe")
        [scanned] = self.post("projects/scan", root_dir=str(game))["games"]
        path = scanned["game_dir"]
        self.assertEqual((path, scanned["engine"]), (str(game), "renpy"))
        identified = self.post("projects/identify", game_dir=path)
        self.assertEqual(identified["engine"], "renpy")
        self.assertEqual(detect_adapter(path).name, "renpy")

        batch = self.batch(path)
        self.assertEqual((batch["imported"], batch["failed"]), (1, 0), batch)
        [project_id] = batch["touched_ids"]
        opened = self.open(path)["project"]
        self.assertEqual((opened["id"], opened["game_dir"], opened["engine"]), (project_id, path, "renpy"))
        extracted = self.post(f"projects/{project_id}/extract")["project"]
        from tests.extraction_counts import current_count
        self.assertEqual((extracted["engine"], extracted["total_unique"], extracted["translated"]),
                         ("renpy", current_count('renpy-old-digital-outer', 443), 8))

    def test_digital_sample_with_inner_launcher_keeps_its_game_root(self):
        sample = self.digital_sample()
        [scanned] = self.post("projects/scan", root_dir=str(sample))["games"]
        path = scanned["game_dir"]
        self.assertEqual((path, scanned["engine"]), (str(sample / "game"), "renpy"))
        self.assertEqual(self.post("projects/identify", game_dir=path)["engine"], "renpy")
        opened = self.open(path)["project"]
        self.assertEqual((opened["game_dir"], opened["engine"]), (path, "renpy"))
        identified = self.post("projects/identify", game_dir=str(sample))
        self.assertEqual((identified["match_type"], identified["matched_project"]["id"]), ("exact_dir", opened["id"]))
        extracted = self.post(f"projects/{opened['id']}/extract")["project"]
        from tests.extraction_counts import current_count
        self.assertEqual((extracted["total_unique"], extracted["translated"]),
                         (current_count('renpy-old-digital', 323), 2))

    def assert_pending(self, game, kind):
        def snapshot():
            return {p.id: Path(p.meta_path).read_bytes() for p in project.list_project_objects()}

        before = snapshot()
        scan = self.post("projects/scan", root_dir=game)["games"][0]
        self.assertEqual(scan["status"], "upgrade_candidate")
        identified = self.post("projects/identify", game_dir=game)
        for row in (scan, identified):
            self.assertTrue(row["needs_confirm"])
            self.assertFalse(row["auto_merge"])
            self.assertEqual(row["match_type"], kind)
        opened = self.open(game)
        self.assertTrue(opened["need_confirm"])
        self.assertNotIn("project", opened)
        batch = self.batch(game)
        self.assertEqual((batch["imported"], batch["merged"], batch["failed"]), (0, 0, 0))
        self.assertEqual(batch["touched_ids"], [])
        [pending] = batch["pending_confirmations"]
        for row in (scan, identified, opened, pending):
            self.assertEqual(row["match_type"], kind)
            self.assertTrue(row["reason"])
            self.assertEqual(row["candidate_projects"], pending["candidate_projects"])
        self.assertEqual(snapshot(), before)
        return pending

    def test_paper_night_conflicts_and_false_store_link(self):
        from core.library.catalog import get_default_catalog
        from core.library.batch_scrape_helpers import compute_safe_meta_patch
        moon = self.open(self.renpy('Moon Oak', app_id='9990001'))['project']
        self.post(f"projects/{moon['id']}/update-meta", steam_app_id='9990001')
        candidate = dict(source='steam', external_id='9990001', original_title='Moon Oak',
                         cover_url='https://example.org/moon.png', title_zh='月夜橡树', title_zh_kind='official')
        for name, ids in [('Paper Night', ['9990001', '9990002']), ('Wrong link', ['9990001']),
                          ('[RJ555555] Paper Night', ['RJ666666'])]:
            with self.subTest(name=name):
                game = self.renpy(name, config='define config.name = "Paper Night"')
                Path(game, 'README.md').write_text(' '.join('https://store.steampowered.com/app/' + i for i in ids))
                pending = self.batch(game)
                self.assertEqual((pending['merged'], pending['imported']), (0, 0))
                reason = pending['pending_confirmations'][0]['reason']
                for code in ids:
                    self.assertIn(code, reason)
                self.assertIn('README.md', reason)
                self.assertTrue(self.open(game)['need_confirm'])
                self.open(game, force_new=True)
                proj = project.find_project_by_dir(game)
                self.assertIsNone(evaluate_scrape_candidates(proj.meta, [candidate])['best'])
                self.assertEqual(compute_safe_meta_patch(proj, candidate), {'meta_updates': {}, 'cover_url': ''})
                self.assertIsNone(get_default_catalog().record_from_project(proj))
                self.assertFalse(proj.meta['title_zh'])
                self.assertFalse(proj.cover_path())

    def test_menu_never_becomes_title_and_review_respects_manual_clear(self):
        game = self.renpy('Paper Night', config='define config.name = _("Paper Night")')
        path = Path(game, 'game/tl/schinese/options.rpy')
        path.parent.mkdir(parents=True)
        menu = 'old "Start Game"\nnew "开始游戏"\n'
        pair = 'old "Paper Night"\nnew "纸船夜航"\n'
        path.write_text(menu, encoding='utf8')
        first = self.open(game)['project']
        self.assertFalse(first['title_zh'])
        proj = project.Project(first['id'])
        proj.save_meta(title_zh='开始游戏', title_zh_kind='local')
        url = f'projects/{proj.id}/review-identity'
        for text in (menu + pair, pair + menu):
            path.write_text(text, encoding='utf8')
            review = self.post(url)
            self.assertEqual(review['proposed'], '纸船夜航')
        self.post(url, decision='repair', **review)
        self.assertEqual(proj.meta['title_zh'], '纸船夜航')
        self.post(url, decision='undo', **self.post(url))
        self.assertEqual(proj.meta['title_zh'], '开始游戏')
        for value in ('人工译名', ''):
            self.post(f'projects/{proj.id}/update-meta', title_zh=value)
            self.assertFalse(self.post(url)['can_repair'])
            self.assertEqual(proj.meta['title_zh'], value)

    def test_system_json_is_complete_bounded_and_language_aware(self):
        from adapters import installation_titles
        from adapters.titles import SYSTEM_LIMIT
        from core.library.chinese_detector import extract_local_chinese_title
        system = self.root / 'game/data/System.json'
        system.parent.mkdir(parents=True)
        for locale, title, expected in [('ja_JP', '東京幻想', ''), ('', '東京幻想', ''), ('zh_CN', '3D魔方rmmv', '3D魔方rmmv'),
                                        ('zh_TW', '東京幻想', '東京幻想'), ('en_US', '东京幻想', '')]:
            system.write_text(json.dumps(dict(gameTitle=title, locale=locale, padding='a' * 85000)), encoding='utf-8-sig')
            self.assertEqual(installation_titles(str(system.parents[1]), 'rpgmaker')['title'], title)
            self.assertEqual(extract_local_chinese_title(str(system.parents[1]), 'rpgmaker'), expected)
        system.write_bytes(b'{}' + b' ' * (SYSTEM_LIMIT - 2))
        self.assertIn('system', installation_titles(system.parents[1], 'rpgmaker'))
        for raw in [b' ' * (SYSTEM_LIMIT + 1), b'{']:
            system.write_bytes(raw)
            self.assertIn('reason', installation_titles(system.parents[1], 'rpgmaker'))

    def test_peeping_office_worker_scan_batch_confirm_and_rescan(self):
        # #168 的两个实样名称。仅用空引擎标记使隔离目录能经扫盘发现。
        base = self.renpy("Telegram Desktop/Peeping Office Worker")
        update = self.renpy("Telegram Desktop/Peeping Office Worker v1.1.2")
        root = str(Path(base).parent)
        first, second = self.post("projects/scan", root_dir=root)["games"]
        self.assertEqual((first["status"], second["status"]), ("new", "upgrade_candidate"))
        self.assertEqual(second["matched_project_name"], first["name"])
        self.assertFalse(second["matched_project_id"])
        self.assertTrue(second["needs_confirm"])
        self.assertFalse(second["auto_merge"])
        self.assertEqual(project.list_projects(), [])

        items = [dict(game_dir=g["game_dir"], engine=g["engine"], force_new=False) for g in (first, second)]
        result = self.post("library/batch-open", items=items, auto_group_versions=True)
        self.assertEqual((result["imported"], result["merged"], result["failed"]), (1, 0, 0))
        [pending] = result["pending_confirmations"]
        [pid] = result["touched_ids"]
        self.assertEqual((pending["game_dir"], pending["matched_project_id"]), (update, pid))
        self.assertEqual(self.assert_pending(update, "title_alias")["matched_project_id"], pid)
        self.assertEqual(self.batch(update, attach_to_project_id=pid)["merged"], 1)
        [work] = project.list_projects()
        self.assertEqual({i["game_dir"]: i["version"] for i in work["installations"]}, {base: "", update: "1.1.2"})
        self.assertEqual(self.post("library/batch-open", items=items)["skipped"], 2)
        self.assertEqual([g["status"] for g in self.post("projects/scan", root_dir=root)["games"]],
                         ["installed", "installed"])

    def test_peeping_office_worker_version_in_internal_title_only(self):
        # 边界：无社团，目录名不能互相匹配，先导入带版本号的一份。
        base = self.renpy('copies/A', config='define config.name = "Peeping Office Worker"')
        update = self.renpy('copies/B', config='define config.name = "Peeping Office Worker v1.1.2"')
        first, second = self.post("projects/scan", root_dir=str(Path(base).parent))["games"]
        self.assertEqual((first["status"], second["status"]), ("new", "upgrade_candidate"))
        self.assertTrue(second["needs_confirm"])
        self.assertIn("Peeping Office Worker", second["reason"])
        [pid] = self.batch(update)["touched_ids"]  # 只选第二份，预览未选中的安装不能成为归并目标。
        self.assertEqual(self.assert_pending(base, "title_alias")["matched_project_id"], pid)
        self.assertEqual(self.batch(base, force_new=True)["imported"], 1)

    def test_peeping_office_worker_sequel_and_conflicting_app_id(self):
        base = self.renpy("copies/Peeping Office Worker", app_id="9990001")
        self.renpy("copies/Peeping Office Worker 2 v1.1.2")
        self.renpy("copies/Peeping Office Worker v1.1.2", app_id="9990002")
        games = self.post("projects/scan", root_dir=str(Path(base).parent))["games"]
        self.assertEqual([g["status"] for g in games], ["new"] * 3)
        result = self.post("library/batch-open", items=games)
        self.assertEqual((result["imported"], result["merged"], result["pending_confirmations"]), (3, 0, []))

    def test_peeping_office_worker_auto_group_opt_out(self):
        base = self.renpy("copies/Peeping Office Worker")
        self.renpy("copies/Peeping Office Worker v1.1.2")
        games = self.post("projects/scan", root_dir=str(Path(base).parent))["games"]
        self.assertTrue(games[1]["needs_confirm"])
        result = self.post("library/batch-open", items=games, auto_group_versions=False)
        self.assertEqual((result["imported"], result["merged"], result["pending_confirmations"]), (2, 0, []))

    def test_peeping_office_worker_verified_fingerprint_merges_in_one_batch(self):
        # 12 月 23 日接口测试输出 #15 的 Unity 引擎、开发者和归一化产品指纹。
        base = str(self.root / 'copies/Peeping Office Worker')
        update = base + ' v1.1.2'
        for folder in (base, update):
            data = Path(folder) / 'PeepingHG2_Data'
            data.mkdir(parents=True)
            (data / 'app.info').write_text('Horny Doge\nPeepingHG2', encoding='utf-8')
            (Path(folder) / 'UnityPlayer.dll').touch()
        first, second = self.post("projects/scan", root_dir=str(Path(base).parent))["games"]
        self.assertEqual(second['fingerprint'], 'unity:app:hornydoge_peepinghg2')
        self.assertEqual((first["status"], second["status"]), ("new", "upgrade_candidate"))
        self.assertTrue(second["auto_merge"])
        self.assertFalse(second["needs_confirm"])
        result = self.post("library/batch-open", items=[{"game_dir": update}, {"game_dir": base}])
        self.assertEqual((result["imported"], result["merged"], result["pending_confirmations"]), (1, 1, []))
        [work] = result["projects"]
        self.assertEqual((work["game_dir"], work["version_count"]), (update, 2))

    def test_moon_same_engine_only_never_inherits_existing_metadata(self):
        first = self.open(self.renpy("A/[RJ100001] Moon"))["project"]
        self.post(f"projects/{first['id']}/update-meta", developer="Circle A", title_zh="月亮")
        game = self.renpy("B/Moon")
        pending = self.assert_pending(game, "title_alias")
        self.assertEqual(pending["matched_project_id"], first["id"])
        self.assertIn("社团", pending["reason"])
        self.assertEqual(self.batch(game, force_new=True)["imported"], 1)
        second = project.find_project_by_dir(game)
        self.assertNotEqual(first["id"], second.id)
        self.assertFalse(second.meta.get("title_zh"))
        self.assertFalse(second.meta.get("rj_code"))
        self.assertEqual(self.batch(game)["skipped"], 1)

    def test_same_title_from_different_unity_studios_in_one_batch(self):
        games = []
        for dev in ("Circle A", "Circle B"):
            game = self.root / dev / "Moon"
            data = game / "Moon_Data"
            data.mkdir(parents=True)
            (data / "globalgamemanagers").touch()
            (data / "app.info").write_text(dev + chr(10) + "Moon", encoding="utf-8")
            games.append(str(game))
        result = self.post("library/batch-open", items=[{"game_dir": g} for g in games])
        self.assertEqual((result["imported"], result["merged"]), (1, 0))
        [pending] = result["pending_confirmations"]
        self.assertIn("Circle A", pending["reason"])
        self.assertIn("Circle B", pending["reason"])
        self.assertEqual(self.open(games[1], force_new=True)["project"]["developer"], "Circle B")
        self.assertEqual({p.meta["developer"] for p in project.list_project_objects()}, {"Circle A", "Circle B"})

    def test_prey_two_releases_same_title_and_different_studios(self):
        # 发行资料字段回放：Steam 3970（2006）和 480490（2017）。第二份离线副本先缺 AppID。
        original = self.root / "2006" / "Prey"
        reboot = self.root / "2017" / "Prey"
        for folder in (original, reboot):
            folder.mkdir(parents=True)
            (folder / "Prey.exe").touch()
        (original / "steam_appid.txt").write_text("3970", encoding="ascii")
        first = self.open(str(original))["project"]
        self.post(f"projects/{first['id']}/update-meta", developer="Human Head Studios")
        pending = self.batch(str(reboot))
        self.assertEqual((pending["imported"], pending["merged"]), (0, 0))
        self.assertEqual(pending["pending_confirmations"][0]["matched_project_id"], first["id"])
        (reboot / "steam_appid.txt").write_text("480490", encoding="ascii")
        second = self.open(str(reboot))["project"]
        self.post(f"projects/{second['id']}/update-meta", developer="Arkane Studios")
        self.assertEqual(
            {(p["name"], p["developer"], p["steam_app_id"]) for p in project.list_projects()},
            {("Prey", "Human Head Studios", "3970"), ("Prey", "Arkane Studios", "480490")},
        )

    def test_real_unity_samples_in_same_named_folders(self):
        samples = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        games = []
        for sample in ("unity-mono-karlson", "unity-il2cpp-untrust-us"):
            source = samples / sample
            if not source.is_dir():
                self.skipTest("需要 Karlson 和 Untrust Us 的 Unity 样本")
            data = next(source.glob("*_Data"))
            game = self.root / sample / "Moon"
            dest = game / data.name
            dest.mkdir(parents=True)
            for filename in ("app.info", "globalgamemanagers"):
                shutil.copyfile(data / filename, dest / filename)
            games.append(str(game))
        first = self.open(games[0])["project"]
        self.assertEqual((first["engine"], first["developer"]), ("unity", "Dani"))
        pending = self.assert_pending(games[1], "title_alias")
        self.assertIn("BalconyHorse", pending["reason"])
        second = self.open(games[1], force_new=True)["project"]
        self.assertEqual(second["developer"], "BalconyHorse")
        self.assertEqual(len(project.list_projects()), 2)

    def test_title_only_fingerprint_cannot_bypass_confirmation(self):
        config = 'define config.name = "Moon"'
        self.open(self.renpy("A/Moon", config=config))
        self.assert_pending(self.renpy("B/Moon", config=config), "hard_fingerprint")

    def test_same_internal_id_does_not_override_demo_edition(self):
        config = 'define config.save_directory = "studio_moon_project"'
        self.open(self.renpy("A/Moon", config=config))
        demo = self.renpy("B/Moon Demo", config=config)
        self.assertIn("版本类型", self.assert_pending(demo, "hard_fingerprint")["reason"])
        self.assertEqual(self.batch(self.renpy("C/Moon v2.0", config=config))["merged"], 1)

    def test_duplicate_rj_never_falls_through_to_fingerprint_or_title(self):
        first = self.open(self.renpy("A/[RJ100001] Moon"))["project"]
        second = self.open(self.renpy("B/[RJ100001] Moon"), force_new=True)["project"]
        self.open(self.renpy("C/Moon"), force_new=True)
        game = self.renpy("D/[RJ100001] Moon")
        pending = self.assert_pending(game, "ambiguous_ids")
        self.assertFalse(pending["matched_project_id"])
        self.assertIsNone(pending["matched_project"])
        self.assertEqual({p["id"] for p in pending["candidate_projects"]}, {first["id"], second["id"]})
        self.assertIn("RJ100001", pending["reason"])
        self.assertEqual(self.batch(game, attach_to_project_id=second["id"])["merged"], 1)
        self.assertEqual(project.find_project_by_dir(game).id, second["id"])
        self.assertEqual(len(project.Project(first["id"]).get_installations()), 1)
        self.assertEqual(self.batch(game)["skipped"], 1)

    def test_legacy_id_mapping_and_conflicting_new_number(self):
        original = self.open(self.renpy("A/Moon"))["project"]
        # 旧项目只在 external_ids 保存编号。用持久化 API 复原后重新走 HTTP 入库。
        project.Project(original["id"]).save_meta(external_ids={"dlsite": "rj100001", "steam": "111"})
        different = self.renpy("B/[RJ100002] Moon")
        self.assertEqual(self.batch(different)["imported"], 1)
        conflict = self.renpy("C/[RJ100001] Moon", app_id="222")
        [candidate] = self.assert_pending(conflict, "ambiguous_ids")["candidate_projects"]
        self.assertIn("AppID", candidate["conflict_reason"])
        self.assertEqual(self.batch(self.renpy("D/Renamed", app_id="111"))["merged"], 1)

    def test_deleted_selection_never_creates_replacement_project(self):
        self.open(self.renpy("A/[RJ100001] Moon"))
        game = self.renpy("B/[RJ100001] Moon")
        result = self.batch(game, attach_to_project_id="deleted")
        self.assertEqual((result["imported"], result["merged"], result["failed"]), (0, 0, 1))
        self.assertIsNone(project.find_project_by_dir(game))

    def test_split_ids_and_conflicting_second_id_do_not_select_first_project(self):
        a = self.open(self.renpy("A/[RJ100001] Moon"))["project"]
        b = self.open(self.renpy("B/Star", app_id="222"))["project"]
        game = self.renpy("C/[RJ100001] Moon", app_id="222")
        pending = self.assert_pending(game, "ambiguous_ids")
        self.assertIn("222", pending["reason"])
        self.assertEqual({p["id"] for p in pending["candidate_projects"]}, {a["id"], b["id"]})
        self.post(f"projects/{a['id']}/update-meta", steam_app_id="111")
        pending = self.assert_pending(game, "ambiguous_ids")
        [conflict] = [row for row in pending["candidate_projects"] if row["conflict_reason"]]
        self.assertEqual(conflict["id"], a["id"])
        attached = self.open(game, attach_to_project_id=b["id"])
        self.assertEqual(attached["project"]["id"], b["id"])
        self.assertEqual(len(project.list_projects()), 2)

    def test_recorded_dual_id_and_duplicate_steam(self):
        # 《洗脳学園》记录 #43 的真实双编号；故意建立第二条 AppID 归属。
        game = self.renpy("A/[RJ318008] 洗脳学園", app_id="3773380")
        a = self.open(game)["project"]
        self.assertEqual((a["rj_code"], a["steam_app_id"]), ("RJ318008", "3773380"))
        copy = self.renpy("B/[RJ318008] 洗脳学園", app_id="3773380")
        self.assertEqual(self.batch(copy)["merged"], 0)  # 目录标签尚待核对
        from urllib.parse import quote
        self.post(f"projects/{quote(a['id'])}/update-meta", steam_app_id="3773380")
        self.assertEqual(self.batch(copy)["merged"], 1)
        self.open(self.renpy("C/Other", app_id="3773380"), force_new=True)
        pending = self.assert_pending(self.renpy("D/New", app_id="3773380"), "ambiguous_ids")
        self.assertEqual(len(pending["candidate_projects"]), 2)
        self.assertEqual(self.batch(game)["skipped"], 1)

    def test_manual_search_keeps_local_results_in_review(self):
        first = self.open(self.renpy("HOME"))["project"]
        self.post(f"projects/{first['id']}/update-meta", developer="Circle A")
        results = self.post(f"projects/{first['id']}/metadata-search", sources=["local"])["results"]
        self.assertEqual(results[0]["relation"], "uncertain")
        self.assertLess(results[0]["match_score"], 80)


class ManualRankingTests(unittest.TestCase):
    def test_empty_legacy_target_has_no_evidence_of_conflict(self):
        [item] = rank_metadata_results_for_project({}, [{"original_title": "Moon"}])
        self.assertEqual((item["relation"], item["match_score"]), ("uncertain", 50))

    def test_exact_original_and_studio_are_verified_but_other_studio_is_not(self):
        target = {"original_title": "Fallen Brand New World", "developer": "Parthia Kyoudan"}
        candidate = {**target, "original_title": "Fallen / Brand New World", "source": "vndb", "external_id": "v57358"}
        other = {**candidate, "developer": "Circle B", "source": "bangumi", "external_id": "1"}
        same, conflict = rank_metadata_results_for_project(target, [other, candidate])
        self.assertEqual((same["relation"], same["external_id"]), ("same", "v57358"))
        self.assertEqual(conflict["relation"], "conflict")
        self.assertIn("社团", conflict["reasons"][0])

    def test_moon_and_recorded_home_are_not_verified_by_title_alone(self):
        # #25 HOME 的条目号摘自历史封面 URL https://bgm.tv/subject/667509 。
        for candidate in (
            {"source": "bangumi", "original_title": "Moon", "developer": "Circle B"},
            {"source": "bangumi", "original_title": "HOME", "external_id": "667509"},
        ):
            target = {"original_title": candidate["original_title"]}
            [row] = rank_metadata_results_for_project(target, [candidate])
            [preview] = evaluate_scrape_candidates(target, [candidate])["candidates"]
            self.assertEqual(row["relation"], "uncertain")
            self.assertEqual(row["match_score"], preview["score"])
            self.assertLess(row["match_score"], 80)
            self.assertEqual(row["reasons"], preview["reasons"])
            self.assertNotIn("relation", candidate)

    def test_all_candidates_include_cross_conflicts_beyond_six_row_preview(self):
        target = {"original_title": "Moon", "developer": "Circle A"}
        rows = [{**target, "source": "dlsite", "rj_code": "RJ100001", "sample_covers": ["sample"]}]
        rows.extend({**target, "source": "bing_img", "external_id": str(i)} for i in range(7))
        rows.append({**target, "source": "dlsite", "rj_code": "RJ100002"})
        ranked = rank_metadata_results_for_project(target, rows)
        self.assertEqual(len(ranked), 9)
        self.assertEqual([r["relation"] for r in ranked], ["uncertain"] * 7 + ["conflict"] * 2)
        self.assertEqual(ranked[-2]["sample_covers"], ["sample"])
        anchored = rank_metadata_results_for_project({**target, "rj_code": "RJ100001"}, rows)
        self.assertEqual(anchored[0]["relation"], "same")
        self.assertEqual(anchored[0]["match_score"], 100)
        self.assertEqual(anchored[-1]["relation"], "conflict")
