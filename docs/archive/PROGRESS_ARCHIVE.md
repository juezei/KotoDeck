# PROGRESS_ARCHIVE.md — KotoDeck 历史阶段与迭代归档（含 2026-12-19 以前记录）

> 本文件归档已完成的历史开发阶段清单（Phase 0 ~ Phase 4、专项 A ~ E）及早期迭代日志，保持根目录 [PROGRESS.md](../../PROGRESS.md) 精简聚焦。当前进行中的工程治理与后续计划请返回 [PROGRESS.md](../../PROGRESS.md)。

---

## 已完成历史阶段清单（v0.9.5-legacy → v0.10.0-beta.3）

### Phase 0：文档体系与开发护栏
- [x] 确立 v2.0 目标技术栈（Python 纯后端 + Vue 3 + Tauri 2，直接推倒旧前端）
- [x] 建立根目录 `CLAUDE.md`（AI 开发规范与红线）
- [x] 建立根目录 `PROGRESS.md`（路线图与迭代存档）
- [x] 建立 `docs/DECISIONS.md`（架构决策记录 ADR）
- [x] 建立 `docs/UI_DESIGN.md`（桌面端界面布局与交互蓝图）
- [x] 为当前代码打上 Git Tag `v0.9.5-legacy` 留档
- [x] 更新 `[BLUEPRINT_INITIAL.md](BLUEPRINT_INITIAL.md)` 中桌面端章节，与 Tauri 2 + Vue 3 架构对齐
- [ ] 准备独立测试沙盒目录（不入 Git），放入最小 RPG Maker 与 Unity 测试样本（已并入专项 F7 引擎与翻译固定测试集）

### Phase 1：清理旧前端 & Python 后端纯 API 化瘦身（已完成）
- [x] 移除旧版前端与启动壳：`web/`（仅保留 `icon.ico` / `favicon.svg` 至 `assets/` 供新端复用）、`start_desktop.py`、`启动NextTrans.bat`
- [x] 清理 `server/app.py` 中的静态网页文件托管逻辑，使其成为纯本地 HTTP API 服务（新增回环 JSON 握手与受信任本地/Tauri 来源 CORS）
- [x] 新增根目录 `run_server.py` 纯无界面后端入口（支持 `--host` / `--port` 参数，供开发联调与 Sidecar 打包）
- [x] 拆分 `server/app.py`（50KB → 11.8KB），抽离：
  - [x] `server/routes_projects.py`（项目管理、扫盘、指纹识别、封面、启动器）
  - [x] `server/routes_translate.py`（提取、翻译、重翻、质检、词典、导出/挂载）
  - [x] `server/routes_llm.py`（LLM 预设、本地模型探测、连通性测试、设置）
  - [x] `server/routes_system.py`（健康检查、文件/目录选择、更新检查、运行中游戏、任务 SSE）
- [x] 为统一异步任务进度接入 SSE（Server-Sent Events）推送（`GET /api/tasks/<id>/stream`）
- [x] 适配 `tests/` 中依赖旧版静态路由的用例，跑通全量 `python -m unittest discover -s tests -v`（48/48 通过）

### Phase 2：`desktop/`（Tauri 2 + Vue 3）脚手架与最小联调闭环（已完成）
- [x] 在根目录初始化 `desktop/`（Tauri v2 + Vue 3 + TypeScript + Vite + Tailwind CSS + Pinia）
- [x] 配置 `desktop/src-tauri/capabilities/default.json`（v2 权限：`dialog`、`shell`、后续加 `global-shortcut`）
- [x] 编写 `desktop/src-tauri/src/lib.rs`：Debug 模式直连本地手动启动的后端，Release 模式自动拉起 Sidecar 并在 `RunEvent::Exit` 清理进程
- [x] 封装前端 `desktop/src/api/client.ts`（统一基址、`X-NT-Token`、错误拦截、启动轮询 `/api/auth/handshake`）
- [x] 跑通联调验证：`npm run build` 零报错通过，`run_server.py` 握手与 `/api/projects` 实测通过

### Phase 3：全新 Vue 3 桌面界面构建（已完成，严格遵循 `docs/UI_DESIGN.md`）
- [x] **全局框架**：左侧 4 入口可折叠导航（游戏库 / 任务中心 / 存档中心 / 设置）、浅/深色持久化切换、底部 32px 状态栏（后端连通/运行中游戏/任务进度）、Pinia Store、Toast 堆栈与自定义确认弹窗
- [x] **页面 1：游戏库** — 封面网格墙（4:3 / 3:4 切换）、搜索与引擎筛选胶囊、添加单个游戏（含跨版本指纹确认弹窗）与批量扫盘入库弹窗、悬停启动与游玩时长显示
- [x] **页面 2：游戏工作台** — 顶部总控栏（封面/时长/进度/开始游戏/一键挂载/移出库）+ 5 个平铺 Tab 子组件：
  - [x] 翻译流水线（`TabPipeline.vue`）：4 步横排卡片（识别 → 提取 → 翻译 → 挂载）+ 一键全自动与实时 SSE 日志
  - [x] 词典校对（`TabDict.vue`）：三列表格分页、双击编辑并锁定、控制符高亮、AI 定向重翻、质检与 CSV 导入导出
  - [x] 人设与术语（`TabMeta.vue`）：左右双栏（角色人设卡 / 固定术语表）+ AI 生成/提取
  - [x] 图片 OCR（`TabOcr.vue`）：左侧缩略图列表 + 右侧原图/预览切换与识别结果回填
  - [x] 导出工具（`TabExport.vue`）：2×2 功能卡片（独立补丁 ZIP、Ren'Py `tl/schinese`、`.ntpack` 导入导出、MTool JSON）与目录直达
- [x] **页面 3：任务中心（`TasksView.vue`）** — 运行中任务实时进度与取消 + 历史任务状态与可展开报错详情
- [x] **页面 4：存档中心（`SavesView.vue`）** — 左右分栏游戏列表（快照计数）+ 存档目录探测/编辑、立即备份、安全还原/删除、打开备份库与 WebDAV 双向同步
- [x] **页面 5：设置（`SettingsView.vue`，合并原双设置页）** — `max-w-3xl` 限宽 3 Tab（大模型配置与本地服务探测 / 界面与快捷键及字体预览 / 存档库、WebDAV 与版本更新检查）

### Phase 4：桌面原生体验增强与架构长远治理（已完成）
- [x] 在 Rust 侧补齐系统托盘（Tray：左键唤起、右键显示/隐藏/退出、关闭主窗口默认最小化到托盘）
- [x] 改造 `build_exe.py` 与 `.github/workflows/{ci,release}.yml`：PyInstaller 产出 `kotodeck-server` Sidecar（实测 20.0 MB 单文件握手/心跳通过）+ Tauri 2 打包 Windows NSIS/MSI 安装包
- [x] 本机安装 Rust (`rustup`) + Visual Studio C++ Build Tools（已装至 `C:\software`）并通过 GitHub Actions 产出 `v0.10.0-alpha.1` Windows NSIS 安装包
- [x] 工作台元数据/封面/游玩状态/跨版本升级与游戏库按状态筛选闭环（`playStatus.ts`、`ProjectInfoModal.vue`、`WorkbenchView.vue`、`LibraryView.vue`）
- [x] 设置页多模型方案（LLM Profiles）管理与 `SettingsView` 拆薄（`TabLlm.vue` 支持多套方案新增/编辑/删除/一键设为主力/防风控备用通道与本地模型探测）
- [x] 评估并落地 `core/` 按业务域拆分子包（`translation/`、`ocr/`、`library/`、`runtime/`），并在 `core/*.py` 保留 `sys.modules` 同对象兼容薄壳（48/48 全量测试与模块身份校验通过）
- [x] 整理 `tests/` 目录：历史版本回归测试归档至 `tests/regression/`，新增测试按模块命名（48/48 全量递归发现通过）

### 专项 A：v0.10.0-beta 稳定性与安全加固（已完成）
- [x] **统一任务协议与 SSE 生命周期**：取消终态统一为 `cancelled`，SSE 显式关闭连接防泄露；`progress.percent` 规范化；同项目同类型后台任务互斥（409）；前端 `TasksView` / `TabPipeline` / `App` 全面对齐。
- [x] **翻译异常可观测**：移除 `core/translation/translator.py` 静默 `pass`，记录 `worker_errors` 与 `partial_failure`。
- [x] **SQLite 索引按需查询**：`CacheStore` 新增 `get` / `get_many` / `count_entries` / `count_existing`，`runtime_translator` 与 `Project.stats()` 消除全表 `load_cache()`。
- [x] **Runtime 安全边界加固**：拦截外部 `http(s)://` 网页 Origin（403 且不输出 CORS `*`）；新增单游戏独立 `runtime_token` 隔离（阻止跨游戏越权）并写入挂载模板。
- [x] **离线感知与警告清零**：前端 `app.ts` 连续 3 次心跳失败自动标离线并提供底栏重连；清理 `adapters/` 与测试中所有 `ResourceWarning`；新增 `tests/test_stability_v010.py`（52/52 全通过）。

