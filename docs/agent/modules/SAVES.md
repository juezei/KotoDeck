# 存档备份、还原和 WebDAV

[导航](../INDEX.md) · [存储规范](../../DATA_MODEL.md) · [接口与云端字段](../../../contracts/README.md) · [目录与格式偏差](../DRIFT.md#d02-隔离目录与存档格式)

## 还原前要核对什么

[存档中心](../../../desktop/src/views/SavesView.vue) → [system.ts](../../../desktop/src/api/system.ts) → [routes_saves.py](../../../server/routes_saves.py)。备份库由 [get_vault_dir](../../../core/library/saves.py) 取自定义目录或 [get_saves_dir](../../../core/storage_paths.py)。游戏当前存档目录另由 [save_detection.py](../../../core/library/save_detection.py) 探测。启动前和退出时的自动备份还要查 [launch_service.py](../../../core/runtime/launch_service.py)。

| 操作 | 核对位置 |
|---|---|
| `POST /api/saves/backup` | `create_backup` 在备份库直接生成 `<snap_id>.zip`。包内 `nexttrans_save_meta.json` 写入项目与快照标识，`files/` 存放文件。游戏根目录备份只收录允许的存档 |
| `POST /api/saves/restore-preview` | [preview_restore_plan](../../../core/library/save_restore.py) 检查压缩包、目标路径与预计变化。[restore_target](../../../core/library/save_restore_plan.py) 限制游戏根目录只能合并，并核对文件范围 |
| `POST /api/saves/restore` | 默认 `merge`。`replace` 需要 `confirm_replace=true` 和有效 `preview_token`。`execute_safe_restore` 暂存并校验，按条件做安全备份，写入前再次检查替换令牌，失败时尝试回滚已应用操作 |

## 两条云端链路

- `/api/saves/cloud/sync` → `sync_cloud` → [cloud_snapshots.synchronize](../../../core/library/cloud_snapshots.py) → [WebDAVBackend](../../../core/library/cloud_storage.py)。关注同步方向、项目范围、同名快照冲突和删除后的再上传。测试使用隔离目录和模拟服务。
- `/api/projects/{id}/cloud-sync` 经 [routes_projects.py](../../../server/routes_projects.py) 调用 `sync_project_translation`，处理 [translation_bundle.zip](../../../core/library/translation_bundle.py)。下载和双向合并对非空译文的处理不同。它与存档 ZIP、[.ntpack 完整恢复](DICTIONARY.md) 的内容和确认条件均不同。

**验证入口**　[存档源选择](../../../tests/test_save_detection_priority.py) · [根目录边界](../../../tests/test_save_root_restore_scope.py) · [替换令牌、空间不足与中途失败](../../../tests/test_c2_save_restore_rollback.py) · [WebDAV 同步](../../../tests/test_webdav.py) · [桌面还原流程](../../../desktop/tests/unit/saveRestore.test.ts)
