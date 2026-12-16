# PROGRESS.md — KotoDeck 演进路线与开发存档点

> 给自己和 AI 看的项目进度总控表。每次新开对话先读 `CLAUDE.md` 和本文件，按勾选顺序推进，做完一项勾一项。

---

## 当前状态（每次迭代覆盖更新此区）

- **当前基线版本**：`v0.9.5-legacy` → `v0.10.0-beta.3`（Phase 1 ~ 4 + 专项 A ~ E + 自动更新全部完成）
- **当前阶段**：专项 F 工程治理（第一、二阶段按 F2 → F3 → F1 → F4 → F5 → F6 → F7 推进；已完成 F2、F3，下一步 F1）
- **目标架构**：`Python 纯 API 后端 (core/ + adapters/ + server/)` + `Vue 3 + TS + Tailwind CSS` + `Tauri 2 (Rust 薄壳)`
- **回归测试命令**：`.\scripts\check.ps1`（完整检查加 `-Full`；当前 73/73 单测通过，0 ResourceWarning）
- **当前已知约束 / 坑点**：
  - `server/app.py` 已瘦身至 ~11.8KB，新增 `GET /` 与 `/api/auth/handshake` 纯 JSON 握手（仅回环返回 Token）及 `/api/tasks/<id>/stream` SSE 推送。
  - 本机环境：`Python 3.13.2`、`Node v24.19.0`、`npm 11.17.0`、`rustc/cargo 1.100.1`（`C:\software\rust`）、`VS 2022 Build Tools`（`C:\software\VSBuildTools`）已全部就绪。
  - Tauri 2 严禁混用 v1 的 `allowlist`；Sidecar 退出时必须主动 `kill` 子进程防僵尸端口占用。

---

## 总任务清单（按阶段垂直切片推进）

### Phase 0：文档体系与开发护栏（当前阶段）
- [x] 确立 v2.0 目标技术栈（Python 纯后端 + Vue 3 + Tauri 2，直接推倒旧前端）
- [x] 建立根目录 `CLAUDE.md`（AI 开发规范与红线）
- [x] 建立根目录 `PROGRESS.md`（本文件：路线图与迭代存档）
- [x] 建立 `docs/DECISIONS.md`（架构决策记录 ADR）
- [x] 建立 `docs/UI_DESIGN.md`（桌面端界面布局与交互蓝图）
- [x] 为当前代码打上 Git Tag `v0.9.5-legacy` 留档
- [x] 更新 `BLUEPRINT.md` 中桌面端章节，与 Tauri 2 + Vue 3 架构对齐
- [ ] 准备独立测试沙盒目录（不入 Git），放入最小 RPG Maker 与 Unity 测试样本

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
- [x] 跑通联调验证：`npm run build` 零报错通过，`run_server.py` 握手与 `/api/projects` 实测通过（待本机安装 Rust 后即可 `npm run tauri dev`）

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

### 专项 F：工程治理与长期维护（当前优先，按 F2 → F3 → F1 → F4 → F5 → F6 → F7 推进）
- [x] **F2 · 统一检查入口**：新增 `scripts/check.ps1`（默认 Ruff/JS/编译/单测，`-Full` 追加前端与 Cargo 检查及安全占位 Sidecar 管理），CI 复用 `./scripts/check.ps1 -Full`，`release.yml` 拒绝空占位 Sidecar。
- [x] **F3 · 文件规模和依赖边界检查**：新增 `scripts/file_size_baseline.json`、`scripts/check_file_sizes.py`、`scripts/check_architecture.py` 与 `tests/test_engineering_governance.py` 并接入 `scripts/check.ps1`（锁定 5 个历史超限文件基线、拦截新增超限/基线反弹/反向或跨引擎导入）。
- [ ] **F1 · 规范入口与模块职责**：建立 `AGENTS.md` 与 `docs/ARCHITECTURE.md`。
- [ ] **F4 · 多 Agent 协作与验收**：分支/worktree、隔离规范、任务卡与合并演练。
- [ ] **F5 · 数据归属与可恢复迁移**：`docs/DATA_MODEL.md`、版本迁移与 `tests/fixtures/legacy/` 兼容校验。
- [ ] **F6 · API 与任务契约**：`contracts/` 契约定义与前后端共用样例回归。
- [ ] **F7 · 引擎与翻译固定测试集**：多引擎最小目录与模拟模型翻译固定集。

### 远期功能增强池（Backlog，主架构稳固后再挑着做）
- [x] 多源元数据刮削增强（DLsite RJ 号 / VNDB / Bangumi 译名、社团与封面补全，已在专项 B 二期落地）
- [x] CI 流程增加静态检查（Python `ruff` + 前端 `vue-tsc` + Rust `cargo check`，已在专项 C 一期落地）
- [ ] 更多引擎适配器扩展（如 Wolf RPG、吉里吉里）

---

## 迭代日志（按时间倒序，每次开发完追加）

### [2026-12-16] 完成专项 F3（文件规模与依赖边界自动化检查）
- **做了什么**：新增 `scripts/file_size_baseline.json`（锁定 5 个 F11 历史超限文件基线，无自动重写）、`scripts/check_file_sizes.py`（`SIZE-001~004` 新文件超 500 拦截、历史文件增长拦截、缩小手动下调棘轮、例外字段校验）、`scripts/check_architecture.py`（AST 校验绝对/相对导入 `ARCH-001~004` 边界及 4 处历史 `core -> adapters.<engine>` 例外与动态导入提示），接入 `scripts/check.ps1` 并新增 `tests/test_engineering_governance.py`（73/73 测试全绿，CLI 违规退出码实测通过）。
- **核心改动文件**：`scripts/{file_size_baseline.json,check_file_sizes.py,check_architecture.py,check.ps1}`、`tests/test_engineering_governance.py`、`PROGRESS.md`。
- **下一步**：实施 **F1（规范入口 `AGENTS.md` 与架构地图 `docs/ARCHITECTURE.md`）**。

### [2026-12-16] 完成专项 F2（统一本地与 CI 检查入口 `scripts/check.ps1`）
- **做了什么**：新增 `scripts/check.ps1`（支持任意工作目录定位仓库、PowerShell 5.1+/7+、缺失工具提示与非零退出、`-Full` 前端与 Cargo 检查、安全占位 Sidecar 仅清理自建文件）；`.github/workflows/ci.yml` 统一调用 `./scripts/check.ps1 -Full`；`.github/workflows/release.yml` 增加非空真实 Sidecar 门禁。完成缺工具、正常默认、`-Full -SkipNpmCi` 保留真实 Sidecar、模拟失败用例、缺失 Sidecar 占位与清理 5 项实测。
- **核心改动文件**：`scripts/check.ps1`、`.github/workflows/ci.yml`、`.github/workflows/release.yml`、`PROGRESS.md`。
- **下一步**：实施 **F3（文件规模和依赖边界检查）**。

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
