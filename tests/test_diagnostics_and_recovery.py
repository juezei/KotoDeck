"""Unit & HTTP tests for F15 diagnostics, log rotation, redaction, retention preview, and recovery drill."""
from __future__ import annotations

import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
import zipfile

import core.common as _common
from core.library import project as _project_mod
from core.library.project import Project
from core.library.saves import create_backup
from core.runtime.diagnostics import (
    compute_storage_stats,
    configure_rotating_logging,
    export_sanitized_diagnostic_bundle,
    preview_backup_retention_cleanup,
    redact_sensitive_text,
    run_recovery_drill,
)
from core.storage_paths import get_settings_path
from server import app as _app


class TestDiagnosticsAndRecovery(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.projects_dir = Path(self._tmp.name) / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(_common, "PROJECTS_DIR", str(self.projects_dir)),
            mock.patch.object(_project_mod, "PROJECTS_DIR", str(self.projects_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        logger = logging.getLogger("kotodeck")
        for h in list(logger.handlers):
            if isinstance(h, RotatingFileHandler):
                logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_log_rotation_and_redacted_diagnostic_bundle_excludes_secrets_paths_and_game_text(self):
        # 1. Configure small rotating log and write enough entries to rotate
        log_file = configure_rotating_logging(str(self.projects_dir), max_bytes=1200, backup_count=2)
        logger = logging.getLogger("kotodeck.test_f15")
        secret_key = "sk-proj-supersecretkey1234567890"
        win_path = r"C:\Users\AlicePlayer\Games\SecretVN\game.exe"
        for i in range(40):
            logger.info("Worker %d failed with api_key=%s at %s", i, secret_key, win_path)

        logs_dir = Path(log_file).parent
        rotated = list(logs_dir.glob("kotodeck.log*"))
        self.assertGreaterEqual(len(rotated), 2)

        # 2. Seed settings with secrets and a project with dialogue/translations
        settings_path = Path(get_settings_path(str(self.projects_dir)))
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(
                {
                    "api_key": secret_key,
                    "custom_prompt": "PRIVATE_PROMPT_TEXT",
                    "webdav_pass": "mySecretWebdavPass99",
                    "save_backup_dir": r"C:\Users\AlicePlayer\Backups\KotoDeck",
                    "llm_profiles": [
                        {"id": "p1", "name": "Main", "api_key": "sk-profile-9876543210abcdef"}
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        proj = Project("vn_privacy_test")
        proj.save_meta(
            name="Private VN",
            engine="renpy",
            game_dir=r"C:\Users\AlicePlayer\Games\SecretVN",
            runtime_token="rt_secret_token_999999",
        )
        secret_dialogue = "秘密のセリフ：主人公の本当の正体は王女様だ！"
        secret_translation = "秘密台词：主角的真实身份其实是公主殿下！"
        proj.update_cache({secret_dialogue: secret_translation}, source="manual", status="locked")
        logger.error("%s %s", secret_dialogue, secret_translation)
        (Path(proj.dir) / "dialogue_contexts.json").write_text(
            json.dumps({"scenes": [{"scene_id": "s1", "entries": [{"text": secret_dialogue}]}]}, ensure_ascii=False),
            encoding="utf-8",
        )

        # 3. Export sanitized diagnostic bundle
        out_zip = Path(self._tmp.name) / "diag_bundle.zip"
        res = export_sanitized_diagnostic_bundle(str(out_zip), projects_dir=str(self.projects_dir))
        self.assertTrue(out_zip.is_file())
        self.assertEqual(res["projects_count"], 1)
        self.assertGreaterEqual(len(res["included_logs"]), 2)

        with zipfile.ZipFile(out_zip, "r") as zf:
            names = set(zf.namelist())
            self.assertIn("diagnostic_report.json", names)
            all_text = "\n".join(zf.read(n).decode("utf-8", errors="replace") for n in names)

        # Must exclude all API keys, passwords, Windows username, and game dialogue/translations
        self.assertNotIn(secret_key, all_text)
        self.assertNotIn("mySecretWebdavPass99", all_text)
        self.assertNotIn("sk-profile-9876543210abcdef", all_text)
        self.assertNotIn("AlicePlayer", all_text)
        self.assertNotIn(secret_dialogue, all_text)
        self.assertNotIn(secret_translation, all_text)
        self.assertNotIn('PRIVATE_PROMPT_TEXT', all_text)
        self.assertNotIn(proj.id, all_text)
        self.assertIn('<USER>', redact_sensitive_text(win_path))
        self.assertTrue(all(n.endswith('.counts.json') for n in res['included_logs']))

    def test_storage_stats_and_backup_retention_preview_does_not_delete(self):
        vault_dir = self.projects_dir / "_saves_vault"
        save_src = Path(self._tmp.name) / "live_saves"
        save_src.mkdir(parents=True)
        (save_src / "slot1.dat").write_bytes(b"SAVE_PAYLOAD_" * 100)

        proj = Project("rpg_save_test")
        proj.save_meta(name="Save Test RPG", engine="rpgmaker", game_dir=str(Path(self._tmp.name) / "rpg"))
        proj.update_cache({"Attack": "攻击", "Defend": "防御"}, source="llm", status="auto")

        snaps = []
        for idx in range(4):
            s = create_backup(proj, str(vault_dir), save_dir=str(save_src), note=f"snap {idx}")
            snaps.append(s)

        # Make oldest two snapshots appear older than 30 days by rewriting zip metadata timestamps
        # and verify retention preview with keep_per_project=2
        preview = preview_backup_retention_cleanup(str(vault_dir), keep_per_project=2, max_age_days=0)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["total_snapshots"], 4)
        self.assertEqual(preview["keep_count"], 2)
        self.assertEqual(preview["delete_count"], 2)
        self.assertGreater(preview["reclaim_bytes"], 0)
        # Dry-run preview must NOT delete any zip files
        self.assertEqual(len(list(vault_dir.glob("*.zip"))), 4)

        stats = compute_storage_stats(str(self.projects_dir), vault_dir=str(vault_dir))
        self.assertGreater(stats["total_bytes"], 0)
        self.assertGreater(stats["sections"]["saves_vault"]["bytes"], 0)
        self.assertEqual(stats["projects"][0]["project_id"], "rpg_save_test")

    def test_concurrent_project_survives_drill(self):
        from concurrent.futures import ThreadPoolExecutor

        def concurrent_save(*args, **kwargs):
            with ThreadPoolExecutor(1) as pool:
                pool.submit(lambda: Project('normal').save_meta(name='normal')).result(timeout=5)
            return create_backup(*args, **kwargs)

        with mock.patch('core.runtime.diagnostics.create_backup', side_effect=concurrent_save):
            self.assertTrue(run_recovery_drill()['ok'])
        self.assertEqual(Project('normal').meta['name'], 'normal')
        self.assertFalse((self.projects_dir / 'drill_recovery_game').exists())

    def test_recovery_drill_and_http_diagnostics_endpoints(self):
        drill = run_recovery_drill()
        self.assertTrue(drill["ok"])
        self.assertTrue(drill["restored_save_ok"])
        self.assertTrue(drill["restored_cache_ok"])

        # HTTP endpoint smoke test
        vault = Path(self._tmp.name) / 'custom'
        slot = Path(self._tmp.name) / 'slot'
        slot.mkdir()
        (slot / 'save').write_bytes(b'data')
        create_backup(Project('custom'), str(vault), save_dir=str(slot))
        self.enterContext(mock.patch.object(_app, '_load_settings', return_value={'save_backup_dir': str(vault)}))
        srv = _app.http.server.ThreadingHTTPServer(("127.0.0.1", 0), _app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": _app.API_TOKEN, "Content-Type": "application/json"}

            conn.request("GET", "/api/diagnostics/storage", headers=headers)
            r1 = conn.getresponse()
            body1 = json.loads(r1.read().decode("utf-8"))
            self.assertEqual(r1.status, 200)
            self.assertIn("sections", body1)
            self.assertEqual(body1['sections']['saves_vault']['files'], 1)

            conn.request("GET", "/api/diagnostics/retention-preview?keep_per_project=3", headers=headers)
            r2 = conn.getresponse()
            body2 = json.loads(r2.read().decode("utf-8"))
            self.assertEqual(body2['total_snapshots'], 1)
            self.assertEqual(r2.status, 200)
            self.assertTrue(body2["dry_run"])

            conn.request("POST", "/api/diagnostics/recovery-drill", body="{}", headers=headers)
            r3 = conn.getresponse()
            body3 = json.loads(r3.read().decode("utf-8"))
            self.assertEqual(r3.status, 200)
            self.assertTrue(body3["ok"])
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