### 专项 B：游戏作品化与多版本自动归类（已完成）
- [x] **一期**：新增 `core/library/name_parser.py` 多段名称清洗与版本号/渠道/平台/RJ 号解析（防续作号误合并）；升级 `identity.py` 四层识别；`meta.json` 平滑扩展 `title_zh` / `original_title` / `aliases` / `installations[]` 多版本共存与切换；前端游戏库/工作台/信息弹窗全面支持（拆分 `ProjectVersionsSection.vue`）；新增 `tests/test_work_versions.py`（55/55 全通过）。
- [x] **二期**：内置轻量本地 SQLite 名称库 `core/library/catalog.py`（`game_catalog.db`）并联动 `identity.py` 跨中英文别名桥接识别；新增零第三方依赖的多源元数据刮削器 `core/library/metadata_scraper.py`（DLsite / Bangumi / VNDB）与安全封面下载；后端新增 `/metadata-search` 与 `/metadata-apply` 路由，前端落地 `ProjectMetadataLookup.vue`；新增 `tests/test_catalog_metadata.py`（58/58 全通过）。

### 专项 C：翻译核心护城河（已完成）
- [x] **一期**：翻译质量评分系统（`qa.py` 新增术语一致性检查与 0~100 质量评分/S~D 评级、`QaScoreCard.vue` 体检卡）+ 三层翻译规则可视化管理面板（`RulesPanel.vue` 直连 `/rules` 支持 DNT/译前/译后正则替换）+ CI 补齐 `ruff` 与 `cargo check`。
- [x] **二期**：上下文场景校对器（`project_helpers.py` 新增 `list_project_scenes`/`get_scene_entries` 并补齐 `locked` 筛选，`routes_translate.py` 新增 `/scenes` 与 `/scene-entries`，前端新增 `SceneProofreader.vue` 支持按场景/说话人/前后文双模式保存「全局译文」或「仅此上下文覆盖层」与撤销）。

### 专项 D：局内体验与通用兜底（已完成）
- [x] Tauri 全局热键（`Alt+Q`，支持设置页热更新）+ 独立半透明置顶悬浮窗 `overlay`（`tauri-plugin-global-shortcut` + `OverlayApp.vue`，支持框选截屏 OCR 即译/写入词库、局内最近 20 句实时修译/锁定/AI 重翻、透明度调节及托盘/底栏一键唤起）。

### 专项 E：批量库治理与数据看板（已完成）
- [x] 游戏库一键批量刮削中文译名与封面（`core/library/analytics.py` + `server/routes_library.py` + `BatchScrapeModal.vue`，接入统一后台任务与 SSE 进度/取消，仅补全缺失字段不覆盖人工数据）+ 游玩时长排行榜、状态/引擎分布与年度游玩热力图（`process_manager.py` 按日记录 `play_daily` + `LibraryStatsModal.vue`，68/68 测试全通过）。

---

## 中期迭代日志（2026-12-16 ~ 2026-12-17，专项 F1~F15 & 产品增强 A1~D2）

### 2026-12-17 · 版本升级至 0.10.0-beta.6（纳入 A2 离线导入保护与 C2 存档完整替换修复）
- 同步将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 共 6 处版本号升级至 `0.10.0-beta.6` 并完成发版前全量检查（暂未创建或推送标签）。

### 2026-12-17 · C2 存档完整替换防误删修复（P0-02 / P0-03）
- 新增 `core/library/save_restore_plan.py` 统一按文件系统大小写规则（`os.path.normcase`）计算新增/覆盖/删除清单并生成完整替换 `preview_token`，修复 Windows 大小写差异（如 `Slot1.save` vs `slot1.save`）导致的恢复后误删，以及预览后或备份期间新增存档被未经确认删除的问题。
- 接入 `save_restore.py`（预览/执行/备份后写入前三次校验，备份后失效保留 `safety_backup` 抛出 `SaveRestoreError`）、`saves.py`、`routes_saves.py`、`desktop/src/api/system.ts` 与 `SavesView.vue`（旧后端缺 `preview_token` 时拦截完整替换），补充后端与前端回归测试。

### 2026-12-17 · A2 精修包离线导入保护
- `dict_import.py` 在导入日志中一并保护项目设置和词库，`ExistingTranslationPanel.vue` 收到 `pack_only` 确认后才自动挂载。
- `check.ps1 -Full -SkipNpmCi` 通过（Python 179、前端 21、Vue 构建、Rust 检查），覆盖写入失败回滚及旧后端响应。真实游戏漏句仍待实测。

### 2026-12-17 · `v0.10.0-beta.5` 正式发布（GitHub Pre-release）与 D1 四引擎沙盒验收
- 修复 `tests/test_a4_upgrade_diff_and_inheritance.py` 异步升级任务竞态并隔离 `SETTINGS_PATH`（Commit `09af5b3`），CI `50042517510` 全绿。
- 推送 `v0.10.0-beta.5` 标签触发 `Release KotoDeck`（Run `50043394360`）全流程通过（含 `beta.4 -> beta.5` 真实 NSIS 覆盖升级/卸载数据保留门禁），已发布 GitHub Pre-release 并下载 `KotoDeck_0.10.0-beta.5_x64-setup.exe`（23.67 MB，SHA-256 校验一致）至 `D:\KotoDeck`。
- 补充完成仓库外真实副本的 **RPG Maker MV** 与 **Unity IL2CPP** 沙盒卸载零残留验收并脱敏回填至 `docs/COMPATIBILITY_MATRIX.md`（Commit `df4bff7`）；至此 Ren'Py 8.x `.rpa`、RPG Maker MV、RPG Maker MZ、Unity IL2CPP 四个主力场景沙盒校验均已通过。

### 2026-12-17 · 版本升级至 0.10.0-beta.5（纳入 Ren'Py `.rpa` Pickle v5 修复）
- 纳入 Commit `d5ae23d` 的 Ren'Py `rpyc_reader.py` 修复（支持 Pickle v5 `defaultdict`、`OrderedDict`、`RevertableDict/List/Set` 与 `PyExpr`，并完成外部 Ren'Py 8.x `.rpa` 与 RPG Maker MZ 真实副本沙盒卸载零残留校验）。
- 同步将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 共 6 处版本号升级至 `0.10.0-beta.5` 并完成发版前检查（暂未创建或推送标签）。

### 2026-12-17 · `v0.10.0-beta.4` 正式发布（GitHub Pre-release）
- 修复 `scripts/verify_release.py` 中 `_assert_user_data_preserved()` 对 `meta.json` 的校验逻辑（兼容桌面端启动时正常的 schema v2 迁移与缩进重写，仍严格拦截文件丢失、非法 JSON 与字段篡改），补充单测至 `tests/test_release_verification.py`（Commit `a31ac36`）。
- 推送 `v0.10.0-beta.4` 标签触发 `Release KotoDeck`（Run `50021276805`）全流程通过（含 Sidecar 校验与真实 NSIS `beta.3 -> beta.4` 覆盖升级/卸载保留用户数据门禁），已发布 GitHub Pre-release 并下载 `KotoDeck_0.10.0-beta.4_x64-setup.exe`（23.66 MB，SHA-256 校验一致）完成本机 `C:\software\KotoDeck` 安装。

### 2026-12-17 · 版本升级至 0.10.0-beta.4 与 CI Windows 短路径修复
- 修复 `tests/test_engineering_governance.py` 中 `test_kotodeck_projects_dir_env_overrides_default_in_subprocess` 在 GitHub Actions `windows-latest` 上的 8.3 短路径断言不一致问题（统一 `.resolve()` 后比较）。
- 同步将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 共 6 处版本号升级至 `0.10.0-beta.4`（暂不创建或推送标签）。

### 2026-12-17 · D2 局内 OCR 增强（区域记忆、连续稳定帧、失焦暂停、缓存、双语历史与校对回写）
- 新增 `core/ocr/live_ocr.py` 与 `server/routes_live_ocr.py`（`/api/projects/{id}/ocr-{regions,tick,history,correct}`），扩展 `core/ocr/screen_ocr.py`（`pick_screen_box`、`capture_screen_box`、`is_project_window_focused`）；实现按游戏持久化识别区域、dHash 稳定帧过滤打字机动画、静止画面与文本去重、缓存零模型命中、窗口失焦自动暂停、去重历史搜索及局内校对锁定回写。
- 前端新增 `desktop/src/api/liveOcr.ts` 与 `LiveOcrOverlayPanel.vue` 并挂入 `OverlayApp.vue`「连续 OCR」页签；通过 175 项 Python 单测、20 项 Vitest、Ruff、文件规模（188 文件）、架构边界（124 文件）与前端构建。未在真实游戏窗口前台/后台切换与高帧率打字机动画下实机录屏验证。

