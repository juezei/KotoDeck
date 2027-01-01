# 挂载、游戏进程与 OCR

[导航](../INDEX.md) · [ADR-003、005、009、012](../../DECISIONS.md) · [兼容矩阵](../../COMPATIBILITY_MATRIX.md) · [运行期契约](../../../contracts/README.md)

## 启动与挂载分开追踪

- **手动挂载**　[mountProject / unmountProject](../../../desktop/src/api/projects.ts) → [routes_translate.py](../../../server/routes_translate.py) → [mount_sync.py](../../../core/runtime/mount_sync.py) 的 `install_hook_with_digest / uninstall_hook_and_clear_digest` → [引擎实现](EXTRACTION.md)。`_run_hook` 区分错误、跳过与成功，检查项目状态及钩子文件。自动流水线另查 [pipeline.py](../../../core/translation/pipeline.py) 的 `_mount_adapter`。
- **启动游戏**　[routes_projects.py](../../../server/routes_projects.py) 的 `launch` → [launch_game_project](../../../core/runtime/launch_service.py) → [process_manager.py](../../../core/runtime/process_manager.py)。检查指定安装、能力、挂载摘要和原版启动分支。一般临时卸载可在退出时恢复，旧 Ren’Py 返回 `mount_block_reason` 时要清理不兼容 Loader，退出不恢复。退出回调还可能读漏句和[自动备份](SAVES.md)。
- **验证**　只用授权隔离副本验证重复挂载、原版启动、失败回退及卸载还原。不要覆盖原始游戏资源。查[引擎往返](../../../tests/test_engine_matrix.py)、[旧版兼容](../../../tests/test_adapter_renpy_compat.py)和[启动失败与挂载刷新](../../../tests/test_c3_library_and_launch.py)。

## 哪些请求会送译

| 入口 | 行为与联查点 |
|---|---|
| `POST /api/runtime/translate` | [routes_runtime.py](../../../server/routes_runtime.py) 对自动 Loader 查询传 `cache_only=True`。MV/MZ 与 Tyrano 可在符合采集、安装和来源条件时写观察记录。查 [runtime_sources.py](../../../core/library/runtime_sources.py) 的 `record` 与旧安装兼容条件 |
| `GET /api/xunity/translate` | 通过 [runtime_translator.py](../../../core/runtime/runtime_translator.py) 查询或按配置翻译，返回纯文本。`pack_only` 模式遇到缺句也跳过模型调用。联查 [runtime_guard.py](../../../core/runtime/runtime_guard.py) 的并发、熔断与指标 |
| `POST /api/projects/{id}/runtime-observations` | [工作台面板](../../../desktop/src/components/RuntimeObservationsPanel.vue) → [routes_runtime_records.py](../../../server/routes_runtime_records.py)。`op=ocr-tick` 经 [runtime_observer.py](../../../core/ocr/runtime_observer.py) 只做本地观察，检查焦点、稳定帧和安装。收录、估价与确认送译分开，确认后走[翻译队列](TRANSLATION.md) |
| `POST /api/projects/{id}/ocr-tick` | [连续 OCR](../../../server/routes_live_ocr.py) → [run_live_ocr_tick](../../../core/ocr/live_ocr.py)。按帧差去重后可使用本地 OCR、视觉模型或运行期翻译。单次截屏另查 [screen_ocr.py](../../../core/ocr/screen_ocr.py) |

## 原生桥故障

[lib.rs](../../../desktop/src-tauri/src/lib.rs) 启动 [native_bridge.rs](../../../desktop/src-tauri/src/native_bridge.rs)，使用独立的随机回环端口和令牌。Release 经 [sidecar_startup.rs](../../../desktop/src-tauri/src/sidecar_startup.rs) 环境变量传入，桌面端也通过 [syncNativeBridgeToBackend](../../../desktop/src/api/overlay.ts) 同步。Python 从 [native_bridge.py](../../../core/ocr/native_bridge.py) 调用 WinRT 识别与 Win32 截屏、框选。通用 [recognition.py](../../../core/ocr/recognition.py) 有回退路径，观察会话需要原生桥。不要把这条连接与桌面 API 或单作品令牌混用。

**验证入口**　[运行期记录与安装隔离](../../../tests/test_runtime_records.py) · [原生桥](../../../tests/test_native_ocr_bridge.py) · [连续 OCR](../../../tests/test_d2_live_ocr.py) · [前端观察流程](../../../desktop/tests/browser/runtimeObservations.spec.ts)
