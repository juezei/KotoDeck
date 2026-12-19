# PROGRESS.md — KotoDeck 演进路线与开发存档点

> 给自己和 AI 看的项目进度总控表。每次新开对话先读 [AGENTS.md](AGENTS.md)、[CLAUDE.md](CLAUDE.md) 和本文件，按勾选顺序推进，做完一项勾一项。
> 已完成的历史阶段（Phase 0 ~ Phase 4、专项 A ~ E）与早期迭代日志已归档至 [docs/PROGRESS_ARCHIVE.md](docs/PROGRESS_ARCHIVE.md)。

---

## 当前状态（每次迭代覆盖更新此区）

- [x] A2 离线导入修复已通过回归。发布时需同步更新 Python Sidecar，旧后端未确认离线模式时桌面端停止自动挂载。

- **当前基线版本**：`v0.10.0-beta.7`（含中文/日文 `project_id` 路由解码修复、扫盘多版本自动归并修复与新版 `README.md`；上一已发布版本 `v0.10.0-beta.6`，Phase 0 ~ 4 + 专项 A ~ E 归档见 [docs/PROGRESS_ARCHIVE.md](docs/PROGRESS_ARCHIVE.md)）
- **当前阶段**：产品增强第一批 **A1 / A2 / B0 / B1 / C1 / C2**、第二批 **A3 / A4 / B2 / B3 / B4 / C3 / C4** 及 **D2（局内 OCR 增强）** 已完成并通过全量回归；下一步可按需推进 D1（实机兼容性验收）或 D3（新引擎评估）。
- **目标架构**：`Python 纯 API 后端 (core/ + adapters/ + server/)` + `Vue 3 + TS + Tailwind CSS` + `Tauri 2 (Rust 薄壳)`（详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)）
- **回归测试命令**：`.\scripts\check.ps1`（完整检查加 `-Full`，178 项 Python、20 项组件与 2 项浏览器测试）。
- **当前已知约束 / 坑点**：
  - 跨端契约测试需本地 TypeScript。完整检查先准备依赖，已有 `desktop/node_modules` 时可加 `-SkipNpmCi`。
  - `server/app.py` 已瘦身至 ~11.8KB，业务路由拆至 `server/routes_*.py`；`core/` 拆为 `translation/`、`ocr/`、`library/`、`runtime/` 四子包并保留根目录兼容薄壳。
  - F11 后 5 个历史超限文件和 4 处架构例外均已清理。兼容导入及新模块索引见 [架构文档](docs/ARCHITECTURE.md)。
  - 本机环境：`Python 3.13.2`（`ruff 0.17.7`、`Pillow 13.0.0`）、`Node v24.19.0`、`npm 11.17.0`、`rustc/cargo 1.100.1`（`C:\software\rust`）、`VS 2022 Build Tools`（`C:\software\VSBuildTools`）已全部就绪。
  - Tauri 2 严禁混用 v1 的 `allowlist`；Sidecar 退出时必须主动 `kill` 子进程防僵尸端口占用。

---

## 历史里程碑索引

- **Phase 0 ~ Phase 4 & 专项 A ~ E（`v0.9.5-legacy` → `v0.10.0-beta.3`）**：全部核心功能已交付并归档至 [docs/PROGRESS_ARCHIVE.md](docs/PROGRESS_ARCHIVE.md)。

---

## 当前任务清单