### 2026-12-17 · C4 游戏健康检查、安全修复入口与脱敏诊断导出
- 新增 `core/runtime/{health_check,health_repair}.py` 与 `server/routes_health.py`（`/api/projects/{id}/health`、`health-repair`、`health-export`），覆盖主程序、版本、挂载依赖、残留（对齐 `00_nexttrans_loader.rpy`）、字体与备份 6 项只读检查，支持 6 种自动修复动作、导航修复入口与脱敏诊断包导出。
- 前端新增 `desktop/src/api/health.ts` 与 `ProjectHealthModal.vue` 并挂入 `WorkbenchView.vue`；通过 172 项 Python 单测、19 项 Vitest、Ruff、文件规模（184 文件）、架构边界（122 文件）与前端构建。未在真实多引擎商业游戏目录下实机执行修复与挂载校验。

### 2026-12-17 · C3 游戏库与启动（智能集合、批量整理、目录迁移、启动参数、原版启动与存档时间线）
- 新增 `core/library/collections.py` 与 `core/runtime/launch_service.py`，实现内置+自定义智能集合、批量整理、运行中拦截的目录迁移（`relocate`/`move`）、每游戏启动参数、原版启动（临时卸载并在退出后自动恢复挂载）、单游戏退出自动备份与精确同秒排序的存档时间线；接入 `/api/library/{collections,batch-organize,migrate-dir}` 与 `/api/saves/timeline`。
- 前端新增 `desktop/src/api/libraryOrg.ts`、`LibraryCollectionsBar.vue`、`ProjectLaunchOptionsSection.vue` 与 `SaveTimelineList.vue`，并挂入 `LibraryView.vue`、`ProjectInfoModal.vue`、`WorkbenchView.vue` 与 `SavesView.vue`；通过 169 项 Python 单测、18 项 Vitest、Ruff、文件规模（179 文件）、架构边界（119 文件）与前端构建。未在真实游戏进程中实测原版启动与退出自动恢复挂载。

### 2026-12-17 · B4 翻译记忆分层复用与版本历史
- 新增 `core/library/translation_memory.py`（`project → series → global` 三层 SQLite 记忆库，短句与多义词强制返回场景/来源候选确认）与 `core/library/version_history.py`（项目独立 `history.db`，支持来源查询、版本差异对比、单句恢复/撤销与整批撤销），并在 `live-override` 自动记录历史与记忆。
- 接入 `server/routes_memory.py`、`desktop/src/api/memoryHistory.ts`、`MemoryHistoryPanel.vue` 与 `TabDict.vue`（新增「记忆与历史」视图及行级历史入口）；通过 165 项 Python 单测、15 项 Vitest、Ruff、文件规模（173 文件）、架构边界（117 文件）与前端构建。未在数万条真实跨系列大型记忆库下压测。

### 2026-12-17 · B3 翻译质量（角色语气、章节摘要、风格预设、多模型分工与独立校对）
- 新增 `core/translation/{quality_presets,scene_summary,proofreader,quality_eval}.py` 与 `server/routes_quality.py`：提供 6 套风格预设、角色 `tone`/`pronoun`/`catchphrase` 注入、章节摘要持久化与 `chapter_summary` 上下文注入、多模型分工（剧情/UI/摘要/校对）、保护人工锁定的独立校对管线及固定样本对比评估（术语一致性、控制符错误、返工率、费用）。
- 前端新增 `desktop/src/api/quality.ts` 与 `QualityControlsCard.vue`（挂入 `TabPipeline.vue`）；通过 162 项 Python 单测、14 项 Vitest、Ruff、文件规模（168 文件）、架构边界（114 文件）与前端构建。未连接真实付费模型执行在线质量对比。

### 2026-12-17 · B2 预算控制、按模型定价、限流退避与队列持久化续传
- 新增 `core/translation/budget.py`（自定义模型单价、预估与项目 `usage_ledger.json` 实际用量分离、`BudgetGuard` 预算暂停与 `RateLimitBackoff` 限流指数退避）与 `core/translation/task_queue.py`（脱敏队列持久化与重启中断恢复），接入 `translator.py`、`pipeline.py`、`settings_store.py` 与 `server/routes_queue.py`（`/api/queue`、`/api/queue/resume`、`/api/queue/remove`）。
- 前端新增 `desktop/src/api/budgetQueue.ts` 与 `BudgetEstimateCard.vue`（挂入 `TabPipeline.vue` 自主翻译区），`TasksView.vue` 新增可续传队列面板；通过 158 项 Python 单测、13 项 Vitest、Ruff、文件规模（161 文件）、架构边界（109 文件）与前端构建。未在真实付费 API 429 限流下实测。

### 2026-12-17 · A4 游戏更新与继承
- 新增 `core/library/upgrade_diff.py` 与 `POST /api/projects/{id}/upgrade-preview`，在临时沙盒只读提取新版原文并展示可复用、新增、变更、失效、冲突五类差异及明细；改造 `upgrade_project_version()` 保留旧版本在 `installations` 列表且支持 `translate_only_added` 仅补译新增、关闭补译时免 API Key 升级；`launch` 路由支持按 `install_id` 直接启动旧版本。
- 前端新增 `desktop/src/api/upgradeDiff.ts` 与 `UpgradeDiffPreview.vue`，并在 `ProjectInfoModal.vue` 与 `ProjectVersionsSection.vue` 接入差异预览和旧版本一键启动；通过 154 项 Python 单测、11 项 Vitest、Ruff、文件规模（156 文件）、架构边界（106 文件）与前端构建。未运行真实商业游戏双版本进程实测。

### 2026-12-17 · A3 多套译文包管理
- 新增 `core/library/translation_packs.py`、`CacheStore.apply_pack_entries`、`server/routes_packs.py`、`desktop/src/api/translationPacks.ts` 与 `TranslationPacksManager.vue`（挂入 `TabPipeline.vue`「使用已有翻译」区），支持保存多套外部精修包（JSON/zlib、`.ntpack`）与自翻快照，记录作者、来源、适配版本、SHA-256 摘要和启用状态；切换两个包时单事务清除上一包独有译文，完整保留用户个人修改（全局与上下文锁定）及 OCR 词条。
- `tests/test_a3_translation_packs.py`（3 项）与 `desktop/tests/unit/translationPacks.test.ts`（1 项）及全量 151 项 Python 单测、9 项 Vitest、Ruff、文件规模（153 文件）、架构边界（105 文件）与前端构建全部通过。未在真实游戏内反复切换挂载实机验证。

### 2026-12-17 · B0 桌面端可视化弹窗 UI 补齐
- 在 `TabPipeline.vue` 自主翻译区新增「保留旧人名重译」入口，并新增 `PreserveNamesModal.vue` 与 `NameLocksManageSection.vue`：支持选择旧 JSON 只读提取多译名冲突/待补录候选、来源例句查看、批量确认与单独修改、显式解锁更名、译后冲突展示、默认关闭“沿用旧文风”与增量重译开关以及旧包快照切回。
- 新增 `desktop/tests/unit/preserveNamesModal.test.ts`（2 项），Vitest（8 项）、Playwright（2 项）、`vue-tsc` + `vite build` 及文件规模检查（149 文件）全部通过。未在真实游戏与付费模型下实机联调。

### 2026-12-17 · C2 存档恢复可回滚（第一批 P0 任务全部收口）
- 新增 `core/library/save_restore.py` 并接入 `saves.py`、`routes_saves.py`、`desktop/src/api/system.ts` 与 `SavesView.vue`：校验压缩包结构/CRC 与临时/目标磁盘空间、在临时目录完整解压验证、预检目标文件占用与可写性，默认保留合并语义、完整替换前列明待删除文件并需确认，中途失败自动逆序回滚且保留可追溯安全备份。
- `tests/test_c2_save_restore_rollback.py`（6 项）覆盖损坏压缩包、磁盘不足、文件占用、中途失败自动回滚、合并/完整替换与 HTTP 端到端路由；全量 148 项 Python 单测、6 项 Vitest、Ruff、文件规模（147 文件）、架构边界（103 文件）与前端构建全部通过。未在真实游戏运行锁文件下实机压测。

### 2026-12-17 · C1 批量刮削防止混淆续作
- 新增 `core/library/scrape_matcher.py` 与 `core/library/batch_scrape.py`，先按作品编号、原名、续作/FD/重制标识与开发商验证同一作品再补齐字段，疑似冲突标记 `needs_confirm` 交由用户确认，严格保留手工字段并记录批次快照支持一键撤销。
- 接入 `server/routes_library.py`（`preview`/`apply`/`history`/`undo`）、`desktop/src/api/batchScrape.ts` 与 `BatchScrapeModal.vue`；通过 `tests/test_c1_batch_scrape_matching.py`（4 项）及全量 142 项 Python 单测、6 项 Vitest、Ruff、文件规模（146 文件）、架构边界（102 文件）与前端构建。未连接真实在线数据源实测。

