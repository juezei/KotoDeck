# ARCHITECTURE.md — KotoDeck 系统架构与依赖边界

> 本文档描述 KotoDeck 的分层职责、现有依赖关系、目标演进边界以及核心业务链路的源码与测试定位。

---

## 1. 系统分层与职责边界

KotoDeck 采用 **“桌面原生薄壳 + 现代前端 + 本地纯 API 后端”** 三端协同架构：

```
+-------------------------------------------------------------------+
|  [桌面原生层] desktop/src-tauri/ (Rust / Tauri v2)                |
|  - 窗口管理（主窗口 + 透明置顶悬浮窗 overlay）、系统托盘、全局热键 |
|  - Release 模式下托管 Python Sidecar 子进程并在退出时强制清理      |
+---------------------------------+---------------------------------+
                                  | IPC (Tauri Commands / Plugins)
                                  v
+-------------------------------------------------------------------+
|  [前端交互层] desktop/src/{views,components,stores}/ (Vue 3 + TS) |
|  - 页面路由、状态管理（Pinia）、交互表单、进度展示与用户确认        |
+---------------------------------+---------------------------------+
                                  | 调用封装接口（禁止组件直调 fetch）
                                  v
+-------------------------------------------------------------------+
|  [API 客户端层] desktop/src/api/{client,projects,workbench,...}.ts |
|  - 回环握手（/api/auth/handshake）、X-NT-Token 注入、SSE 流订阅     |
+---------------------------------+---------------------------------+
                                  | Local HTTP / SSE (127.0.0.1:8765)
                                  v
+-------------------------------------------------------------------+
|  [HTTP / SSE 网关层] server/ (Python 标准库 ThreadingHTTPServer)   |
|  - app.py（分发/鉴权/Origin 校验）+ routes_*.py（REST & SSE 路由） |
+---------------------------------+---------------------------------+
                                  | 调用用例编排
                                  v
+-------------------------------------------------------------------+
|  [应用服务编排层] (渐进演化中，当前分布于以下模块)                 |
|  - server/tasks.py（后台任务队列、互斥锁、取消信号、SSE 广播）     |
|  - server/project_helpers.py（导入聚合、场景视图组装、工作量估算） |
|  - core/translation/pipeline.py（一键流水线与跨版本升级编排）      |
+-----------------------+-----------------------+-------------------+
                        |                       |
                        v                       v
+-----------------------------------+   +---------------------------+
|  [核心业务层] core/               |   |  [引擎适配器层] adapters/ |
|  - translation/ 翻译/质检/规则/人设|   |  - base.py 统一适配器基类 |
|  - ocr/         图片与截屏 OCR     |   |  - renpy / rpgmaker /     |
|  - library/     作品/词库/存档/刮削|   |    tyrano / unity / generic |
|  - runtime/     运行期钩子/进程/更新|   |  - 文本提取与非侵入式挂载 |
+-----------------------------------+   +---------------------------+
```

### 各层明确职责

| 层级 | 目录 | 负责内容 | 严禁承担 |
|---|---|---|---|
| **Vue 交互层** | `desktop/src/views/`、`components/`、`stores/` | 页面布局、表单交互、Pinia 状态缓存、Toast 与弹窗 | 散落原生 `fetch`、拼接鉴权头、直接操作本地文件 |
| **API 客户端层** | `desktop/src/api/` | 后端基址发现、Token 管理、错误统一拦截、SSE 事件流解析 | 业务规则计算、DOM 状态直接操作 |
| **Server 网关层** | `server/` | HTTP 路由分发、回环鉴权、Origin 隔离、请求参数解析与 JSON/SSE 响应 | 直接读写 SQLite 底层表结构、耦合具体游戏引擎文件格式 |
| **应用服务层** | `server/{tasks,project_helpers}.py`、`core/translation/pipeline.py` | 多步骤用例编排（流水线、跨版本升级、批量任务调度与进度汇总） | HTTP 报文头处理、引擎底层二进制解析 |
| **核心业务层** | `core/{translation,ocr,library,runtime}/` | 翻译调度与校验、QA 评分、三层规则、作品识别、SQLite 词库/名称库、存档快照、运行期翻译 | 导入 `server`、耦合 HTTP/Tauri 细节 |
| **引擎适配器层** | `adapters/{renpy,rpgmaker,tyrano,unity,generic}/` | 游戏引擎探测、脚本文本提取、非侵入式 Loader 挂载与零残留卸载、MTool 导出 | 导入 `server`、跨引擎互相导入内部实现 |
| **Rust 桌面原生层** | `desktop/src-tauri/` | 窗口/托盘/热键绑定、Sidecar 启停与退出清理、回环令牌桥接的进程内 WinRT OCR 与 Win32 截屏/框选遮罩（`ADR-012`） | 网页刮削、游戏解包、LLM 调用、翻译业务编排 |

