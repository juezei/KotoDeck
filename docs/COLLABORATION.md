# COLLABORATION.md — KotoDeck 多 Agent 协作、环境隔离与验收规范

> 本文档定义多开发者 / 多 AI Agent 并行协作时的分支隔离、共享文件协调、运行环境隔离、任务卡记录与五级验收门禁规范。

---

## 1. 分支与 Git Worktree 规范

1. **一任务一分支**：严禁多个独立任务混在同一分支或同一工作区开发中。
   - 工程治理 / 工具链：`chore/<id>-<slug>`（如 `chore/f4-collab-workflow`）
   - 架构重构（无新功能）：`refactor/<id>-<slug>`（如 `refactor/f11-split-saves`）
   - 产品功能：`feat/<id>-<slug>`（如 `feat/a3-work-view`）
   - 缺陷修复：`fix/<id>-<slug>`
2. **并行开发必须使用独立 Git Worktree**：
   当同时推进两个及以上互不阻塞的任务时，禁止共用同一个工作目录切换分支，必须为每个任务创建独立 worktree：
   ```powershell
   # 示例：在仓库上级目录创建两个独立 worktree
   git worktree add ..\KotoDeck-wt-f5 -b chore/f5-data-model main
   git worktree add ..\KotoDeck-wt-f6 -b chore/f6-api-contracts main

   # 任务合并并验证完成后及时清理
   git worktree remove ..\KotoDeck-wt-f5
   ```
3. **重构与功能严格分 Commit**：架构拆分/文件瘦身与新增业务逻辑禁止混合在同一个 Commit 或同一个任务卡中。

---

## 2. 共享接口与重叠文件整合机制

### 2.1 共享接口先定契约
涉及前后端交互、跨模块调用或持久化数据结构变更的任务，并行编码前必须先冻结字段契约（见 `contracts/` 与 `docs/DATA_MODEL.md`）：
- 明确请求路径、请求体/响应体字段名、类型、可选性与默认值。
- 明确错误码（如 `400` 参数错误、`403` Origin 拒绝、`409` 任务互斥冲突）及 SSE 终态。
- 契约确认后再分头实现后端路由与前端 UI，避免联调阶段反复返工。

### 2.2 高冲突重叠文件指定唯一整合者
以下共享文件在并行开发中最易发生冲突，统一由**当前批次整合者（Integrator）**负责合入，其他分支仅在任务卡中声明所需变更摘要，不直接并发改写：

| 重叠文件 | 冲突风险 | 整合规则 |
|---|---|---|
| `PROGRESS.md` | 多方同时勾选与追加日志导致覆盖 | 仅由整合者在任务合入 `main` 时统一更新状态与迭代日志 |
| `scripts/file_size_baseline.json` | 历史文件行数棘轮基线冲突 | 仅在对应拆分任务合入时由整合者按实测行数更新 |
| `server/app.py` | 路由注册表冲突 | 新路由优先独立为 `server/routes_<domain>.py`，仅在 `app.py` 挂接一行分发 |
| `desktop/src/App.vue` / `SettingsView.vue` | 导航与设置入口冲突 | 新增弹窗/Tab 独立为子组件，主壳挂载点由整合者统一合入 |

---

## 3. 现有配置能力与多任务环境隔离矩阵

启动并行实例或自动化验收前，必须按下列隔离矩阵隔离状态与端口，严禁直接指向开发主目录的 `projects/` 或真实游戏安装目录：

| 资源维度 | 现有配置 / 隔离方式 | 并行隔离要求 |
|---|---|---|
| **项目数据目录 (`PROJECTS_DIR`)** | 环境变量 `KOTODECK_PROJECTS_DIR` 或 `python run_server.py --data-dir <dir>` | 每个任务使用独立临时目录（如 `$env:TEMP\kotodeck-wt-<task>`），默认 `<repo>/projects` 仅用于单人主开发 |
| **SQLite 数据库** | 随 `PROJECTS_DIR` 自动隔离：`<data-dir>/<project_id>/cache.db` 与 `<data-dir>/_catalog/game_catalog.db` | 禁止多进程共用同一 `cache.db` 或 `game_catalog.db`；单测使用 `tempfile.TemporaryDirectory()` |
| **全局设置 (`_settings.json`)** | 随 `PROJECTS_DIR` 自动隔离：`<data-dir>/_settings.json` | 测试 API Key、更新通道或热键配置时在隔离 `--data-dir` 下写入 |
| **存档备份库 (`save_backup_dir`)** | 默认 `<data-dir>/_saves_vault`，亦可在设置或接口中传入独立目录 | 还原/同步测试必须使用独立临时备份库，严禁指向真实 `_saves_vault` |
| **游戏样本目录** | 始终使用复制的最小测试副本（`tests/fixtures/` 或临时目录） | 挂载/卸载测试严禁直接操作真实游戏原目录，确保零污染 |
| **后端 HTTP / SSE 端口** | `python run_server.py --host localhost --port <port>` | 主开发默认 `8765`；并行实例分配独立回环端口（如 `18765`、`18766`） |
| **前端 Vite 开发端口** | `VITE_API_BASE=http://localhost:<port> npm run dev -- --port <vite_port>` | 绑定对应后端端口并使用独立 Vite 端口（如 `15173`、`15174`） |
| **构建产物目录** | 独立 Git worktree 自带独立 `desktop/dist` 与 `desktop/src-tauri/target` | 不要跨 worktree 共享 `target/` 或临时 `binaries/` 占位文件 |

