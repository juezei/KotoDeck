"""验证统一数据目录细分（projects/config/saves/cache/logs）与旧版 projects/_* 自动平滑迁移。"""
import os
import tempfile
import unittest
from pathlib import Path

from core.storage_paths import (
    get_batch_scrape_history_dir,
    get_catalog_db_path,
    get_collections_path,
    get_config_dir,
    get_logs_dir,
    get_saves_dir,
    get_settings_path,
    get_task_queue_path,
    get_tm_db_path,
    migrate_legacy_layout,
)


class TestStoragePaths(unittest.TestCase):
    def test_sibling_layout_when_ending_with_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir = str(root / "projects")
            self.assertEqual(Path(get_config_dir(pdir)), root / "config")
            self.assertEqual(Path(get_saves_dir(pdir)), root / "saves")
            self.assertEqual(Path(get_logs_dir(pdir)), root / "logs")
            self.assertEqual(Path(get_settings_path(pdir)), root / "config" / "settings.json")
            self.assertEqual(Path(get_collections_path(pdir)), root / "config" / "smart_collections.json")
            self.assertEqual(Path(get_task_queue_path(pdir)), root / "config" / "task_queue.json")
            self.assertEqual(Path(get_catalog_db_path(pdir)), root / "cache" / "catalog" / "game_catalog.db")
            self.assertEqual(Path(get_tm_db_path(pdir)), root / "cache" / "translation_memory.db")
            self.assertEqual(Path(get_batch_scrape_history_dir(pdir)), root / "cache" / "batch_scrape_history")

    def test_isolated_layout_for_custom_temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "isolated_dir"
            self.assertEqual(Path(get_settings_path(str(iso))), iso / "config" / "settings.json")
            self.assertEqual(Path(get_saves_dir(str(iso))), iso / "saves")
            self.assertEqual(Path(get_logs_dir(str(iso))), iso / "logs")

    def test_migrate_legacy_layout_moves_all_underscore_items_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir = root / "projects"
            (pdir / "game_abc123").mkdir(parents=True)
            (pdir / "game_abc123" / "meta.json").write_text('{"id":"game_abc123"}', encoding="utf-8")
            (pdir / "_settings.json").write_text('{"model":"deepseek"}', encoding="utf-8")
            (pdir / "_smart_collections.json").write_text('{"collections":[]}', encoding="utf-8")
            (pdir / "_task_queue.json").write_text('{"items":[]}', encoding="utf-8")
            (pdir / "_translation_memory.db").write_bytes(b"SQLite format 3\x00")
            (pdir / "_saves_vault" / "game_abc123").mkdir(parents=True)
            (pdir / "_saves_vault" / "game_abc123" / "snap.zip").write_bytes(b"PK")
            (pdir / "_catalog").mkdir(parents=True)
            (pdir / "_catalog" / "game_catalog.db").write_bytes(b"CAT")
            (pdir / "_batch_scrape_history").mkdir(parents=True)
            (pdir / "_batch_scrape_history" / "h1.json").write_text("{}", encoding="utf-8")
            (pdir / "_logs").mkdir(parents=True)
            (pdir / "_logs" / "kotodeck.log").write_text("ok", encoding="utf-8")

            res = migrate_legacy_layout(str(pdir))
            self.assertGreaterEqual(len(res["migrated"]), 8)

            # projects/ 仅保留真实游戏项目，零 _* 杂项
            self.assertEqual(os.listdir(pdir), ["game_abc123"])
            self.assertEqual((root / "config" / "settings.json").read_text(encoding="utf-8"), '{"model":"deepseek"}')
            self.assertTrue((root / "config" / "smart_collections.json").is_file())
            self.assertTrue((root / "config" / "task_queue.json").is_file())
            self.assertTrue((root / "saves" / "game_abc123" / "snap.zip").is_file())
            self.assertTrue((root / "cache" / "catalog" / "game_catalog.db").is_file())
            self.assertTrue((root / "cache" / "translation_memory.db").is_file())
            self.assertTrue((root / "cache" / "batch_scrape_history" / "h1.json").is_file())
            self.assertTrue((root / "logs" / "kotodeck.log").is_file())

            # 二次调用完全幂等
            res2 = migrate_legacy_layout(str(pdir))
            self.assertEqual(res2["migrated"], [])


if __name__ == "__main__":
    unittest.main()