### 专项 F：工程治理与长期维护（当前优先，按 F2 → F3 → F1 → F4 → F5 → F6 → F7 推进）
- [x] **F2 · 统一检查入口**：新增 `scripts/check.ps1`（默认 Ruff/文件规模/架构边界/JS/编译/单测，`-Full` 追加前端与 Cargo 检查及安全占位 Sidecar 管理），CI 复用 `./scripts/check.ps1 -Full`，`release.yml` 拒绝空占位 Sidecar。
- [x] **F3 · 文件规模和依赖边界检查**：新增 `scripts/file_size_baseline.json`、`scripts/check_file_sizes.py`、`scripts/check_architecture.py` 与 `tests/test_engineering_governance.py` 并接入 `scripts/check.ps1`（锁定 5 个历史超限文件基线、拦截新增超限/基线反弹/反向或跨引擎导入）。
- [x] **F1 · 规范入口与模块职责**：建立根目录 `AGENTS.md`（总导航入口与局部模块约束）、`docs/ARCHITECTURE.md`（七层架构边界与“JSON 导入 → 词库 → 挂载”全链路索引）及 `docs/PROGRESS_ARCHIVE.md`（历史阶段与早期日志归档）。
- [x] **F4 · 多 Agent 协作与验收**：新增 `docs/COLLABORATION.md`、`docs/TASK_CARD_TEMPLATE.md`，支持 `KOTODECK_PROJECTS_DIR` / `run_server.py --data-dir` 多实例数据目录隔离并新增隔离单测，完成双任务并行 Git worktree 合并与回归演练。
- [x] **F5 · 数据归属与可恢复迁移**：建立 `docs/DATA_MODEL.md` 与 `core/library/storage_migration.py`（SQLite `PRAGMA user_version` + `schema_migrations` 审计、升级前一致性备份、失败自动回滚、跨介质日志 `CrossMediaJournal` 中断恢复与高版本停写保护），新增 `tests/fixtures/legacy/` 历史样本与 `tests/test_storage_migration_and_ownership.py`。
- [x] **F6 · API 与任务契约**：`contracts/` 契约、破坏性变更检测与跨语言样例，统一部分失败和取消状态。
- [x] **F7 · 引擎与翻译固定测试集**：`tests/test_engine_matrix.py` 与 `tests/test_translation_matrix.py` 覆盖六种游戏目录场景和离线模拟模型。
- [x] **F8 · 前端交互**：完整检查运行 Vitest 和 Playwright。默认使用 Windows Edge，可用 `KOTODECK_BROWSER` 切换已安装的浏览器通道。测试使用本地 15420 端口及模拟 API。
- [x] **F9 · 依赖与构建版本**：Windows Python 3.13 环境执行 `python -m pip install -r requirements-dev.txt`。CI 使用 Node 22、Rust stable，完整检查执行 `npm ci` 和 `cargo check --locked`。依赖升级单独提交，需重跑干净安装与完整检查。
- [x] **F11 · 历史模块拆分**：保留兼容入口，补充 `tests/test_module_compatibility.py`。
- [x] **F10 · 提示词与质量**：新增 `core/translation/prompt_registry.py`（提示词版本注册表、每次执行记录模型/参数/提示词/词库版本至 `prompt_runs.json`、固定样本人名/控制符/返工率/费用对比评估）并接入 `translator.py` 与 `tests/test_prompt_versioning_and_eval.py`。
- [x] **F12 · 发布验收**：新增 `scripts/verify_release.py` 与 `tests/test_release_verification.py` 并接入 `.github/workflows/release.yml`（真实 Sidecar 启动/心跳/鉴权/退出端口释放校验、NSIS 安装/升级/卸载用户数据保留、失败保留诊断报告并阻止发布），加固 Tauri 退出进程树清理。
- [x] **F13 · 兼容性矩阵**：建立 `docs/COMPATIBILITY_MATRIX.md`、`scripts/compat_matrix.py` 与 `tests/test_compatibility_matrix.py`（仓库外授权游戏副本沙盒烟测与零残留哈希还原、未实测统一标注 `待验证`）。
- [x] **F14 · 性能基准**：新增 `scripts/benchmark_performance.py`、`scripts/perf_baseline.json`、`docs/PERFORMANCE_BASELINE.md` 与 `tests/test_performance_benchmark.py`（测量 1 万/10 万条词库导入、按需查询、增量任务与项目列表加载耗时及峰值内存并设定回归阈值）。
- [x] **F15 · 诊断恢复**：新增 `core/runtime/diagnostics.py`、`tests/test_diagnostics_and_recovery.py` 与 `/api/diagnostics/*` 路由（幂等按大小轮转日志、自动脱敏诊断 ZIP 导出排除密钥/用户名路径/游戏正文、空间统计、只读备份清理影响预览与隔离沙盒恢复演练）。

