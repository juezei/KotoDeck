"""专项 C 一期单元测试：翻译质量评分系统、术语一致性检查与三层规则 HTTP 读写。"""
import http.client
import http.server
import json
import shutil
import tempfile
import threading
import unittest

import core.common as common_mod
import core.project as project_mod
from core.translation.qa import compute_quality_summary, run_qa
import server.app as server_app


class TestQaQualityAndRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_qa_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_quality_summary_scoring_and_term_mismatch(self):
        proj = project_mod.Project("qa_score_demo")
        common_mod.save_json(proj.contexts_path, {
            "scenes": [
                {
                    "id": "sc1",
                    "entries": [
                        {"id": "1", "text": "Welcome to Scarlet Academy!"},
                        {"id": "2", "text": "Alice opened the wooden door."},
                        {"id": "3", "text": "Good morning, everyone."},
                    ],
                }
            ]
        })
        common_mod.save_json(proj.ui_path, {"items": []})
        common_mod.save_json(proj.glossary_path, [{"name": "Alice", "zh": "爱丽丝"}])
        common_mod.save_json(proj.terms_path, {"Scarlet Academy": "猩红学院"})
        proj.update_cache(
            {
                "Welcome to Scarlet Academy!": "欢迎来到红学院！",
                "Alice opened the wooden door.": "爱丽丝推开了木门。",
                "Good morning, everyone.": "大家早上好。",
            },
            source="llm",
            return_dict=False,
        )
        proj.update_cache({"Good morning, everyone.": "大家早上好。"}, source="manual", status="locked", return_dict=False)

        rep = run_qa(proj)
        self.assertEqual(rep["counts"].get("term_mismatch"), 1)
        summary = rep["summary"]
        self.assertEqual(summary["total_unique"], 3)
        self.assertEqual(summary["total_checked"], 3)
        self.assertEqual(summary["coverage_pct"], 100.0)
        self.assertEqual(summary["manual_locked_count"], 1)
        self.assertGreater(summary["consistency_issue_pct"], 0)
        self.assertLess(summary["score"], 100)
        self.assertIn(summary["grade"], ("S", "A", "B", "C", "D"))

        perfect = compute_quality_summary(
            total_unique=100,
            total_checked=100,
            missing=0,
            counts={},
            locked_count=10,
        )
        self.assertEqual(perfect["score"], 100)
        self.assertEqual(perfect["grade"], "S")

    def test_http_qa_summary_and_rules_roundtrip(self):
        proj = project_mod.Project("qa_http_demo")
        common_mod.save_json(proj.contexts_path, {"scenes": []})
        common_mod.save_json(proj.ui_path, {"items": [{"id": "u1", "text": "Start Game"}]})
        proj.update_cache({"Start Game": "开始游戏"}, source="manual", status="locked", return_dict=False)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            headers = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}

            # 1) POST /qa 返回 summary
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", f"/api/projects/{proj.id}/qa", body="{}", headers=headers)
            r1 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(r1["summary"]["score"], 100)
            self.assertEqual(r1["summary"]["grade"], "S")

            # 2) GET /qa-issues 返回持久化后的 summary
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", f"/api/projects/{proj.id}/qa-issues?limit=10", headers=headers)
            r2 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(r2["summary"]["grade"], "S")

            # 3) POST/GET /rules 完整往返
            rules_payload = {
                "rules": {
                    "dnt": ["HP", "Scarlet Law"],
                    "pre_replace": [{"src": "teh", "dst": "the", "regex": False}],
                    "post_replace": [{"src": "阁下", "dst": "大人", "regex": False}],
                }
            }
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", f"/api/projects/{proj.id}/rules", body=json.dumps(rules_payload), headers=headers)
            r3 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(r3["rules"]["dnt"], ["HP", "Scarlet Law"])
            self.assertEqual(len(r3["rules"]["pre_replace"]), 1)
            self.assertEqual(len(r3["rules"]["post_replace"]), 1)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