### 2026-12-17 · B1 自主翻译完成报告与失败重试
- `translator.py` 补齐 `reused`/`translated`/`failed`/`skipped`/`all_failed`/`cancelled` 统计，`pipeline.py` 与 `routes_translate.py` 增加 `mount_on_partial_failure` 显式开关并在取消后阻止后续阶段启动。
- 新增 `desktop/src/api/taskReport.ts` 与 `TaskReportSummary.vue`，在 `TabPipeline.vue` 与 `TasksView.vue` 一致展示复用/新增/失败/跳过/挂载状态及「仅重试失败项」「继续/重试挂载」操作；通过 138 项 Python 单测、6 项 Vitest、2 项 Playwright、`vue-tsc` 构建及文件规模/架构边界检查。未连接真实付费模型在线验证。

### 2026-12-17 · B0 保留习惯译名，重新精翻全文
- 复用 A1 `parse_dict_file` 只读底座，新增 `core/translation/{name_locks,name_enforcement,retranslate_preserve}.py`、`server/routes_name_locks.py` 与 `desktop/src/api/nameLocks.ts`；支持旧 JSON 译名候选/冲突提取、独立锁名跨版本持久化、译前 `locked_names` 注入与译后三通道一致性检出/定向重试（冲突写入 `name_conflicts.json` 绝不静默通过）、默认不沿用旧文风、增量范围重译与旧方案 `.ntpack` 快照切回。
- `tests/test_b0_preserve_names.py`（6 项）及全量 136 项 Python 单测、Ruff、文件规模（141 文件）、架构边界（100 文件）、Vitest（4 项）与前端构建全部通过。未补充 B0 桌面弹窗 UI 与真实付费模型在线验证。

### 2026-12-17 · A2 桌面端“使用已有翻译”
- 工作台 `TabPipeline.vue` 并列展示“使用已有翻译”与“自主翻译”，新增 `ExistingTranslationPanel.vue`、`ExistingStatusBanner.vue`、`DictPreviewDetails.vue`，接入 Tauri v2 文件选择/拖放、A1 预览、409 过期自动重比对、挂载失败重试与快照回滚、三段独立状态及 Generic/Unity 提示。
- 后端 `runtime_translator.py` 与 `routes_projects.py` 支持 `pack_only`（运行期漏句绝不自动请求模型）与 `display_verified` 持久化；通过 Vitest（4 项）、`vue-tsc` + `vite build`、文件规模、架构边界与 130 项 Python 回归。未实机测试真实游戏渲染。

### 2026-12-17 · A1 现成词典匹配预览与安全导入
- 新增 `core/library/dict_preview.py`（只读解析与零写入比对，供 A1/B0 共用）与 `core/library/dict_import.py`（过期重比对拦截、锁定与上下文人工修改保护、应用前 `.ntpack` 快照与原子回滚）；接入 `server/routes_translate.py` 路由及 `desktop/src/api/dictImport.ts`，保留 `names_only`/`polish_base` 自主翻译兼容。
- `tests/test_dict_import_preview.py`（8 项）覆盖 BOM、换行、多引擎占位符、未提取提示、双口径比率、空包/错包/不同版本/重复导入、预览取消零写入、过期 409 重比对与回滚还原；下一步推进 A2 桌面入口或 B0。

### 2026-12-16 · 早期工程治理复验 R1～R9
- 导入与恢复按项目串行，先校验整组备份。补迁旧元数据，区分合并、覆盖合并和确认后完整恢复，恢复前生成可撤销备份。
- 升级结果覆盖嵌套失败，增加 v1 契约基线和架构子包导入检查。校正源码导航，纳入两份规划文档。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过 121 项 Python、2 项组件与 2 项浏览器测试、Vue 构建和 Cargo 检查。未操作真实游戏或用户数据。


### 2026-12-16 · F10、F12～F15 验收修复
- F15 演练独立目录、诊断白名单和自定义备份库。F12 要求旧版与新版安装、文件版本、正常退出和卸载检查，CI 缺旧版安装包时阻止发布。
- F13 核实实际原文数、Generic 与卸载差异。F14 拒绝缺失或异常指标。F10 补齐调用记录，变化率与人工返工率分开，后者需提供 reviewed_cache。
- `check.ps1 -Full -SkipNpmCi` 通过 113 项 Python 和 3 项前端测试、Vue 构建、Cargo 检查。1 万和 10 万合成基准通过。未运行真实 NSIS、授权游戏或付费模型。

### 2026-12-16 · F15 诊断日志、脱敏导出、空间统计与备份恢复演练
- 新增 `core/runtime/diagnostics.py` 并在 `server/app.py` 与 `server/routes_system.py` 接入日志轮转、空间统计、只读备份清理影响预览、自动脱敏诊断包导出（排除 API Key、个人用户名路径与游戏正文）及隔离沙盒恢复演练；首轮检查触发 `ARCH-001` 拦截 `core -> server` 导入后已改由 `core` 独立脱敏实现。
- `scripts/check.ps1` 通过全部 106 项 Python 单测、文件规模（129 文件）与架构边界（93 文件）检查。未连接前端界面触发诊断导出/预览按钮或执行真实破坏性删盘操作（仅只读预览与临时沙盒演练）。

### 2026-12-16 · F14 性能基准与回归阈值
- 新增 `scripts/benchmark_performance.py`、`scripts/perf_baseline.json` 与 `docs/PERFORMANCE_BASELINE.md`（接入 `AGENTS.md`），实测 1 万条与 10 万条词库导入、按需查询、增量任务切分与冷启动耗时及 `tracemalloc` 峰值堆内存并锁定回归阈值。
- `scripts/check.ps1` 通过 103 项 Python 单测（含 1 万规模阈值回归校验）。10 万规模完整压测已在独立命令实测通过，日常单测仅跑 1 万规模控制耗时。

### 2026-12-16 · F13 兼容性矩阵与仓库外沙盒验收框架
- 建立 `docs/COMPATIBILITY_MATRIX.md` 与 `scripts/compat_matrix.py`（接入 `AGENTS.md`），规范仓库外授权游戏副本的识别/提取/挂载/卸载哈希还原检查及兼容性台账校验，未实测项统一标注 `待验证`。
- `scripts/check.ps1` 通过 101 项 Python 单测。真实商业/同人游戏窗口渲染与原生存档读写待仓库外授权副本逐步补测。

### 2026-12-16 · F12 发布验收门禁与进程树清理
- 新增 `scripts/verify_release.py` 并接入 `.github/workflows/release.yml`，校验真实 Sidecar 启动/心跳/鉴权、进程树退出与端口释放、安装/原地升级/卸载后 `projects/` 用户数据保留，失败时输出 JSON 诊断报告并阻止发布；加固 `desktop/src-tauri/src/lib.rs` 退出时 Windows 进程树清理。
- 本机真实 `kotodeck-server` Sidecar（`20.9 MB`）、`scripts/check.ps1`（98 项单测）与 `cargo check --locked` 全部通过。未在无守护桌面会话下运行真实 NSIS `setup.exe` 安装包。

### 2026-12-16 · F10 提示词版本化与离线质量评估
- 新增 `core/translation/prompt_registry.py`，为翻译/人设/术语/精翻/校对提示词建立版本号与摘要，每次翻译记录模型、参数、提示词与术语表版本到 `prompt_runs.json`，并提供固定样本人名、控制符、返工率与估算费用对比评估。
- `scripts/check.ps1` 通过 95 项 Python 单测、文件规模（128 文件）与架构边界（92 文件）检查。未连接真实付费模型执行在线基准。

### 2026-12-16 · F11 历史模块拆分
- 分离作品指纹、安装版本、词库、存档、OCR 和翻译调度等职责，保留原函数体与旧导入路径。127 个文件检查通过，架构历史豁免为零。
- `check.ps1 -Full -SkipNpmCi` 通过 93 项 Python 测试、3 项前端测试、Vue 构建及 Cargo 检查。未验证真实游戏、原生交互及安装包。


### 2026-12-16 · F9 依赖与版本一致性
- 清洁 Python venv 安装 9 个固定版本，`pip check` 与 `check.ps1 -Full` 通过。统一后端与桌面预发布版本，新增两端清单与锁文件版本回归。未生成安装包。
### 2026-12-16 · F8 桌面交互回归
- `check.ps1 -Full -SkipNpmCi` 通过，覆盖升级失败重试、离线重连、扫盘入库预览、部分完成详情与取消。未覆盖原生对话框，MTool 导入预览待 A2 实现。

### 2026-12-16 · F7 引擎与翻译固定测试集
- 检验提取、JSON 导入、重复挂载、卸载文件哈希及通用模式。修复 RPG Maker、TyranoScript、Unity 测试样本卸载后入口或配置文件出现差异的问题。
- 修复日文人名和术语遇助词时提示缺失，覆盖换模型补译、旧译名质检、控制符、异常响应与场景锁定。完整 B0 产品功能仍待开发。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过 89 项测试、Vue 构建与 Cargo 检查。未运行真实游戏、付费模型或安装包。

### 2026-12-16 · F6 任务契约
- 自动流水线与桌面端对齐部分失败、挂载失败和历史响应。修复 Node 加载 Vite 环境变量及 CI 安装依赖顺序。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过 83 项测试（含 7 个共享样例）、Vue 构建及 Cargo 检查。下一步 F7。