### 不可隔离、必须串行执行的实机测试
以下场景涉及操作系统全局单例资源，**严禁并行执行**，必须排队串行验收：
1. **Tauri Release 模式完整包启动**：`desktop/src-tauri/src/lib.rs` 在 Release 模式下固定拉起 `--port 8765` Sidecar，同一台机器只能运行一个 Release 实例。
2. **OS 全局快捷键（`Alt+Q`）与系统托盘交互**：Windows 全局热键注册与系统托盘图标为桌面会话级共享状态。
3. **本机生产目录覆装与卸载验证**：涉及 `C:\software\KotoDeck` 与 `D:\KotoDeck` 安装包的安装、NSIS 静默原地升级与卸载残留检查。

---

## 4. 任务卡与五级交付状态规范

### 4.1 任务卡要求
每项独立任务开始与交付时，必须填写标准任务卡（模板见 [docs/TASK_CARD_TEMPLATE.md](TASK_CARD_TEMPLATE.md)），完整记录：
- **用户目标**、**起始提交（Base Commit）**、**前置依赖**、**改动范围**
- **兼容要求与回滚办法**
- **验收样例（成功样例 + 故意失败/边界样例）**
- **验证命令与实际结果（含未验证项说明）**、**剩余风险**

### 4.2 五级交付状态定义

| 状态 | 准入条件 | 必需证据 |
|---|---|---|
| **1. 代码完成** | 功能或治理代码已按任务范围实现，未混入无关重构，单文件不超过 500 行（或符合基线） | 分支提交哈希与 `git diff --stat` |
| **2. 自测通过** | 本地运行 `.\scripts\check.ps1`（涉及前端/Rust 时运行 `-Full`）全部通过，且覆盖正反验收样例 | 实际命令行输出、退出码 `0` 与新增用例名称 |
| **3. 独立审查** | 由非编写者（或独立审查轮次）对照 `git diff` 逐项核查架构边界、兼容红线、错误处理与测试充分性 | 审查清单结论（通过 / 发现问题及修复提交） |
| **4. 目标环境验收** | 在真实目标环境（Windows 桌面端 / 真实 Sidecar / 样本游戏目录）走通端到端操作 | 实机操作步骤、进程/端口清理确认与结果记录 |
| **5. 已发布** | 已合入 `main`、通过 `scripts/bump_version.py` 同步 6 处版本号与 `PROGRESS.md`、打上 `v*.*.*` Tag 并通过 `release.yml` 产出安装包与 `latest.json` | Git Tag、Release 构建链接与 `.sha256` 校验信息 |

> **远端打包三轨渠道**：日常 `push main` 仅触发 `ci.yml`；实机测包（状态 4）优先使用 `gh workflow run release.yml --ref main` 获取 7 天预览 Artifact（或推送 `vX.Y.Z-beta.N` 进 Beta 通道预发布），验收通过后再推送 `vX.Y.Z` 正式 Tag 进入 Stable 通道。

### 4.3 独立审查检查清单（以实际 Diff 为准）
审查者必须基于 `git diff <base>..HEAD` 核对以下 5 项，不采信口头声明：
1. **边界合规**：未触发 `ARCH-001~004` 与 `SIZE-001~004`，Rust 壳未混入业务逻辑。
2. **数据与旧项目兼容**：现有 `projects/<id>/meta.json`、`cache.db`、`.ntpack` 与 MTool JSON 均可无损读取。
3. **异常与资源清理**：无静默吞异常（`except: pass`），文件句柄/网络连接/子进程均有显式释放。
4. **测试有效性**：新增测试不仅断言“成功返回”，还覆盖至少 1 个失败/非法输入/边界分支。
5. **文档同步**：接口/数据模型/治理规则变更已同步更新对应文档与交付记录。
