# KotoDeck 文档中心（`docs/`）

> 本目录按照 **「现行架构与工程规范」**、**「交互原型」** 与 **「历史立项及阶段归档」** 三层进行组织，避免已完成的历史计划书干扰日常开发与 AI 检索上下文。根目录总入口请先看 [../AGENTS.md](../AGENTS.md)。

---

## 1. 根目录必读入口

| 文档 | 定位 |
|---|---|
| [../README.md](../README.md) | 面向玩家与外部开发者的产品功能概览、安装运行、打包与 CLI 指南 |
| [../AGENTS.md](../AGENTS.md) | AI 编码助手与新开发者的唯一总导航入口、统一验证命令与模块局部约束 |
| [../CLAUDE.md](../CLAUDE.md) | 核心开发准则、Tauri v2 / Python 版本红线、业务禁区与单文件 `500` 行熔断纪律 |
| [../PROGRESS.md](../PROGRESS.md) | 当前基线状态、已交付里程碑速览、待推进 Backlog 与近期迭代日志 |
| [../contracts/README.md](../contracts/README.md) | 前后端 HTTP / SSE 任务契约 Schema、跨语言共享样例与破坏性变更检查说明 |

---

## 2. 现行架构、数据与质量规范（`docs/*.md`）

| 文档 | 核心内容 | 何时查阅 |
|---|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 七层架构职责、AST 静态校验边界（`ARCH-001~004`）、F11 拆分映射及「JSON 导入 → 词库 → 挂载」全链路源码与测试定位 | 定位模块、新增路由或跨层调用前 |
| [UI_DESIGN.md](UI_DESIGN.md) | 桌面端 UI v2 规范：无边框 `48px` 一体化单顶栏、单屏单工具栏、右侧快启抽屉、单游戏 5 Tab 压平、三套语义主题 Token | 修改 `desktop/src/` 页面、抽屉、弹窗或样式前 |
| [DATA_MODEL.md](DATA_MODEL.md) | SQLite（`cache.db` / `game_catalog.db` / `history.db`）、`meta.json`、`.ntpack` 与存档库的数据归属、Schema 版本迁移与崩溃恢复 | 修改持久化存储结构、导入导出或数据迁移前 |
| [DECISIONS.md](DECISIONS.md) | 架构决策记录（`ADR-001 ~ ADR-013`），记录技术选型、Runtime 安全隔离、多版本归并、原生热路径与中文有无及统一词库口径 | 评估重设计或疑惑“为什么这样实现”时 |
| [COMPATIBILITY_MATRIX.md](COMPATIBILITY_MATRIX.md) | 各引擎与仓库外授权真实游戏副本的沙盒零残留哈希校验及局内兼容性台账（`scripts/compat_matrix.py`） | 修改 `adapters/` 钩子或登记新游戏实测结果时 |
| [PERFORMANCE_BASELINE.md](PERFORMANCE_BASELINE.md) | 1 万 / 10 万条词库导入、按需查询、增量切分耗时与峰值内存回归基线（`scripts/benchmark_performance.py`） | 修改词库读写、统计查询或大表分页算法前 |
| [COLLABORATION.md](COLLABORATION.md) | 多 Agent 并行 Git worktree 分工、`--data-dir` / `--port` 隔离矩阵、五级验收标准与独立审查清单 | 多会话并行开发或合并代码审查前 |
| [TASK_CARD_TEMPLATE.md](TASK_CARD_TEMPLATE.md) | 单任务开发卡标准模板（目标、范围、兼容要求、验证命令与剩余风险） | 派发独立子任务或填写合并说明时 |

---

## 3. 交互式 UI 原型（`docs/prototypes/`）

| 文件 | 说明 |
|---|---|
| [prototypes/kotodeck-ui-v2-prototype.html](prototypes/kotodeck-ui-v2-prototype.html) | 基于 OpenDesign 构建的自包含高保真交互原型（内置深曜石/暖墨炭/暖纸白三主题、三种菜单栏布局实时对比切换器、全 5 大视图与局内连续 OCR 伴随浮窗，双击即可在浏览器运行） |

---

## 4. 历史立项书与阶段归档（`docs/archive/`）

> 以下文档保留历史立项、阶段记录与任务快照，供溯源备查；任务记录中列出的后续计划以其实际状态为准。**日常开发请以第 1、2 节的现行规范及 PROGRESS 为准**。

| 归档文档 | 历史阶段与用途 |
|---|---|
| [archive/PROGRESS_ARCHIVE.md](archive/PROGRESS_ARCHIVE.md) | `v0.9.5-legacy → v0.10.0-beta.6` 历史阶段清单（Phase 0~4、专项 A~E）及 `2026-12-15 ~ 2026-12-17` 完整迭代流水归档 |
| [archive/PLAN_ENGINEERING_GOVERNANCE_F.md](archive/PLAN_ENGINEERING_GOVERNANCE_F.md) | 专项 F（F1 ~ F15 工程治理与长期维护）原始立项计划书（15 项已全部完成） |
| [archive/PLAN_PRODUCT_ENHANCEMENTS_ABC.md](archive/PLAN_PRODUCT_ENHANCEMENTS_ABC.md) | 产品增强第一批（A1~C2）、第二批（A3~C4）及 D1~D4 原始立项与交接任务书 |
| [archive/BLUEPRINT_INITIAL.md](archive/BLUEPRINT_INITIAL.md) | 项目早期「静态结构化提取 + 运行期非侵入 Hook」双轨架构概念立项草稿 |
| [archive/COMPETITOR_ANALYSIS_V071.md](archive/COMPETITOR_ANALYSIS_V071.md) | 早期 `NextTrans v0.7.1` 同类工具调研与代码安全审计报告（所列缺陷均已修复） |
| [archive/DOCUMENT_CLEANUP_2027-01-01.md](archive/DOCUMENT_CLEANUP_2027-01-01.md) | 母本恢复入仓、文档归档、现行口径与 v0.20.43 验证记录 |
| [archive/REPOSITORY_CLEANUP_2027-01-01.md](archive/REPOSITORY_CLEANUP_2027-01-01.md) | 全目录文件盘点、旧开发副本无损归档、逐目录处置与后续代码合并顺序 |

## 5. 实测母本、现行结果与历史报告（`测试/`）

| 入口 | 用途 |
|---|---|
| [测试资料总索引](../测试/README.md) | 区分当前规格、最近两版验收、历史报告和不入仓的本地对照数据 |
| [官中对照试验索引](../测试/官中对照试验/README.md) | 00 / 04 / 05 / 06 母本、逐款评估、固定参考工具和备份位置 |
| [全库抓取率 CSV](../测试/官中对照试验/12-v0.20.42-全库抓取率.csv) / [JSON](../测试/官中对照试验/12-v0.20.42-全库抓取率.json) | 当前固定输入的机器可读汇总；比例只适用于列明资源 |
| [最近方向与实施记录](../测试/KotoDeck-下一步方向评估-2026-12-31.md) | 当前方向及逐版本实施记录 |
| [历史实测与方案归档](../测试/archive/README.md) | 旧报告、旧规格、01 / 02 / 03 与开工提示词，保留原文供追溯 |
