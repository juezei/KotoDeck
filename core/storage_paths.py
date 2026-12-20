"""统一应用数据目录解析。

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