### [2026-12-16] 完成专项 F5（存储盘点、数据归属、版本化迁移与历史样本兼容验证）
- **做了什么**：编写 `docs/DATA_MODEL.md`（全量存储盘点、长期标识、五类数据归属与读写/删除矩阵）；新增 `core/library/storage_migration.py` 并接入 `cache_store.py`、`catalog.py`、`project.py`、`packaging.py`、`rules.py`（实现 SQLite `PRAGMA user_version` / JSON `schema_version` / `.ntpack` `format_version` 版本校验、高版本停写 `HigherVersionDataError`、升级前一致性备份、分步回滚与跨介质崩溃恢复 `CrossMediaJournal`）；沉淀 `tests/fixtures/legacy/`（`v095_project` 与 `v095_sample.ntpack`）与 `tests/test_storage_migration_and_ownership.py`（79/79 单测全绿，同步下调 `project.py` 基线 591→587）。
- **核心改动文件**：`docs/DATA_MODEL.md`、`core/library/{storage_migration,cache_store,catalog,project,packaging}.py`、`core/translation/rules.py`、`scripts/file_size_baseline.json`、`AGENTS.md`、`tests/fixtures/legacy/*`、`tests/test_storage_migration_and_ownership.py`、`PROGRESS.md`。
- **下一步**：实施 **F6（API 与任务契约）**。

### [2026-12-16] 完成专项 F4（多 Agent 协作、环境隔离与五级验收规范）
- **做了什么**：编写 `docs/COLLABORATION.md`（一任务一分支/worktree 规范、高冲突重叠文件单一整合者、环境与端口隔离矩阵、不可隔离串行实机场景、五级交付门禁与 Diff 审查清单）与 `docs/TASK_CARD_TEMPLATE.md`；在 `core/common.py` 与 `run_server.py` 新增 `KOTODECK_PROJECTS_DIR` / `--data-dir` 隔离支持并新增 `TestDataDirIsolation` 单测（74/74 通过），完成临时双 worktree 并行开发、审查、合并与回归演练。
- **核心改动文件**：`docs/COLLABORATION.md`、`docs/TASK_CARD_TEMPLATE.md`、`core/common.py`、`run_server.py`、`AGENTS.md`、`tests/test_engineering_governance.py`、`PROGRESS.md`。
- **下一步**：实施 **F5（数据归属与可恢复迁移）**。

### [2026-12-16] 完成专项 F1（规范入口 `AGENTS.md`、架构边界 `docs/ARCHITECTURE.md` 与历史进度归档）
- **做了什么**：建立根目录 `AGENTS.md`（唯一简短导航入口与各模块局部约束）、编写 `docs/ARCHITECTURE.md`（七层职责、依赖规则矩阵及“JSON 导入 → 词库 → 挂载”全链路源码与测试索引）、将 Phase 0 ~ 专项 E 历史清单及早期日志归档至 `docs/PROGRESS_ARCHIVE.md`；核验入口导航链路并跑通 `.\scripts\check.ps1`（73/73 单测全绿）。
- **核心改动文件**：`AGENTS.md`、`docs/ARCHITECTURE.md`、`docs/PROGRESS_ARCHIVE.md`、`PROGRESS.md`。
- **下一步**：实施 **F4（多 Agent 协作与验收）**。

### [2026-12-16] 完成专项 F3（文件规模与依赖边界自动化检查）
- **做了什么**：新增 `scripts/file_size_baseline.json`（锁定 5 个 F11 历史超限文件基线，无自动重写）、`scripts/check_file_sizes.py`（`SIZE-001~004` 新文件超 500 拦截、历史文件增长拦截、缩小手动下调棘轮、例外字段校验）、`scripts/check_architecture.py`（AST 校验绝对/相对导入 `ARCH-001~004` 边界及 4 处历史 `core -> adapters.<engine>` 例外与动态导入提示），接入 `scripts/check.ps1` 并新增 `tests/test_engineering_governance.py`（73/73 测试全绿，CLI 违规退出码实测通过）。
- **核心改动文件**：`scripts/{file_size_baseline.json,check_file_sizes.py,check_architecture.py,check.ps1}`、`tests/test_engineering_governance.py`、`PROGRESS.md`。
- **下一步**：实施 **F1（规范入口 `AGENTS.md` 与架构地图 `docs/ARCHITECTURE.md`）**。

### [2026-12-16] 完成专项 F2（统一本地与 CI 检查入口 `scripts/check.ps1`）
- **做了什么**：新增 `scripts/check.ps1`（支持任意工作目录定位仓库、PowerShell 5.1+/7+、缺失工具提示与非零退出、`-Full` 前端与 Cargo 检查、安全占位 Sidecar 仅清理自建文件）；`.github/workflows/ci.yml` 统一调用 `./scripts/check.ps1 -Full`；`.github/workflows/release.yml` 增加非空真实 Sidecar 门禁。完成缺工具、正常默认、`-Full -SkipNpmCi` 保留真实 Sidecar、模拟失败用例、缺失 Sidecar 占位与清理 5 项实测。
- **核心改动文件**：`scripts/check.ps1`、`.github/workflows/ci.yml`、`.github/workflows/release.yml`、`PROGRESS.md`。
- **下一步**：实施 **F3（文件规模和依赖边界检查）**。

---

## 早期迭代日志（2026-12-15 ~ 2026-12-16，Phase 0 ~ 专项 E）

### [2026-12-16] 完成专项 E（一键批量刮削元数据与封面 + 游玩时长数据看板与年度热力图）
- **做了什么**：
  - 新增 `core/library/analytics.py`：实现 `record_play_session()`（在 `process_manager.py` 游戏退出时按日累加 `play_daily`）、`compute_library_analytics()`（游玩时长 Top 15 排行、状态/引擎分布、53 周年度游玩热力图与连续活跃天数）以及 `batch_scrape_projects()`（按本地库/DLsite/Bangumi/VNDB 优先级补全缺失译名、社团与封面，绝不覆盖人工已填数据，支持进度回调与取消）。
  - 新增 `server/routes_library.py` 并在 `server/app.py` 挂载 `GET /api/library/analytics` 与 `POST /api/library/batch-scrape`（走统一后台任务与互斥锁）。
  - 前端新增 `LibraryStatsModal.vue`（255 行）与 `BatchScrapeModal.vue`（213 行）并接入 `LibraryView.vue`（451 行）顶部工具栏，支持年度切换、点击排行直达工作台及 SSE 实时刮削进度。
  - 新增 `tests/test_library_analytics_and_batch_scrape.py`，全量测试 **68/68 通过**，前端 `vue-tsc && vite build` 零报错零警告。
- **核心改动文件**：`core/library/analytics.py`、`core/runtime/process_manager.py`、`server/{routes_library.py,app.py}`、`desktop/src/{api/projects.ts,views/LibraryView.vue,components/LibraryStatsModal.vue,components/BatchScrapeModal.vue}`、`tests/test_library_analytics_and_batch_scrape.py`、`docs/DECISIONS.md`。
- **下一步**：发布包含 **专项 C + 专项 D + 专项 E** 的 `v0.10.0-beta.3` 安装包并覆盖升级 `C:\software\KotoDeck` 进行全链路实机验收。

### [2026-12-16] 完成专项 D（全局热键 `Alt+Q` 截屏 OCR + Tauri 独立半透明局内悬浮窗）
- **做了什么**：
  - Rust 侧 `desktop/src-tauri/` 接入 `tauri-plugin-global-shortcut`，在 `tauri.conf.json` 新增独立无边框透明置顶窗口 `overlay`（`index.html?mode=overlay`），在 `lib.rs` 暴露 `toggle_overlay` / `show_overlay` / `hide_overlay` / `register_ocr_hotkey` 命令，默认绑定 `Alt+Q` 并在系统托盘菜单加入入口；本机 `cargo check` 零报错通过。
  - 前端 `main.ts` 按 `?mode=overlay` 分流挂载 `OverlayApp.vue`（455 行，严守 500 行红线），提供「截屏 OCR 即译」（截屏前自动隐藏防遮挡、支持复制与写入词库锁定）和「局内实时修译」（自动轮询最近 20 句、原地修改锁定与 AI 单句重翻），支持透明度切换与自动关联运行中游戏。
  - 主窗口底栏新增「悬浮窗」快捷入口，`stores/app.ts` 与 `SettingsView.vue` 自动同步/热更新全局热键配置；`vue-tsc && vite build` 零警告通过。
- **核心改动文件**：`desktop/src-tauri/{Cargo.toml,tauri.conf.json,capabilities/default.json,src/lib.rs}`、`desktop/src/{main.ts,api/overlay.ts,OverlayApp.vue,App.vue,stores/app.ts,views/SettingsView.vue}`、`docs/DECISIONS.md`。
- **下一步**：推进 **专项 E（游戏库一键批量刮削 + 游玩时长排行榜与年度游玩热力图）**。

