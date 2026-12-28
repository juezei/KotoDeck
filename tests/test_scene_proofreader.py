"""专项 C 二期单元测试：场景上下文校对器（场景汇总、前后句提取、上下文覆盖层优先级与 HTTP 接口）。"""
import http.client
import http.server
import json
import shutil
import tempfile
import threading
import unittest

import core.common as common_mod
import core.project as project_mod
from core.translation.qa import run_qa
import server.app as server_app
from server.project_helpers import get_scene_entries, list_project_scenes, search_entries


class TestSceneProofreader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_scene_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scene_list_entries_context_override_and_locked_filter(self):
        proj = project_mod.Project("scene_demo")
        proj.save_meta(engine="renpy", name="Scene Demo")
        common_mod.save_json(proj.contexts_path, {
            "scenes": [
                {
                    "id": "ch1_intro",
                    "file": "script.rpy",
                    "label": "第一章 · 开场",
                    "entries": [
                        {"id": "e1", "speaker": "Alice", "type": "dialogue", "text": "Good morning!"},
                        {"id": "e2", "speaker": "Bob", "type": "dialogue", "text": "Run!"},
                        {"id": "e3", "speaker": "", "type": "narration", "text": "The bell rang."},
                    ],
                },
                {
                    "id": "ch2_battle",
                    "file": "battle.rpy",
                    "label": "第二章 · 战斗",
                    "entries": [
                        {"id": "e4", "speaker": "Bob", "type": "dialogue", "text": "Run!"},
                    ],
                },
            ]
        })
        common_mod.save_json(proj.ui_path, {"items": []})
        proj.update_cache(
            {
                "Good morning!": "早安！",
                "Run!": "快跑！",
            },
            source="llm",
            return_dict=False,
        )
        proj.update_cache({"Good morning!": "早安！"}, source="manual", status="locked", return_dict=False)
        run_qa(proj)

        # 1) search_entries 的 locked 过滤应准确返回人工锁定条目
        locked_res = search_entries(proj, "", "locked", 1, 50)
        self.assertEqual(locked_res["total"], 1)
        self.assertEqual(locked_res["items"][0]["src"], "Good morning!")
        self.assertTrue(locked_res["items"][0]["locked"])

        # 2) list_project_scenes 汇总场景统计
        sc_list = list_project_scenes(proj)
        self.assertEqual(sc_list["total"], 2)
        self.assertEqual(sc_list["scenes"][0]["total"], 3)
        self.assertEqual(sc_list["scenes"][0]["translated"], 2)

        # 3) get_scene_entries 携带前句/后句，并支持上下文覆盖层优先于全局译文
        ev0 = get_scene_entries(proj, 0)
        row_run = ev0["items"][1]
        self.assertEqual(row_run["speaker"], "Bob")
        self.assertEqual(row_run["prev_src"], "Good morning!")
        self.assertEqual(row_run["next_src"], "The bell rang.")
        self.assertEqual(row_run["dst"], "快跑！")
        self.assertFalse(row_run["has_context_override"])

        # 为 ch1_intro 的 "Run!" 写入上下文专属译文，不应影响 ch2_battle 的 "Run!"
        proj.update_context_cache([{
            "src": "Run!",
            "dst": "快撤！",
            "speaker": "Bob",
            "scene_id": "ch1_intro",
            "prev_src": "Good morning!",
            "next_src": "The bell rang.",
            "context_hash": row_run["context_hash"],
        }], source="manual", status="locked", respect_locked=False)

        ev0_after = get_scene_entries(proj, 0)
        ev1_after = get_scene_entries(proj, 1)
        self.assertEqual(ev0_after["items"][1]["dst"], "快撤！")
        self.assertTrue(ev0_after["items"][1]["has_context_override"])
        self.assertTrue(ev0_after["items"][1]["locked"])
        self.assertEqual(ev1_after["items"][0]["dst"], "快跑！")
        self.assertFalse(ev1_after["items"][0]["has_context_override"])

    def test_http_scenes_and_scene_entries_endpoints(self):
        proj = project_mod.Project("scene_http")
        proj.save_meta(engine="renpy")
        common_mod.save_json(proj.contexts_path, {
            "scenes": [
                {
                    "id": "sc_a",
                    "file": "a.rpy",
                    "label": "Scene A",
                    "entries": [{"id": "1", "speaker": "Hero", "text": "Hello world"}],
                }
            ]
        })
        common_mod.save_json(proj.ui_path, {"items": []})
        proj.update_cache({"Hello world": "你好世界"}, return_dict=False)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            headers = {"X-NT-Token": server_app.API_TOKEN}
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", f"/api/projects/{proj.id}/scenes", headers=headers)
            r1 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(r1["total"], 1)
            self.assertEqual(r1["scenes"][0]["label"], "Scene A")

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", f"/api/projects/{proj.id}/scene-entries?scene_index=0", headers=headers)
            r2 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(len(r2["items"]), 1)
            self.assertEqual(r2["items"][0]["dst"], "你好世界")
        finally:
            srv.shutdown()
            srv.server_close()


    def test_workbench_queries_never_load_full_cache_and_preserve_over_5000_context_entries(self):
        from unittest.mock import patch
        from core.cache_store import compute_context_hash

        proj = project_mod.Project("scale_no_full_load")
        proj.save_meta(engine="renpy", name="Scale Demo")
        common_mod.save_json(proj.contexts_path, {
            "scenes": [
                {
                    "id": "sc_target",
                    "file": "s0.rpy",
                    "label": "Target Scene",
                    "entries": [
                        {"id": "e1", "speaker": "Alice", "type": "dialogue", "text": "Hello %s!"},
                        {"id": "e2", "speaker": "Bob", "type": "dialogue", "text": "Untranslated line"},
                    ],
                }
            ]
        })
        common_mod.save_json(proj.ui_path, {"items": []})
        proj.update_cache({"Hello %s!": "你好 %s！"}, source="manual", status="locked", return_dict=False)

        # 插入最早的一条目标场景上下文覆盖译文，随后再插入 5,100 条其他场景上下文记录（超过旧版 limit=5000）
        target_hash = compute_context_hash(
            "Hello %s!", speaker="Alice", scene_id="sc_target", prev_src="", next_src="Untranslated line", engine="renpy"
        )
        proj.update_context_cache([{
            "src": "Hello %s!",
            "dst": "上下文专属：你好 %s！",
            "speaker": "Alice",
            "scene_id": "sc_target",
            "prev_src": "",
            "next_src": "Untranslated line",
            "context_hash": target_hash,
        }], source="manual", status="locked", respect_locked=False)
        bulk_ctx = [
            {
                "src": f"Noise {i}",
                "dst": f"噪声 {i}",
                "speaker": "NPC",
                "scene_id": "sc_other",
                "context_hash": f"noise_hash_{i:05d}",
            }
            for i in range(5100)
        ]
        proj.update_context_cache(bulk_ctx, source="llm", status="auto", respect_locked=False)

        # 强制断言三类工作台查询全程 0 次调用整表 load_cache()
        with patch.object(proj, "load_cache", side_effect=AssertionError("禁止调用整表 load_cache")):
            p_all = search_entries(proj, "", "all", 1, 50)
            self.assertEqual(p_all["total"], 2)
            self.assertTrue(p_all["items"][0]["locked"])

            p_pct = search_entries(proj, "%s", "translated", 1, 50)
            self.assertEqual(p_pct["total"], 1)
            self.assertEqual(p_pct["items"][0]["dst"], "你好 %s！")

            p_untr = search_entries(proj, "", "untranslated", 1, 50)
            self.assertEqual(p_untr["total"], 1)
            self.assertEqual(p_untr["items"][0]["src"], "Untranslated line")

            sc_res = list_project_scenes(proj)
            self.assertEqual(sc_res["scenes"][0]["translated"], 1)

            ev = get_scene_entries(proj, 0)
            self.assertEqual(ev["items"][0]["dst"], "上下文专属：你好 %s！")
            self.assertTrue(ev["items"][0]["has_context_override"])

        # 修改 contexts_path 后 mtime/size 缓存必须立即自动失效并读到新条目
        common_mod.save_json(proj.contexts_path, {
            "scenes": [
                {
                    "id": "sc_target",
                    "file": "s0.rpy",
                    "label": "Target Scene",
                    "entries": [
                        {"id": "e1", "speaker": "Alice", "type": "dialogue", "text": "Hello %s!"},
                        {"id": "e2", "speaker": "Bob", "type": "dialogue", "text": "Untranslated line"},
                        {"id": "e3", "speaker": "Carol", "type": "dialogue", "text": "Brand new line"},
                    ],
                }
            ]
        })
        self.assertEqual(search_entries(proj, "", "all", 1, 50)["total"], 3)
        common_mod.save_json(proj.ui_path, {
            "items": [{"file": "screens.rpy", "id": "screens.rpy:3", "type": "ui_ts", "text": "Save game"}]
        })
        ui_page = search_entries(proj, "", "all", 1, 50, file_filter="screens.rpy", kind="ui", scene="界面")
        self.assertEqual(ui_page["total"], 1)
        self.assertEqual(ui_page["items"][0]["src"], "Save game")
        self.assertEqual(ui_page["items"][0]["position"], "screens.rpy:3")

if __name__ == "__main__":
    unittest.main()
