"""统一应用数据目录解析与旧版 projects/_* 布局自动平滑迁移。

目录划分原则：
- 当 PROJECTS_DIR 末端目录名为 ``projects``（标准安装及隔离数据根目录）时，
  与 ``projects/`` 同级拆分为清晰的职责目录：
    <DATA_ROOT>/
      projects/   仅存放各游戏项目目录（零系统杂项）
      config/     应用配置、智能合集、持久化任务队列
      saves/      游戏存档备份库
      cache/      本地游戏名称库（catalog/）、翻译记忆、批量刮削历史
      logs/       运行轮转日志
- 当单元测试直接传入任意临时目录（非 ``projects`` 结尾）时，
  上述子目录自动落在该临时目录内部，确保测试 100% 隔离不外泄。
"""
import os
import shutil

import core.common as _common


def get_data_root(projects_dir: str | None = None) -> str:
    base = os.path.abspath(projects_dir or _common.PROJECTS_DIR)
    if os.path.basename(base).lower() == "projects":
        return os.path.dirname(base)
    return base


def get_config_dir(projects_dir: str | None = None) -> str:
    return os.path.join(get_data_root(projects_dir), "config")


def get_saves_dir(projects_dir: str | None = None) -> str:
    return os.path.join(get_data_root(projects_dir), "saves")


def get_cache_dir(projects_dir: str | None = None) -> str:
    return os.path.join(get_data_root(projects_dir), "cache")


def get_logs_dir(projects_dir: str | None = None) -> str:
    return os.path.join(get_data_root(projects_dir), "logs")


def get_settings_path(projects_dir: str | None = None) -> str:
    return os.path.join(get_config_dir(projects_dir), "settings.json")


def get_collections_path(projects_dir: str | None = None) -> str:
    return os.path.join(get_config_dir(projects_dir), "smart_collections.json")


def get_task_queue_path(projects_dir: str | None = None) -> str:
    return os.path.join(get_config_dir(projects_dir), "task_queue.json")


def get_catalog_db_path(projects_dir: str | None = None) -> str:
    return os.path.join(get_cache_dir(projects_dir), "catalog", "game_catalog.db")


def get_tm_db_path(projects_dir: str | None = None) -> str:
    return os.path.join(get_cache_dir(projects_dir), "translation_memory.db")


def get_batch_scrape_history_dir(projects_dir: str | None = None) -> str:
    return os.path.join(get_cache_dir(projects_dir), "batch_scrape_history")


def _move_file_if_needed(src: str, dst: str) -> bool:
    if not os.path.isfile(src):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if not os.path.exists(dst):
        shutil.move(src, dst)
        return True
    return False


def _move_sqlite_with_sidecars(src_db: str, dst_db: str) -> bool:
    moved = _move_file_if_needed(src_db, dst_db)
    for suffix in ("-wal", "-shm"):
        if os.path.isfile(src_db + suffix):
            _move_file_if_needed(src_db + suffix, dst_db + suffix)
    return moved


def _merge_move_dir(src_dir: str, dst_dir: str) -> bool:
    if not os.path.isdir(src_dir):
        return False
    if not os.path.exists(dst_dir):
        os.makedirs(os.path.dirname(dst_dir), exist_ok=True)
        shutil.move(src_dir, dst_dir)
        return True
    moved_any = False
    for name in os.listdir(src_dir):
        s_item = os.path.join(src_dir, name)
        d_item = os.path.join(dst_dir, name)
        if not os.path.exists(d_item):
            shutil.move(s_item, d_item)
            moved_any = True
        elif os.path.isdir(s_item) and os.path.isdir(d_item):
            if _merge_move_dir(s_item, d_item):
                moved_any = True
    try:
        if not os.listdir(src_dir):
            os.rmdir(src_dir)
    except OSError:
        pass
    return moved_any


def migrate_legacy_layout(projects_dir: str | None = None) -> dict:
    """将旧版 projects/_* 系统文件/目录平滑迁移至 config/、saves/、cache/、logs/。

    幂等且不覆盖目标目录中已存在的新文件；若旧文件无法移动（如被占用）则静默跳过。
    """
    pdir = os.path.abspath(projects_dir or _common.PROJECTS_DIR)
    migrated: list[str] = []
    if not os.path.isdir(pdir):
        return {"migrated": migrated}

    file_pairs = [
        (os.path.join(pdir, "_settings.json"), get_settings_path(pdir), "config/settings.json"),
        (os.path.join(pdir, "_smart_collections.json"), get_collections_path(pdir), "config/smart_collections.json"),
        (os.path.join(pdir, "_task_queue.json"), get_task_queue_path(pdir), "config/task_queue.json"),
    ]
    for src, dst, label in file_pairs:
        try:
            if _move_file_if_needed(src, dst):
                migrated.append(label)
        except OSError:
            pass

    try:
        if _move_sqlite_with_sidecars(
            os.path.join(pdir, "_translation_memory.db"),
            get_tm_db_path(pdir),
        ):
            migrated.append("cache/translation_memory.db")
    except OSError:
        pass

    dir_pairs = [
        (os.path.join(pdir, "_saves_vault"), get_saves_dir(pdir), "saves/"),
        (os.path.join(pdir, "_catalog"), os.path.join(get_cache_dir(pdir), "catalog"), "cache/catalog/"),
        (os.path.join(pdir, "_batch_scrape_history"), get_batch_scrape_history_dir(pdir), "cache/batch_scrape_history/"),
        (os.path.join(pdir, "_logs"), get_logs_dir(pdir), "logs/"),
    ]
    for src, dst, label in dir_pairs:
        try:
            if _merge_move_dir(src, dst):
                migrated.append(label)
        except OSError:
            pass

    return {"migrated": migrated}