### [2026-12-16] 完成专项 C 二期（上下文场景校对器与上下文覆盖层编辑）
- **做了什么**：
  - `server/project_helpers.py` 新增 `list_project_scenes()`（按场景汇总总句数/已翻数/QA 异常数）与 `get_scene_entries()`（按剧情顺序组装说话人、前句、后句、全局译文与 `context_entries` 上下文覆盖层），并顺手修复 `search_entries()` 缺失 `locked` 筛选的问题。
  - `server/routes_translate.py` 新增 `GET /api/projects/<id>/scenes` 与 `GET /api/projects/<id>/scene-entries`。
  - 前端新增 `SceneProofreader.vue`（407 行）嵌入 `TabDict.vue`（「全量词典 / 场景上下文」一键切换），支持左侧场景导航、QA 异常过滤、双击编辑后选择「保存全局」或「仅此上下文覆盖」、一键撤销覆盖层与 AI 单句重翻。
  - 新增 `tests/test_scene_proofreader.py`，全量测试 **65/65 通过**，前端 `vue-tsc && vite build` 零报错。
- **核心改动文件**：`server/project_helpers.py`、`server/routes_translate.py`、`desktop/src/{api/workbench.ts,views/workbench/SceneProofreader.vue,views/workbench/TabDict.vue}`、`tests/test_scene_proofreader.py`、`docs/DECISIONS.md`。
- **下一步**：启动 **专项 D（全局热键 `Alt+Q` 截屏 OCR + Tauri 独立半透明局内悬浮窗）**。

### [2026-12-16] 完成专项 C 一期（翻译质量评分系统 + 三层规则可视化面板 + CI 门禁加固）
- **做了什么**：
  - `core/translation/qa.py` 新增固定术语一致性检测（`term_mismatch`）与 `compute_quality_summary()`（0~100 质量分、S/A/B/C/D 评级、覆盖率/占位符异常率/残余外文率/一致性问题率/错位退化率/人工锁定率），并由 `server/routes_translate.py` 返回。
  - 前端新增 `QaScoreCard.vue`（106 行）嵌入 `TabDict.vue` 顶部，展示质检体检卡与按问题分类一键筛选；新增 `RulesPanel.vue`（214 行）嵌入 `TabMeta.vue` 下方，提供禁翻词典（DNT）、译前替换与译后修正（含正则开关）可视化管理。
  - `.github/workflows/ci.yml` 新增 Python `ruff check`（高危语法/未定义名）与 Rust `cargo check` 门禁。
  - 新增 `tests/test_qa_quality_and_rules.py`，全量测试 **63/63 通过**，前端 `vue-tsc && vite build` 零报错。
- **核心改动文件**：`core/translation/qa.py`、`server/routes_translate.py`、`desktop/src/{api/workbench.ts,views/workbench/QaScoreCard.vue,views/workbench/RulesPanel.vue,views/workbench/TabDict.vue,views/workbench/TabMeta.vue}`、`.github/workflows/ci.yml`、`tests/test_qa_quality_and_rules.py`。
- **下一步**：推进 **专项 C 二期**（上下文场景校对器，支持按场景/角色/前后文校对并写入上下文覆盖层）。

### [2026-12-16] 补全软件内自动检查更新、Beta 通道与 NSIS 静默原地升级
- **做了什么**：
  - 改造 `core/runtime/updater.py` 支持语义化预发布版本比较（`alpha < beta < rc < stable`）、自动优先挑选 GitHub Releases 中的 `*-setup.exe` NSIS 安装包，并新增 `schedule_nsis_upgrade()` 生成脱离父进程的静默原地覆盖重启脚本（`/S /D=<目录>` 保留 `projects/` 数据）；同步 `core/common.py` 基线版本至 `0.10.0`。
  - 后端 `server/routes_system.py` 将 `/api/update/apply` 接入统一任务中心（`task_type="update"`、`exclusive=True`），打包态自动触发 NSIS 静默升级。
  - 前端 `vite.config.ts` 注入 `package.json` 精确版本号 `__APP_VERSION__`；`stores/app.ts` 启动连接后延迟 2.5 秒自动静默检查更新并在底栏显示「发现新版本」徽章；独立出 `desktop/src/views/settings/UpdateCard.vue`（207 行）支持更新通道切换、代理加速前缀、更新日志预览与 SSE 进度条一键静默升级。
  - 新增 `tests/test_updater_nsis.py`，全量测试 **61/61 通过**，前端 `vue-tsc && vite build` 零报错。
- **核心改动文件**：`core/common.py`、`core/runtime/updater.py`、`server/routes_system.py`、`desktop/vite.config.ts`、`desktop/src/{vite-env.d.ts,api/system.ts,stores/app.ts,App.vue,views/SettingsView.vue,views/settings/UpdateCard.vue}`、`tests/test_updater_nsis.py`。
- **下一步**：打一版包含自动更新能力的 `v0.10.0-beta.2` 安装包覆装到 `C:\software\KotoDeck`，此后新版本即可直接在软件内一键自动升级。

### [2026-12-16] 完成专项 B 第二期（本地 `game_catalog.db` 与 DLsite/Bangumi/VNDB 多源刮削）
- **做了什么**：
  - 新增 `core/library/catalog.py`（SQLite WAL 作品/别名/外部 ID 三表），自动沉淀用户编辑与刮削确认的作品信息，并接入 `identity.py` 实现跨中英文名/别名桥接匹配（L3.5）。
  - 新增 `core/library/metadata_scraper.py` 并发聚合本地库 + DLsite（RJ 号）+ Bangumi（中文译名）+ VNDB（视觉小说原名/译名/社团），并提供安全封面下载器（仅 http/https、10MB 上限、魔数校验）。
  - 后端 `routes_projects.py` 新增 `/api/projects/<id>/metadata-search` 与 `/metadata-apply`；前端新增 `ProjectMetadataLookup.vue`（237 行）嵌入信息弹窗，支持候选预览与一键应用（含封面/仅名称）。
  - 新增 `tests/test_catalog_metadata.py`，全量测试 **58/58 通过**，前端 `vue-tsc && vite build` 零报错，同步更新 `ADR-006`。
- **核心改动文件**：`core/library/{catalog,metadata_scraper,identity,project}.py`、`server/routes_projects.py`、`desktop/src/{api/client,api/projects,components/ProjectMetadataLookup,components/ProjectInfoModal}.*`、`tests/test_catalog_metadata.py`、`docs/DECISIONS.md`。
- **下一步**：升级版本至 `v0.10.0-beta.1`，推送标签触发云端构建并下载安装包至 `D:\KotoDeck` 实机验收专项 A + 专项 B 全部能力。

### [2026-12-16] 完成专项 B 第一期（游戏作品化、中文译名/原名与多版本共存归类）
- **做了什么**：
  - 新增 `core/library/name_parser.py` 多段目录名清洗与版本/渠道/平台/RJ 号解析（保留续作号防误合并），升级 `core/library/identity.py` 四层综合识别。
  - 在 `core/library/project.py` 与 `server/routes_projects.py` 平滑扩展 `title_zh`、`original_title`、`aliases`、`rj_code` 与 `installations[]` 多版本管理（`/api/projects/open` 支持 `attach_to_project_id`，新增 `/api/projects/<id>/installations` 增/切/删接口）。
  - 升级前端游戏库卡片（优先中文译名 + 次级原名 + `N版本` 徽章 + 归入同作品引导）、工作台版本下拉切换与信息弹窗（拆分 `ProjectVersionsSection.vue` 严守 500 行红线）。
  - 新增 `tests/test_work_versions.py`（55/55 全通过），更新 `docs/DECISIONS.md`（ADR-006 已采纳）。
- **核心改动文件**：`core/library/{name_parser,identity,project}.py`、`server/routes_projects.py`、`desktop/src/{api/client,api/projects,views/LibraryView,views/WorkbenchView,components/ProjectInfoModal,components/ProjectVersionsSection}.*`、`tests/test_work_versions.py`、`docs/DECISIONS.md`。
- **下一步**：打包发布 `v0.10.0-beta.1` 安装包下到 `D:\KotoDeck` 实机体验，或继续推进专项 B 二期（`game_catalog.db` + DLsite/VNDB/Bangumi 元数据刮削）。

### [2026-12-16] 完成专项 A（v0.10.0-beta 稳定性与安全加固）
- **做了什么**：
  - 统一任务契约（`cancelled` 终态、规范化 `progress.percent`、同项目同类型 409 互斥）并修复 SSE 取消后连接关闭；同步更新前端 `projects.ts`、`TasksView`、`TabPipeline`、`App` 与 3 次失败离线重连感知。
  - 修复 `translator.py` 并发 worker 异常静默吞掉问题，输出 `worker_errors` 与 `partial_failure`。
  - 优化 `CacheStore`、`Project.stats()` 与 `runtime_translator.py` 走 SQLite 索引按需查询，消除运行期与列表页全表读取。
  - 加固 Runtime 安全边界：拦截外部网页 Origin（403）并落盘单游戏独立 `runtime_token` 隔离。
  - 清理全部文件句柄 `ResourceWarning`，新增 `tests/test_stability_v010.py`（52/52 通过），前端 `vue-tsc && vite build` 通过，补充 `ADR-005`/`ADR-006`。