---

## 2. 现有依赖与目标演进边界

### 2.1 当前真实依赖矩阵（由 `scripts/check_architecture.py` 静态校验）

| 依赖方向 | 当前状态 | 规则编号 | 说明 |
|---|---|---|---|
| `server/` → `core/`、`adapters/` | **允许** | — | 网关层向下调用业务与注册表 |
| `core/` → `adapters` / `adapters.base` | **允许** | — | 通过 `adapters.get_adapter()` / `detect_engine()` 解耦调用 |
| `core/` → `server` | **零违规（禁止）** | `ARCH-001` | 保持核心业务与传输层彻底隔离 |
| `adapters/` → `server` | **零违规（禁止）** | `ARCH-002` | 引擎适配器不感知 HTTP 服务 |
| `adapters/<A>/` → `adapters/<B>/` | **零违规（禁止）** | `ARCH-003` | 共享逻辑统一沉淀至 `adapters/base.py` 或 `core/common.py` |
| `core/` → `adapters.<engine>.*` | 禁止直接导入 | `ARCH-004` | OCR 资源读取及 Ren’Py 内置译文表通过 `adapters` 包公开入口取得 |

### 2.2 目标演进原则（增量提取，不一次性重写）

1. **应用服务层按需提取**。`server/project_helpers.py` 与 `core/translation/pipeline.py` 已承担部分用例编排，新增复杂用例时逐步提取独立服务函数。
2. **兼容薄壳长期保留**：`core/*.py`（如 `core/project.py`、`core/cache_store.py`）通过 `sys.modules` 映射到 `core/{library,translation,ocr,runtime}/*.py`，保证外部脚本、`mock.patch` 与 PyInstaller 打包兼容。
3. **文件体积红线**。超过 400 行预警，超过 500 行阻断。F11 后文件规模和架构检查均无历史豁免。

### 2.3 F11 拆分后的模块位置

| 兼容入口 | 同目录子模块与职责 |
|---|---|
| `core/library/identity.py` | `fingerprints.py` 计算指纹、内容签名与相似度，原入口负责作品匹配和扫盘 |
| `core/library/project.py` | `installations.py` 管理安装版本，`project_cache.py` 负责词库读写和共享锁 |
| `core/library/saves.py` | `save_detection.py` 探测目录，`cloud_storage.py` 负责 WebDAV，`translation_bundle.py` 处理译文包 |
| `core/ocr/image_ocr.py` | `recognition.py` 封装 Windows OCR 与视觉模型，`image_render.py` 负责文字排版和绘制 |
| `core/translation/translator.py` | `translation_jobs.py` 划分批次与会话，`translation_worker.py` 构建场景请求，`translation_cache.py` 管理写入与进度 |

回归入口为 `tests/test_module_compatibility.py`、`tests/test_engine_matrix.py` 和 `tests/test_translation_matrix.py`。

---

## 3. 典型链路源码与测试定位：“JSON 导入 → 词库 → 挂载”

