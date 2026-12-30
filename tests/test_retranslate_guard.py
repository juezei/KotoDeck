"""Single-line proofreading must not publish stale model replies."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from adapters import get_adapter
from core import translator
from core.library.project import Project
from core.library.project_lifecycle import ProjectConflict
from server.routes_translate import handle_project_translate_post


class RetranslateGuardTests(unittest.TestCase):
    src = "Good morning!"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = Project("proofread", projects_dir=root / "projects")
        self.game = root / "A"
        self.game.mkdir()
        second = root / "B"
        second.mkdir()
        self.project.add_or_update_installation(str(self.game), engine="renpy")
        self.other = self.project.add_or_update_installation(str(second), engine="renpy", activate=False)["id"]
        self.editor = Project(self.project.id, projects_dir=root / "projects")
        self.handler = Mock()
        self.overrides = {}
        self.recent = {}

    def retranslate(self, edit):
        pool = self.enterContext(ThreadPoolExecutor(max_workers=1))

        def model(cfg, messages):
            # The other request must be able to finish while the model is waiting.
            pool.submit(edit).result(timeout=5)
            return '[{"id":"0","dst":"早安！"}]'

        settings = dict(protocol="ollama", api_key="", api_base="", model="offline")
        body = dict(src=self.src, old_dst=self.project.get_cached(self.src), prompt_kind="proofread")
        with patch.object(translator, "call_llm", side_effect=model):
            handle_project_translate_post(
                self.handler, self.project, get_adapter("renpy"), str(self.game), "live-retranslate", body,
                load_settings_fn=lambda: settings, live_lock=threading.Lock(), live_recent=self.recent,
                live_overrides=self.overrides,
            )

    def assert_conflict(self, edit):
        with self.assertRaises(ProjectConflict):
            self.retranslate(edit)
        self.handler._send_json.assert_not_called()
        self.assertEqual(self.overrides, {})
        self.assertEqual(self.recent, {})

    def test_switch_back_does_not_revive_old_request(self):
        original = self.project.meta['active_installation_id']

        def switch_back():
            self.editor.activate_installation(self.other)
            self.editor.activate_installation(original)

        self.assert_conflict(switch_back)
        self.assertIsNone(self.project.get_cached(self.src))

    def test_switch_without_cache_change_rejects_late_reply(self):
        self.project.update_cache({self.src: "原译"})
        self.assert_conflict(lambda: self.editor.activate_installation(self.other))
        self.assertEqual(self.project.get_cached(self.src), "原译")

    def test_switch_and_manual_translation_preserves_new_installation_lock(self):
        def edit():
            self.editor.activate_installation(self.other)
            self.editor.update_cache({self.src: "乙版人工译文"}, source="manual", status="locked")

        self.assert_conflict(edit)
        self.assertEqual(self.project.get_cached_entries_page([self.src])[self.src], ("乙版人工译文", True))

    def test_lock_without_text_change_rejects_late_reply(self):
        self.project.update_cache({self.src: "原译"})
        self.assert_conflict(lambda: self.editor.update_cache({self.src: "原译"}, source="manual", status="locked"))
        self.assertEqual(self.project.get_cached_entries_page([self.src])[self.src], ("原译", True))

    def test_concurrent_edit_of_already_locked_line_wins(self):
        self.project.update_cache({self.src: "原译"}, source="manual", status="locked")
        self.assert_conflict(lambda: self.editor.update_cache({self.src: "人工修订"}, source="manual", status="locked"))
        self.assertEqual(self.project.get_cached_entries_page([self.src])[self.src], ("人工修订", True))

    def test_explicit_retranslation_of_unchanged_lock_allows_unrelated_edits(self):
        self.project.update_cache({self.src: "原译"}, source="manual", status="locked")
        self.retranslate(lambda: self.editor.update_cache({"Other": "其他"}, source="manual", status="locked"))
        self.handler._send_json.assert_called_once_with(200, {"ok": True, "src": self.src, "dst": "早安！"})
        self.assertEqual(self.project.get_live_ocr_cache_entry(self.src),
                         {"dst": "早安！", "source": "llm", "status": "reviewed"})
        self.assertEqual(self.overrides[self.project.id][0]["dst"], "早安！")
        self.assertEqual(self.project.get_cached("Other"), "其他")
