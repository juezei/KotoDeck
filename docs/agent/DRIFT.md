# 已知文档偏差

[导航](INDEX.md) · [如何核实和消解](MAINTENANCE.md)

截至 2027-01-01，以下实现依据为 `7e71589` 的源码和测试定义。均待原文维护者核对，未变更原规范或程序。只读与本次问题相关的一项。解决后在原项补日期、变更依据和验证结果，保留历史决策。

## D01 引擎分发与词典导入

- [架构第 2.1 和 3 节](../ARCHITECTURE.md) 中的 `detect_engine()` 和 `execute_dict_import()` 在本基点找不到对应定义。用 [detect_adapter / get_adapter](../../adapters/__init__.py) 及 [apply_dict_import](../../core/library/dict_import.py) 定位。
- [导出和导入路由](../../server/routes_translate_export.py)的常规导入走 `update_cache → update_many` 并保护锁定项。`names_only` 和 `polish_base` 另走 [import_any_dict](../../server/project_helpers.py)。不能把 `save_cache → replace_all` 当成常规安全导入步骤。
- 架构表中以下旧测试名已找不到。修正链路时先在对应测试文件核对断言。

| 旧名 | 当前可查用例 |
|---|---|
| `test_preview_is_zero_write` | [test_preview_and_cancel_are_strictly_zero_write](../../tests/test_dict_import_preview.py) |
| `test_apply_creates_snapshot_and_rollback_restores` | [test_snapshot_rollback_restores_cache_locks_context_glossary_and_terms](../../tests/test_dict_import_preview.py) |
| `test_switch_packs_clears_previous_unique_and_keeps_locks` | [test_switch_packs_leaves_zero_residue_and_preserves_manual_and_ocr](../../tests/test_a3_translation_packs.py) |

## D02 隔离目录与存档格式

- [协作规范第 3 节](../COLLABORATION.md)仍列出 `_settings.json`、`_catalog` 和 `_saves_vault`。按 [storage_paths.py](../../core/storage_paths.py) 与 [路径测试](../../tests/test_storage_paths.py) 判断根目录。`--data-dir` 指向名为 `projects` 的目录时，共用资源在其父目录下，否则在传入目录下。并行时分配不同的根目录，检查是否另设存档库。
- [数据模型第 1、2、3 节](../DATA_MODEL.md)混有按项目嵌套目录、`meta.json` 和旧存档路径。当前 [create_backup](../../core/library/saves.py) 直接在备份库写 `<snap_id>.zip`，包内为 `nexttrans_save_meta.json` 和 `files/`。修订前与[存档还原测试](../../tests/test_c2_save_restore_rollback.py)核对，切勿按旧示意图搬动真实存档。
- 同一盘点表未完整列出作品内的 [history.db](../../core/library/version_history.py) 与跨作品的 [translation_memory.db](../../core/library/translation_memory.py) 的表关系。数据范围见[词库页](modules/DICTIONARY.md)，另查[记忆与历史测试](../../tests/test_b4_memory_and_history.py)。

## D03 任务互斥与 HTTP 错误

- [ADR-005](../DECISIONS.md)描述同项目同类型互斥。[start_bg_task](../../server/tasks.py) 对新旧任务都独占且同项目时检查冲突，没有比较任务类型。变更并发策略前先确认期望，补跨类型冲突样例，再决定是否需要新 ADR。
- [任务 Schema](../../contracts/task_contract.schema.json) 的错误表把无效令牌列入 403。[网关](../../server/app.py)对受保护管理请求的鉴权失败返回 401，[运行期路由](../../server/routes_runtime.py)另有 403 分支。接口维护者应按端点核对两端处理与契约基线，保留各自语义，不据表批量改码。

## D04 路由挂接与 CLI

- [协作规范第 2 节](../COLLABORATION.md)仍把新业务路由的挂接点写成 `server/app.py`。当前先查 [route_registry.py](../../server/route_registry.py) 的懒加载和分发链，部分子路由由所属领域的处理函数继续分发。
- [cli.py](../../cli.py) 的 `serve` 帮助仍称启动 Web UI。实际调用 [run_server](../../server/app.py)，`/` 与 `/api/auth/handshake` 返回握手 JSON。桌面界面从 [main.ts](../../desktop/src/main.ts) 启动。以后修改帮助信息时与 ADR-002 核对。

## D05 兼容模块的范围

[仓库入口第 3 节](../../AGENTS.md)对 `core/*.py` 的描述是兼容性要求。当前直接位于 `core/` 的 24 个 Python 文件中，20 个用 `sys.modules` 映射。其余是包入口、[公共逻辑](../../core/common.py)、[数据类型](../../core/models.py)和[目录解析](../../core/storage_paths.py)。评估分组时逐个核实，保留旧路径、同一模块对象和共享锁，查[兼容测试](../../tests/test_module_compatibility.py)及[打包收集](../../build_exe.py)。