文本分段与人物来源的历史设计见 [文本分段分人物规格](../测试/archive/KotoDeck-文本分段分人物设计规格-2026-12-29.md)，入库、封面及抓取增强的历史设计见 [v0.20.21 增强方案](../测试/archive/KotoDeck-v0.20.21-游戏入库封面、译名与文本抓取增强方案-2026-12-28.md)。历史交互口径若与 [ADR-013](DECISIONS.md#adr-013中文有无来源标签统一词库与独立抓取率口径) 冲突，以 ADR-013 为准；官方、社区公认与机器拟译的译名分档仍有效。

新开发者可按下列路径一次性追踪从外部 JSON 词典导入、写入 SQLite 词库到非侵入式挂载进游戏目录的完整调用链：

### 3.1 源码调用链

| 阶段 | 模块 / 文件 | 关键符号 | 职责说明 |
|---|---|---|---|
| **1. 桌面入口** | `desktop/src/views/workbench/ExistingTranslationPanel.vue` → `desktop/src/api/dictImport.ts` | `previewDictImport()`、`applyDictImport()` | MTool JSON / 压缩字典只读匹配预览与离线安全导入（A1/A2） |
| | `desktop/src/views/workbench/TranslationPacksManager.vue` → `desktop/src/api/translationPacks.ts` | `activateTranslationPack()` | 多套译文包保存与单事务原子切换（A3） |
| | `desktop/src/views/workbench/TabDict.vue`、`TabExport.vue` → `desktop/src/api/workbench.ts` | `importReviewCsv()`、`importNtpack()` | CSV 校对表导入导出与 `.ntpack` 备份包导入恢复 |
| **2. 挂载请求** | `desktop/src/components/LibraryQuickDrawer.vue` / `WorkbenchView.vue` / `TabPipeline.vue` → `desktop/src/api/projects.ts` | `mountProject()` | 调用 `POST /api/projects/<id>/mount` |
| **3. HTTP 路由** | `server/app.py` → `server/routes_translate.py`、`server/routes_packs.py` | `handle_project_translate_post()` | 分别处理 `import-dict-preview`、`import-dict`、`dict-snapshots`、`import-dict-rollback` 与多译文包切换 |
| **4. JSON 解析聚合** | `core/library/dict_preview.py` + `core/library/dict_import.py`（兼容入口 `server/project_helpers.py` `import_any_dict()`） | `parse_dict_file()`、`execute_dict_import()` | 只读解析 UTF-8 BOM / zlib 压缩字典，生成应用前快照，保护人工锁定与上下文覆盖层 |
| **5. 词库持久化** | `core/library/project_cache.py` → `core/library/cache_store.py` | `save_cache()` → `replace_all()` | JSON 导入合并后写入 SQLite。普通批量更新使用 `update_cache()` → `update_many()`，锁定保护取决于写入方式 |
| **6. 适配器注册** | `adapters/__init__.py` → `adapters/base.py` | `get_adapter()`、`EngineAdapter.install_hook()` | 按项目引擎分发到对应适配器实现 |
| **7. 引擎挂载执行** | `adapters/renpy/adapter.py` + `loader_template.rpy` | `RenPyAdapter.install_hook()` | 注入运行期翻译钩子与字体配置 |
| | `adapters/rpgmaker/adapter.py` + `loader_template.js` | `RPGMakerAdapter.install_hook()` | 注册非侵入式 JS 插件并输出字典映射 |
| | `adapters/tyrano/adapter.py` + `loader_template.js` | `TyranoAdapter.install_hook()` | 注入 Tyrano 文本拦截与运行时查询脚本 |
| | `adapters/unity/adapter.py` | `UnityAdapter.install_hook()` | 配置 XUnity `AutoTranslator` 端点或生成译文文件 |
| | `adapters/generic/adapter.py` | `GenericAdapter.install_hook()` | 通用游戏管理和 OCR，挂载返回 `skipped`。Generic 与 NScripter 共用 `adapters/base.py` 的快照词典导出 |

### 3.2 对应测试文件定位

| 验证环节 | 测试文件 | 关键测试用例 |
|---|---|---|
| JSON 只读匹配预览、安全导入与快照回滚 | `tests/test_dict_import_preview.py` | `test_preview_is_zero_write`、`test_apply_creates_snapshot_and_rollback_restores` |
| 多套译文包单事务切换与个人锁定保留 | `tests/test_a3_translation_packs.py` | `test_switch_packs_clears_previous_unique_and_keeps_locks` |
| JSON 导入与挂载文件回读 | `tests/test_engine_matrix.py` | `test_roundtrip` |
| 并发导入、备份预检、快照恢复 | `tests/test_import_recovery.py` | `test_refresh_cannot_recover_active_import`、`test_restore_requires_confirmation_and_supports_undo` |
| SQLite 词库迁移、锁保护与按需查询 | `tests/regression/test_p1_features.py` | `test_sqlite_cache_migration_lock_and_ocr_isolation` |
| | `tests/test_stability_v010.py` | `test_cache_store_indexed_queries_and_runtime_no_full_load` |
| `.ntpack` / 词库导入导出往返 | `tests/regression/test_p3_packaging.py` | `test_ntpack_roundtrip_preserves_locks_glossary_terms_rules` |
| Generic 与 NScripter 的 MTool 导出 | `tests/test_adapter_mtool.py` | 双入口的去重、控制符校验、模板输出和空数据保护 |
| 各引擎提取、挂载与零残留卸载 | `tests/test_adapter_tyrano.py` | `test_detect_extract_mount_node_and_unmount` |
| | `tests/regression/test_p1_features.py` | `test_renpy_loader_template_chains_original_hooks`、`test_rpgmaker_loader_word_wrap_and_cjk_font` |
| | `tests/regression/test_p2_features.py` | `test_xunity_custom_translate_endpoint_and_ini_config` |
| 全自动流水线（提取 → 翻译 → 挂载） | `tests/test_flagship_flows.py` | `test_auto_pipeline_end_to_end` |