### 产品增强第一批（见 [docs/KotoDeck产品增强与开发交接.md](docs/KotoDeck产品增强与开发交接.md)）
- [x] **A1 · 现成词典匹配预览和安全导入**：拆分只读解析预览（`core/library/dict_preview.py`，供 A1/B0 共用）与安全导入回滚（`core/library/dict_import.py`），接入 `import-dict-preview` / `import-dict` / `dict-snapshots` / `import-dict-rollback` 路由与 `desktop/src/api/dictImport.ts`，保留 `names_only`/`polish_base` 与历史词库兼容。
- [x] **A2 · 桌面端“使用已有翻译”**：工作台 `TabPipeline.vue` 并列提供“使用已有翻译”与“自主翻译”，新增 `ExistingTranslationPanel.vue` / `ExistingStatusBanner.vue` / `DictPreviewDetails.vue`；支持 Tauri v2 选择与拖放、A1 预览、无 API Key 离线导入/挂载/启动/切回原版与回滚、`pack_only` 运行期零模型请求、独立展示“已入库 / 已生成挂载文件 / 已验证游戏内显示”及 Generic/Unity 专项提示。
- [x] **B0 · 保留习惯译名，重新精翻全文**：复用 A1 只读解析底座，新增 `core/translation/{name_locks,name_enforcement,retranslate_preserve}.py`、`server/routes_name_locks.py` 与 `desktop/src/api/nameLocks.ts`；支持旧 JSON 译名候选与冲突提取、全名/简称/昵称/敬称独立锁定与显式解锁、译前锁名注入、译后一致性检出与定向重试（绝不静默通过）、同形普通词防误伤、默认不沿用旧文风、增量范围重译与旧方案快照切回。
- [x] **B1 · 自主翻译完成报告与失败重试**：补齐 `translator.py`（`reused`/`translated`/`failed`/`skipped`/`all_failed`/`cancelled`）与 `pipeline.py`（`mount_on_partial_failure` 显式策略与取消拦截后续阶段）；新增 `desktop/src/api/taskReport.ts` 与 `TaskReportSummary.vue`，在 `TabPipeline.vue` 与 `TasksView.vue` 一致展示四项统计、挂载状态、仅重试失败项与继续/重试挂载操作。
- [x] **C1 · 批量刮削防止混淆续作**：新增 `core/library/scrape_matcher.py`（按作品编号、原名、续作/FD/重制标识与开发商校验同一作品再合并，禁止 `Moon 2` 错配 `Moon` 本篇封面）与 `core/library/batch_scrape.py`（只读预览、保留手工字段与 `_batch_scrape_history/` 批次撤销），接入 `/api/library/batch-scrape/{preview,apply,history,undo}` 路由与 `BatchScrapeModal.vue` 预览/冲突确认/撤销交互。
- [x] **C2 · 存档恢复可回滚**：新增 `core/library/save_restore.py` 并接入 `core/library/saves.py` 与 `server/routes_saves.py`（`/api/saves/restore-preview` 与 `/api/saves/restore`）；先校验压缩包 CRC 与磁盘可用空间、在临时目录完整解压验证、预检目标文件占用与可写性，默认合并语义、完整替换前列明将删除文件并要求显式确认，中途失败自动回滚原存档且保留可追溯安全备份 ID；同步更新 `SavesView.vue`。