- **核心改动文件**：`server/{tasks,app,routes_runtime,routes_system,routes_translate,routes_ocr}.py`、`core/library/{cache_store,project}.py`、`core/runtime/runtime_translator.py`、`core/translation/translator.py`、`adapters/{renpy,rpgmaker}/*`、`desktop/src/{api/projects,api/workbench,stores/app,App,views/TasksView,views/workbench/TabPipeline}.*`、`tests/test_stability_v010.py`、`docs/DECISIONS.md`。
- **下一步**：启动专项 B 第一期（多段名称标准化 + 版本号解析 + `title_zh`/原名 + 同作品多版本共存切换）。

### [2026-12-16] 完成 `core/` 业务域四子包拆分并保留同对象兼容薄壳
- **做了什么**：将 `core/` 下 20 个业务模块归类至 `translation/`（8）、`ocr/`（2）、`library/`（5）、`runtime/`（5）四个子包（`common.py`/`models.py` 保留在根层共享）；原路径保留 `sys.modules` 同对象映射薄壳，确保外部导入、`mock.patch` 与 PyInstaller 追踪零破坏；`compileall` 与 48/48 单元测试全通过。
- **核心改动文件**：`core/{translation,ocr,library,runtime}/*`、`core/*.py`（兼容薄壳）。
- **下一步**：打一版 `v0.10.0-alpha.2` 测试包下到 `D:\KotoDeck` 实机体验，或从 Backlog 挑选新功能（元数据刮削 / 游玩时长看板 / 新引擎适配）。

### [2026-12-16] 归档 `tests/` 历史回归测试至 `tests/regression/`
- **做了什么**：将 8 个按阶段/版本号命名的历史测试归档至 `tests/regression/`，规范 `test_tyrano.py` → `test_adapter_tyrano.py`，补齐包 `__init__.py`；实测 `python -m unittest discover -s tests -v` 递归发现 48/48 全部通过。
- **核心改动文件**：`tests/__init__.py`、`tests/regression/*`、`tests/test_adapter_tyrano.py`。
- **下一步**：评估并推进 `core/` 业务域梳理，或打包发布 `v0.10.0-alpha.2` 测试版至 D 盘。

### [2026-12-16] 设置页落地多模型方案（LLM Profiles）管理并拆分 `TabLlm.vue`
- **做了什么**：对接 `/api/llm/profiles` 补齐多套大模型方案的新增、编辑、删除与一键切换主力模型能力，将 `SettingsView.vue` 从 585 行拆薄至 371 行，独立出 `TabLlm.vue`（497 行）；`vue-tsc && vite build` 零报错通过。
- **核心改动文件**：`desktop/src/api/system.ts`、`desktop/src/views/settings/TabLlm.vue`、`desktop/src/views/SettingsView.vue`。
- **下一步**：归档 `tests/` 历史回归测试并评估 `core/` 业务域子包拆分，或打一版 `v0.10.0-alpha.2` 测试包下到 D 盘实测。

### [2026-12-16] 补齐游玩状态筛选、元数据/封面管理与跨版本升级入口
- **做了什么**：新增游玩状态（未玩/在玩/通关/弃坑）与收藏筛选条（带实时计数）及卡片状态徽章；工作台总控栏支持一键切换游玩状态，并新增 `ProjectInfoModal` 集中管理标题/备注/官中模式/封面更换与自动搜寻/跨版本升级/运行期漏翻导入；`vue-tsc && vite build` 零报错通过。
- **核心改动文件**：`desktop/src/constants/playStatus.ts`、`desktop/src/components/ProjectInfoModal.vue`、`desktop/src/views/{LibraryView,WorkbenchView}.vue`、`desktop/src/api/{client,projects}.ts`、`desktop/src/stores/app.ts`。
- **下一步**：继续推进 Phase 4（如设置页多套 LLM Profile 切换、或按业务域拆分 `core/` 子包与归档 `tests/regression/`）。

### [2026-12-15] 清理冗余老板键并推送 `v0.10.0-alpha.1` 触发云端桌面端构建
- **做了什么**：移除 `tauri-plugin-global-shortcut` 与 `Alt+B` 老板键；将开发测试版本号调整为 `0.10.0-alpha.1`，为 `release.yml` 补齐 `prerelease` 自动标记，并推送 `main`、`v0.9.5-legacy` 与 `v0.10.0-alpha.1` 标签触发 GitHub Actions 构建。
- **核心改动文件**：`desktop/src-tauri/{Cargo.toml,tauri.conf.json,capabilities/default.json,src/lib.rs}`、`desktop/{package.json,package-lock.json}`、`.github/workflows/release.yml`。
- **下一步**：查看 GitHub Actions 构建产物，下载测试 Windows 桌面端安装包。

### [2026-12-15] 完成 Phase 4 桌面端原生壳与 Sidecar/CI 打包链路
- **做了什么**：在 Rust 侧补齐系统托盘（关闭最小化托盘）、全局老板键 `Alt+B` 与退出杀 Sidecar；改造 `build_exe.py` 与 `ci.yml`/`release.yml` 适配 Tauri 2 + PyInstaller Sidecar，实测产出 20.0 MB `kotodeck-server` Sidecar 且握手/心跳正常。
- **核心改动文件**：`desktop/src-tauri/{Cargo.toml,capabilities/default.json,src/lib.rs}`、`build_exe.py`、`.github/workflows/{ci,release}.yml`、`.gitignore`。
- **下一步**：本机安装 Rust + VS C++ 生成工具后运行 `python build_exe.py`（或推送 `v2.0.0-alpha.1` Tag 由 GitHub Actions 自动产出桌面安装包）。

### [2026-12-15] 完成 Phase 3 全部前端页面：任务中心、存档中心与设置页
- **做了什么**：封装 `src/api/system.ts` 并落地 `TasksView.vue`、`SavesView.vue` 与 `SettingsView.vue`（3 Tab），全部接入 `App.vue` 导航；`vue-tsc --noEmit && vite build` 零报错通过，5 大核心页面全部闭环。
- **核心改动文件**：`desktop/src/api/system.ts`、`desktop/src/views/{Tasks,Saves,Settings}View.vue`、`desktop/src/App.vue`。
- **下一步**：进入 Phase 4（Tauri 2 托盘与全局热键、打包脚本/CI 适配、或本机启动 `run_server.py` + `vite dev` 联调体验）。

### [2026-12-15] 完成 Phase 3 切片 2：「页面 2：游戏工作台」（5 个平铺 Tab）
- **做了什么**：封装 `src/api/workbench.ts`（含 SSE 任务流订阅）并落地 `WorkbenchView.vue` 及 5 个独立子组件（流水线、词典校对、人设术语、图片 OCR、导出工具），接入 `App.vue` 且通过 `vue-tsc && vite build`。
- **核心改动文件**：`desktop/src/api/workbench.ts`、`desktop/src/views/WorkbenchView.vue`、`desktop/src/views/workbench/Tab{Pipeline,Dict,Meta,Ocr,Export}.vue`、`desktop/src/App.vue`。
- **下一步**：构建 Phase 3 切片 3 — 「页面 3：任务中心」、「页面 4：存档中心」与「页面 5：设置（3 Tab）」，完成全部前端页面闭环。

### [2026-12-15] 完成 Phase 3 切片 1：全局应用壳与「页面 1：游戏库」
- **做了什么**：落地 Pinia 全局状态与轮询、Toast/确认弹窗、左侧可折叠 4 入口导航与底部状态栏；完成游戏库海报墙（搜索、引擎筛选、4:3/3:4 切换、单游戏添加与批量扫盘入库、悬停启动），`vue-tsc && vite build` 零报错通过。
- **核心改动文件**：`desktop/src/api/projects.ts`、`desktop/src/stores/{app,toast}.ts`、`desktop/src/components/{ToastHost,ScanModal}.vue`、`desktop/src/views/LibraryView.vue`、`desktop/src/App.vue`。
- **下一步**：构建 Phase 3 切片 2 — 「页面 2：游戏工作台」（顶部总控栏 + 翻译流水线 / 词典校对 / 人设术语 / 图片 OCR / 导出工具 5 个平铺 Tab）。

### [2026-12-15] 完成 Phase 2：搭建 `desktop/` 脚手架并跑通联调构建
- **做了什么**：初始化 `desktop/`（Vue 3 + TS + Tailwind v4 + Pinia + Tauri v2 薄壳），配齐 v2 `capabilities/default.json` 与 Sidecar 退出防僵尸清理；封装 `src/api/client.ts` 并通过 `vue-tsc && vite build` 与 `run_server.py` 联调实测。
- **核心改动文件**：`desktop/package.json`、`desktop/src-tauri/*`、`desktop/src/api/client.ts`、`desktop/src/App.vue`、`.gitignore`。
- **下一步**：进入 Phase 3，先搭建全局框架（Pinia Store、Toast/确认弹窗、状态栏）并完成「页面 1：游戏库」完整交互。

