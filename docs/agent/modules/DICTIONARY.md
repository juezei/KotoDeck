# 词库、译文包与数据恢复

[导航](../INDEX.md) · [存储规范](../../DATA_MODEL.md) · [性能门槛](../../PERFORMANCE_BASELINE.md) · [ADR-003、005、008、013](../../DECISIONS.md) · [导入说明偏差](../DRIFT.md#d01-引擎分发与词典导入)

## 先判断读写的是哪份数据

| 位置 | 职责与实际入口 |
|---|---|
| 作品目录 `cache.db` v2 | [CacheStore](../../../core/library/cache_store.py) 的 `entries` 以精确原文 `src` 为主键，`context_entries` 以 `context_hash` 为主键。上下文包含引擎、语言、场景、人物和前后句。`resolve_translation` 依次取锁定上下文、锁定全局、自动上下文、自动全局，最后未命中 |
| 作品目录 `history.db` | [version_history.py](../../../core/library/version_history.py) 的 `batches`、`revisions` 以 `batch_id` 关联，供已记录修订的差异比较及逐句或整批撤销。改写入口时检查是否记录历史 |
| 数据根 `cache/translation_memory.db` | [translation_memory.py](../../../core/library/translation_memory.py) 的 `tm_entries` 按作品、系列、全局检索候选。经 [routes_memory.py](../../../server/routes_memory.py) 预览和应用。这里只存产品译文记忆，开发协作知识保存在仓库 Markdown |
| 作品目录 `translation_packs/` | [pack_state.py](../../../core/library/pack_state.py) 管理 `registry.json`、各包内容和激活前基线。与外部 `.ntpack` 交换文件分开处理 |

[Project](../../../core/library/project.py) 组合安装与词库能力。[get_cache_lock](../../../core/library/project_cache.py) 按规范化项目 ID 共享进程内可重入锁，`write_scope` 同时检查项目仍有效。并行进程须隔离数据目录。保留 [core/project.py](../../../core/project.py) 等同对象映射，避免分组时拆散锁或使旧补丁路径失效。

## 导入、切换与恢复

1. [ExistingTranslationPanel](../../../desktop/src/views/workbench/ExistingTranslationPanel.vue) → [dictImport.ts](../../../desktop/src/api/dictImport.ts) → [routes_translate.py](../../../server/routes_translate.py) → [routes_translate_export.py](../../../server/routes_translate_export.py)。`import-dict-preview` 进入 [preview_dict_import](../../../core/library/dict_preview.py)。常规 `import-dict` 进入 [apply_dict_import](../../../core/library/dict_import.py)，重算预览，核对传入的令牌和指纹。过期返回 409 及新预览。默认在有变化时先建快照，再用 `CrossMediaJournal` 保护跨介质写入。
2. 常规路径 `update_cache → update_many` 显式指定 `respect_locked=True`。底层默认值不同，另有 `save_cache → replace_all` 全量路径。`reuse_mtool` 影响来源与安装复用设置，合并后仍走同一词库。定位漏翻时联查[翻译范围](TRANSLATION.md)。
3. [切换译文包](../../../server/routes_packs.py) → [activate_translation_pack](../../../core/library/translation_packs.py) → `pack_transaction / enable_pack` → `apply_pack_entries`。核对个人修改、OCR 词条和停用时的基线恢复。已挂载时另查 [sync_mounted_hook](../../../core/runtime/mount_sync.py) 的结果。
4. [import_ntpack](../../../core/library/packaging.py) 区分 `merge`、`overwrite` 和 `restore`。完整恢复需明确确认与完整快照，先另存备份。`.ntpack` 不涵盖游戏存档。迁移看 [storage_migration.py](../../../core/library/storage_migration.py)，注意高版本拒写、升级前备份和中断恢复。
5. `export-mtool` 和 [cli.py](../../../cli.py) 共用 [export_counts.export_mtool](../../../core/library/export_counts.py)。自定义路径须在游戏目录外。Godot 与 RGSS 的适配器返回 `skipped` 时，外层仍可按原文快照导出。核对[导出统计](../../../tests/test_routes_translate.py)与[共用导出用例](../../../tests/test_adapter_mtool.py)，区分已译、待译模板和额外条目。

**验证入口**　[预览零写入与过期](../../../tests/test_dict_import_preview.py) · [译文包切换及失败回滚](../../../tests/test_a3_translation_packs.py) · [并发导入与恢复](../../../tests/test_import_recovery.py) · [迁移与归属](../../../tests/test_storage_migration_and_ownership.py) · [历史和复用](../../../tests/test_b4_memory_and_history.py) · [模块同一性](../../../tests/test_module_compatibility.py)