### 产品增强第二批（后续增强池 P1）
- [x] **A3 · 译文包管理**：新增 `core/library/translation_packs.py`、`CacheStore.apply_pack_entries`、`server/routes_packs.py`、`desktop/src/api/translationPacks.ts` 与 `TranslationPacksManager.vue`；支持每款游戏保存多套译文包（JSON/zlib、`.ntpack`、当前词库快照），记录作者、来源、适配版本、文件摘要与启用状态，切换包时彻底清除上一包独有译文并完整保留用户个人修改（全局与上下文锁定）及 OCR 词条。
- [x] **A4 · 游戏更新与继承**：新增 `core/library/upgrade_diff.py`（只读沙盒提取新版原文并归类可复用/新增/变更/失效/冲突五类项），升级 `pipeline.upgrade_project_version()`（保留旧版至 `installations`、支持 `translate_only_added` 精准仅补译新增、无 API Key 关闭补译亦可升级），`routes_projects.py` `launch` 支持按 `install_id` 直接启动旧版本；前端新增 `UpgradeDiffPreview.vue` 并为 `ProjectVersionsSection.vue` 增加单版本启动入口。
- [x] **B2 · 预算与队列**：新增 `core/translation/budget.py`（按模型配置单价、区分预估与实际累计用量账本 `usage_ledger.json`、`BudgetGuard` 预算暂停与 `RateLimitBackoff` 指数退避）及 `core/translation/task_queue.py`（`_task_queue.json` 脱敏持久化与重启中断恢复）；接入 `translator.py`、`pipeline.py`、`server/routes_queue.py`、`BudgetEstimateCard.vue` 与 `TasksView.vue` 可续传队列。
- [x] **B3 · 翻译质量**：新增 `core/translation/{quality_presets,scene_summary,proofreader,quality_eval}.py` 与 `server/routes_quality.py`；支持 6 套风格预设、角色语气/自称/口癖注入、章节摘要生成与上下文注入、多模型按角色分工（`translate`/`ui`/`summary`/`proofread`）、独立校对管线与固定样本质量/费用对比评估；前端新增 `QualityControlsCard.vue` 挂入 `TabPipeline.vue`。
- [x] **B4 · 翻译记忆和版本历史**：新增 `core/library/translation_memory.py`（`_translation_memory.db` 项目/系列/全局三层复用、短句与多义词强制场景确认、来源追溯）与 `core/library/version_history.py`（独立 `history.db` 记录单句/整批修改、版本对比、单句与整批撤销）；接入 `server/routes_memory.py`、`live-override` 自动记账及 `TabDict.vue` / `MemoryHistoryPanel.vue`。
- [x] **C3 · 游戏库和启动**：新增 `core/library/collections.py`（8 个内置 + 自定义智能集合、批量整理标签/收藏/游玩状态、安全目录迁移 `relocate`/`move`、按日期分组的存档时间线）与 `core/runtime/launch_service.py`（每游戏启动参数 `launch_args`、原版启动临时卸载并在退出后恢复挂载、单游戏退出自动备份）；接入 `LibraryCollectionsBar.vue`、`ProjectLaunchOptionsSection.vue`、`WorkbenchView.vue` 原版启动按钮与 `SaveTimelineList.vue`。
- [x] **C4 · 游戏健康检查**：新增 `core/runtime/{health_check,health_repair}.py` 与 `server/routes_health.py`；支持 6 项只读体检（主程序与目录、版本记录、挂载依赖、挂载残留、中文字体、存档与备份），提供单项安全修复（重探主程序、切换有效版本、重新挂载、一键清理残留、开启自动中文字体、立即备份）与脱敏诊断报告 ZIP 导出（附 `project_health.json`，排除密钥/用户名路径/游戏正文）；前端新增 `ProjectHealthModal.vue` 挂入 `WorkbenchView.vue`。
- [x] **D2 · 局内 OCR 增强**：新增 `core/ocr/live_ocr.py`、`server/routes_live_ocr.py`、`desktop/src/api/liveOcr.ts` 与 `LiveOcrOverlayPanel.vue`（挂入 `OverlayApp.vue`），扩展 `core/ocr/screen_ocr.py`；支持按游戏记忆多个识别区域、无弹窗连续识别、dHash 稳定帧与文本去重、项目词库/人工锁/OCR 缓存优先、窗口失焦自动暂停、双语对照展示、历史记录搜索及局内校对锁定回写（同步记入版本历史与翻译记忆）。

### 远期功能增强池（Backlog，专项 F 第一、二批完成后恢复产品迭代）
- [x] 多源元数据刮削增强（DLsite RJ 号 / VNDB / Bangumi 译名、社团与封面补全，已在专项 B 二期落地）
- [x] CI 流程增加静态检查（Python `ruff` + 前端 `vue-tsc` + Rust `cargo check`，已在专项 C 一期落地）
- [ ] 更多引擎适配器扩展（如 Wolf RPG、吉里吉里）

---

## 迭代日志（按时间倒序，每次开发完追加；更早记录见 [docs/PROGRESS_ARCHIVE.md](docs/PROGRESS_ARCHIVE.md)）

### 2026-12-19 · 底层二进制真实作品版本号提取与大模型联网搜索（Google Search Grounding）查公认译名
- 新增 `core/library/version_detector.py` 并接入 `game_inspector.py` 与 `ProjectVersionsSection.vue`：纯 Python 解压 UnityFS `data.unity3d`（LZ4 块）及 `globalgamemanagers` 提取 `PlayerSettings.bundleVersion`（如 `v1.1.0` vs `v1.0.5b`），兼容 Ren'Py `.rpy`/`.rpyc`、RPGM/Tyrano 配置与通用 EXE `ProductVersion`；多版本列表新增醒目 `vX.Y.Z` 胶囊徽章。
- 大模型联网搜译名：`core/translation/llm.py` 与 `title_translator.py` 在查询中文译名时自动启用官方联网搜索能力（Gemini 原生 `tools: [{"google_search": {}}]`、OpenRouter `:online`、通义百炼 `enable_search: true`，不支持的中转站遇 HTTP 400 自动无感降级普通对话）；加固 `is_real_chinese_title` 过滤 `【中英日韩】` 伪中文标签；`check.ps1` 全绿（Python 193 单测全过）。