### [2026-12-15] 完成 Phase 1：移除旧前端与 Python 后端纯 API 化拆分
- **做了什么**：备份图标至 `assets/` 并移除 `web/`、`start_desktop.py`、`启动NextTrans.bat`；新增 `run_server.py`；将 `server/app.py` 从 50KB 拆薄至 11.8KB，补齐任务 SSE 推送与本地/Tauri 安全 CORS；全量 48 项单元测试全部通过。
- **核心改动文件**：`run_server.py`、`server/app.py`、`server/routes_{system,llm,projects,translate}.py`、`tests/test_p0_fixes.py`、`tests/test_v081_review_fixes.py`。
- **下一步**：进入 Phase 2，在根目录初始化 `desktop/`（Vue 3 + TS + Tailwind + Pinia + Tauri 2 配置），打通与本地 Python 后端的首次联调。

### [2026-12-15] 落盘 v2.0 四件套工程文档与 UI 蓝图
- **做了什么**：在本地仓库写入 `CLAUDE.md`、`PROGRESS.md`、`docs/DECISIONS.md` 与 `docs/UI_DESIGN.md`，确立 Python 纯后端 + Vue 3 + Tauri 2 演进路线与简洁四入口 UI 布局。
- **核心改动文件**：`CLAUDE.md`、`PROGRESS.md`、`docs/DECISIONS.md`、`docs/UI_DESIGN.md`。
- **下一步**：确认工作区现有 3 个未提交改动，打 `v0.9.5-legacy` 标签留档，随后进入 Phase 1（移除旧前端、新增 `run_server.py` 并拆分 `server/app.py`）。


## 2027-01-01 从 PROGRESS 移入的两周窗口之前日志

### 2026-12-18 · 游戏中文名称与公认译名多级智能补全（Steam 简中源 + 真中文防污染 + AI 社区公认译名）
- 真中文校验与多源公认译名：`game_inspector.py` 新增 `is_real_chinese_title` 与 `extract_local_chinese_title`（从 RPGM `System.json`、Ren'Py `tl/schinese` 及中文目录提取标题，拦截 VNDB 纯英文假 `zh-Hans` 污染并在 `auto-fill-covers` 中自动清洗）；`metadata_scraper.py` 新增 `scrape_steam`（`cc=US&l=schinese` 免 Key 拉取 Steam 官方简体中文名与横版封面）及 DLsite `locale=zh_CN/zh_TW` 中文标题查询。
- 四级中文译名补全器：新增 `core/library/title_translator.py` 与 `/api/library/translate-titles`，按「本地配置 → 多源权威库（Steam/DLsite/Bangumi/VNDB）→ 大模型玩家社区公认译名 → 免 Key 在线翻译兜底」四层补全 `title_zh` 并完整保留日/英原名在副标题。
- 桌面端交互与全局显示统一：游戏库首页（`LibraryCollectionsBar.vue`）、作品详情表单（`DetailOverviewTab.vue`）与批量刮削弹窗（`BatchScrapeModal.vue`）均支持「一键中文名 / 智能获取中文名」，`CoverScrapeGallery.vue` 与批量刮削同步开放 Steam 简中源，`SavesView.vue` 等视图统一展示中文标题；`check.ps1 -Full -SkipNpmCi` 全绿（Python 191、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 自带中文代码探测与极简界面、多版本底层编译指纹区分、详情页存档定位与 WebDAV 云设置直达
- 新增 `core/library/game_inspector.py` 并接入 `project.py`/`installations.py`/`routes_library.py`：入库及老项目自动检测自带中文语言包（Unity `zh-hans`/`schinese`、Ren'Py `tl/`、RPGM `System.json`、Tyrano 脚本）默认设为 `official_zh`；从 PE COFF `TimeDateStamp`、引擎二进制头与差异上级目录提取真实编译日期、技术指纹与 `is_newest_build` 并支持自定义版本备注名。
- 自带中文极简模式（`WorkbenchView.vue`/`DetailVersionsTab.vue`/`DetailHealthTab.vue`/`ProjectLaunchOptionsSection.vue`）：`official_zh` 下自动隐藏翻译工作台、翻译进度、挂载状态、原版启动、词库升级与漏翻回收等无关元素。
- 存档自动定位与云存档设置：扩展 `save_detection.py`（补齐 Tyrano/Generic）与 `/api/saves/open-dir`，新增 `ProjectSavesCard.vue` 直接展示本游戏存档路径/文件数、打开存档文件夹、立即备份、WebDAV 同步及跳转云存档设置（`SavesView.vue` 顶栏同步补齐「云存档设置」按钮）；`check.ps1 -Full -SkipNpmCi` 全绿（Python 190、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 修复 Project.stats 缺失 cover 字段导致封面不显示，并支持候选按匹配度置顶与自动采用
- `core/library/project.py` `stats()` 补齐 `cover` 与 `cover_is_icon` 字段（修复封面已下载入库但前端 `v-if="project.cover"` 恒为 `false` 无法渲染的 Bug），前端所有封面图片统一兼容 `cover || has_cover` 并附加 `updated_at` 防缓存。
- `core/library/batch_scrape.py` 新增 `rank_metadata_results_for_project`（按同作品匹配分置顶精确命中并标记 `relation: same`）与 `auto_apply_best_online_match`（入库 `auto_scrape` 及无封面/仅 EXE 图标进入 `CoverScrapeGallery.vue` 时自动采用第一项最佳匹配封面与资料）。
- `.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 189、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 游戏库秒开快照、双大菜单（游戏详情/翻译工作台）、PE 图标封面提取与可视化刮削画廊
- 启动与整理体验：`app.ts` 持久化本地游戏库快照实现 0ms 秒开渲染并在连接后静默调用 `/api/library/auto-fill-covers` 为无封面老项目补提封面；`LibraryView.vue` 在批量整理模式下隐藏遮挡悬停按钮改为勾选角标，`LibraryCollectionsBar.vue` 新增全选当前与反选；新增带封面对比的 `VersionMatchModal.vue`。
- 封面与刮削升级：新增 `core/library/pe_icon_extractor.py` 纯 Python 提取 Windows `.exe` 内嵌高清图标兜底，`metadata_scraper.py` 支持无 RJ 号时按游戏名关键词通过 DLsite 联想反查官方高清封面，`/cover` 路由支持 `Ctrl+V` 剪贴板 `data_b64` 与图片直链。
- 详情与工作台双大菜单：重构 `WorkbenchView.vue`（后于 12-19 压平为 UI v2 单行头 + 5 Tab），新增 `desktop/src/views/detail/{DetailOverviewTab,CoverScrapeGallery,DetailVersionsTab,DetailHealthTab}.vue`；`check.ps1 -Full -SkipNpmCi` 全绿（Python 188、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 修复启动假断连、游戏库移出入口、本地 .rpa/.rpgmvp 封面提取与批量刮削体验
- `desktop/src/stores/app.ts` 与 `LibraryView.vue`：Tauri 桌面端首次连接等待从 6s 增至 25s，新增连接中提示、3s 后台静默自动重连与桌面端友好报错；新增「移出游戏库 / 批量移出」（仅删记录不删游戏文件）。
- 新增 `core/library/cover_extractor.py` 并接入 `project_helpers.py` / `routes_projects.py`：本地自动封面支持 Ren'Py `.rpa` 只读提取、RPG Maker `.rpgmvp`/`.png_` 免密钥标题图还原、TyranoScript 与 Unity 目录扫描。
- `core/library/batch_scrape.py`、`analytics.py` 与 `BatchScrapeModal.vue`：修复缺封面字段 `!p.has_cover -> !p.cover`，预览改为 4 并发并清洗 `[DL版]`/`[汉化]` 等括号杂音，透传展示 `source_errors` 与跳过原因；`check.ps1 -Full -SkipNpmCi` 全绿（Python 187、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 更新 README.md 并升级版本至 0.10.0-beta.7
- 重写根目录 `README.md`，对齐 Tauri v2 + Vue 3 + Python 纯 API 后端架构、5 类引擎/通用模式范围、A1~D2 完整功能与 `scripts/check.ps1` 验证/打包说明。
- 同步将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 6 处版本号升级至 `0.10.0-beta.7`。

### 2026-12-18 · 修复中文 project_id 路由解码错误与扫盘多版本归并失效
- `server/app.py` 与 `server/routes_system.py` 在拆分路径段后对 URL 百分号编码的 `project_id`/动作段执行 `urllib.parse.unquote`，修复含中文/日文 `project_id` 报 `非法的 project_id` 并保持 `validate_project_id` 目录穿越拦截。
- `core/library/identity.py` `scan_games_root` 补齐 `matched` 布尔字段，`desktop/src/components/ScanModal.vue` 移除硬编码 `force_new: true`，默认跳过已入库项并支持自动归并同作品不同版本（可切换关闭）。
- 新增 `tests/test_routes_projects.py` 与 `desktop/tests/unit/scanModal.test.ts`，`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 185、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。
