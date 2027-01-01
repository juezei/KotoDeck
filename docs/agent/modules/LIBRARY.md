# 游戏库、身份与安装

[导航](../INDEX.md) · [数据归属](../../DATA_MODEL.md) · [ADR-006、010、013](../../DECISIONS.md)

## 同一游戏为什么会出现多张卡

先确认用户要合并展示、关联另一份安装，还是替换路径。三种操作影响的数据不同。

| 对象 | 如何定位 | 变更影响 |
|---|---|---|
| 作品项目 `project_id` | [Project](../../../core/library/project.py) 的目录与 `meta.json` | 一个项目可以有多个安装，共用项目词库。重定位要保留项目身份，不能按新路径重建整套资产 |
| 安装 `installation.id` | [ProjectInstallations](../../../core/library/installations.py) 的 `active_installation_id`、`extraction_paths` | 原文、审计、运行期来源按安装绑定。切换或替换要核对激活项和 `installation_revision`，防止旧请求迟到覆盖 |
| 名称库 `work_id` | [GameCatalog](../../../core/library/catalog.py) 与 [迁移定义](../../../core/library/storage_migration.py) | 全库 `game_catalog.db` v3。`catalog_aliases` 和 `catalog_external_ids` 通过 `game_id` 关联 `catalog_games.id`。重名或商店编号冲突需复核 |
| 展示卡组 | [work_groups.py](../../../core/library/work_groups.py) 的 `reconcile` 和 `plan_group_removal` | `_work_groups.json` 记录主从卡。成员各有项目和词库，移除、恢复、彻删要分别验证 |

## 从操作追到写入

1. [LibraryView](../../../desktop/src/views/LibraryView.vue) 单个打开走 [openProject](../../../desktop/src/api/projects.ts) → `POST /api/projects/open`。[ScanModal](../../../desktop/src/components/ScanModal.vue) 扫盘先走 `/api/projects/scan`，选定后走 `/api/library/batch-open`。两个写入口在 [route_registry.py](../../../server/route_registry.py) 共用导入锁。
2. [单个入口](../../../server/routes_projects.py) 与 [批量入口](../../../server/routes_library.py) 都要查。[identity.py](../../../core/library/identity.py) 中 `scan_games_root`、`match_existing_project` 结合本地证据和指纹找候选。[merge_guard.py](../../../core/library/merge_guard.py) 处理续作、编号和匹配风险。关联时看 [check_selection](../../../core/library/installation_review.py)，新建看 `open_or_create_project`，替换看 [replace_active_installation](../../../core/library/project_relocation.py)。
3. 卡面或译名异常从 [routes_project_media.py](../../../server/routes_project_media.py) 反查。[metadata_scraper.py](../../../core/library/metadata_scraper.py) 包含 DLsite、Steam、VNDB、Bangumi 等外部查询。[metadata_selection.py](../../../core/library/metadata_selection.py) 核对发行版与来源，[cover_storage.py](../../../core/library/cover_storage.py) 检查封面是否受保护。批量流程分[预览与应用](../../../core/library/batch_scrape.py)、[历史与撤销](../../../core/library/batch_scrape_history.py)。后来的人工确认必须保留。
4. 作品移出和恢复从 [routes_trash.py](../../../server/routes_trash.py) 查 [project_lifecycle.py](../../../core/library/project_lifecycle.py)。彻删另查 [project_purge.py](../../../core/library/project_purge.py)。调研时只读源码，直接构造 `Project` 可能创建目录、恢复日志和迁移元数据。

## 改动时联查

- 安装切换会影响[原文快照](EXTRACTION.md)、[续传绑定](TRANSLATION.md)和[运行期观察](RUNTIME.md)。查 [身份冲突](../../../tests/test_identity_merge_guard.py)、[安装快照](../../../tests/test_installation_snapshots.py)、[卡组生命周期](../../../tests/test_work_group_lifecycle.py)。
- 中文有无与译名可信度是两个维度。核对 [来源确认](../../../core/library/chinese_localization.py)、[批量撤销](../../../tests/test_batch_cover_recovery.py)、[译名证据](../../../tests/test_scraper_title_provenance.py) 和 [安装交互](../../../desktop/tests/unit/installationIdentity.test.ts)。