### 2026-12-19 · 游戏中文译名默认静默全自动补全、详情页全名称展示与设置页名称显示模式
- 默认静默自动补全：去除首页冗余手动按钮，启动（`app.ts` `autoResolveMissingTitles`）与新游戏入库（`project_helpers.py` `ensure_auto_cover`）默认在后台静默清洗假中文名并按「本地配置 → Steam/DLsite/Bangumi/VNDB 公认译名 → AI 译名 → 免 Key 直译」自动补全所有游戏中文译名。
- 突出中文与详情页全显示：游戏库卡片主标题醒目突出中文译名；`WorkbenchView.vue` 详情页顶部横幅大字突出主标题并完整并列展示中文名、日/英原名、目录名与开发商/社团。
- 设置页显示偏好切换：`settings_store.py`、`titleDisplay.ts` 与 `SettingsView.vue`（界面与快捷键）新增 `title_display_mode`（突出中文+原名副标题 / 仅中文 / 突出原名+中文副标题 / 仅原名 4 种模式即时预览与持久化）与 `auto_translate_titles` 开关；`check.ps1 -Full -SkipNpmCi` 全绿（Python 191、Vitest 24、Playwright 2、Vue 构建、Cargo 检查）。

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
- 详情与工作台双大菜单：重构 `WorkbenchView.vue` 为「游戏详情 / 翻译工作台」双一级大菜单，新增 `desktop/src/views/detail/{DetailOverviewTab,CoverScrapeGallery,DetailVersionsTab,DetailHealthTab}.vue`；`check.ps1 -Full -SkipNpmCi` 全绿（Python 188、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 修复启动假断连、游戏库移出入口、本地 .rpa/.rpgmvp 封面提取与批量刮削体验
- `desktop/src/stores/app.ts` 与 `LibraryView.vue`：Tauri 桌面端首次连接等待从 6s 增至 25s，新增连接中提示、3s 后台静默自动重连与桌面端友好报错；卡片悬停层与 `LibraryCollectionsBar.vue` 批量整理栏新增「移出游戏库 / 批量移出」（仅删记录不删游戏文件）。
- 新增 `core/library/cover_extractor.py` 并接入 `project_helpers.py` / `routes_projects.py`：本地自动封面支持 Ren'Py `.rpa` 只读提取、RPG Maker `.rpgmvp`/`.png_` 免密钥标题图还原、TyranoScript 与 Unity 目录扫描。
- `core/library/batch_scrape.py`、`analytics.py` 与 `BatchScrapeModal.vue`：修复缺封面字段 `!p.has_cover -> !p.cover`，预览改为 4 并发并清洗 `[DL版]`/`[汉化]` 等括号杂音，透传展示 `source_errors` 与跳过原因；`check.ps1 -Full -SkipNpmCi` 全绿（Python 187、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-18 · 更新 README.md 并升级版本至 0.10.0-beta.7
- 重写根目录 `README.md`，对齐 Tauri v2 + Vue 3 + Python 纯 API 后端架构、5 类引擎/通用模式范围、A1~D2 完整功能与 `scripts/check.ps1` 验证/打包说明。
- 同步将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 6 处版本号升级至 `0.10.0-beta.7`，准备推送标签触发 GitHub Actions 云端发版。

### 2026-12-18 · 修复中文 project_id 路由解码错误与扫盘多版本归并失效
- `server/app.py` 与 `server/routes_system.py` 在拆分路径段后对 URL 百分号编码的 `project_id`/动作段执行 `urllib.parse.unquote`，修复含中文/日文 `project_id` 报 `非法的 project_id` 并保持 `validate_project_id` 目录穿越拦截。
- `core/library/identity.py` `scan_games_root` 补齐 `matched` 布尔字段，`desktop/src/components/ScanModal.vue` 移除硬编码 `force_new: true`，默认跳过已入库项并支持自动归并同作品不同版本（可切换关闭）。
- 新增 `tests/test_routes_projects.py` 与 `desktop/tests/unit/scanModal.test.ts`，`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 185、Vitest 23、Playwright 2、Vue 构建、Cargo 检查）。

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
