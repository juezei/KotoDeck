"""验证统一数据目录细分（projects/config/saves/cache/logs）与测试临时目录隔离。"""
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


if __name__ == "__main__":
    unittest.main()
