# AGENTS.md — KotoDeck 仓库导航与开发入口

> 本文件面向所有 AI 编码助手与新加入的开发者，提供唯一、简短的项目总入口。核心开发红线与历史决策不在此重复抄录，请按下方索引直接跳转正文。

## 新会话与交接

1. **恢复现场**　读本页和 [CLAUDE.md](CLAUDE.md)，再读 [任务导航](docs/agent/INDEX.md) 与 [当前状态](docs/agent/CURRENT.md)。按后者定位 [PROGRESS.md](PROGRESS.md) 的当前状态、待办和有关记录。先查 `git status -sb`、`git log -1 --oneline`，分清分支、未提交改动和记录基线。
2. **接任务**　明确业务目标、验收样例和涉及模块。只加载命中的模块页和下表必读规范，先检索 [ADR](docs/DECISIONS.md)、历史问题和[已知文档偏差](docs/agent/DRIFT.md)。沿调用链核实实现、调用方和测试，评估跨层影响后说明方案。重大决策冲突、破坏性或越权操作先说明风险并确认。
3. **收尾**　对照 Git 差异和实际验证结果，逐项检查模块、架构、数据、API、ADR、状态、任务与变更记录。重要变化同步到对应原处，无实质变化不刷日期。并行任务由整合者统一写共享状态。执行[维护与交接协议](docs/agent/MAINTENANCE.md)，如实交代未验证项，遵守本次授权范围。

---

## 1. 必读文档索引

| 文档 | 用途 | 何时阅读 |
|---|---|---|
| [CLAUDE.md](CLAUDE.md) | 最高开发准则、技术栈版本红线、核心业务禁区与代码防腐烂纪律 | **每次开始任何任务前必读** |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 系统分层架构、现有依赖与目标边界、典型链路（JSON 导入 → 词库 → 挂载）源码与测试定位 | 定位模块、新增接口或跨层改动前必读 |
| [docs/DATA_MODEL.md](docs/DATA_MODEL.md) | 持久化存储盘点（SQLite/JSON/`.ntpack`/存档）、长期标识、归属层级、版本迁移与故障恢复规范 | 修改数据结构、导入导出、迁移或存储格式前必读 |
| [docs/PERFORMANCE_BASELINE.md](docs/PERFORMANCE_BASELINE.md) | 1 万/10 万词库规模性能基线与回归阈值（`scripts/benchmark_performance.py`） | 修改词库查询、批量导入、统计或任务切分算法前必读 |
| [docs/COMPATIBILITY_MATRIX.md](docs/COMPATIBILITY_MATRIX.md) | 引擎与仓库外授权游戏副本兼容性矩阵及沙盒验收命令 | 改动引擎适配器、Loader 钩子或登记实机兼容性前必读 |
| [contracts/README.md](contracts/README.md) | 前后端接口与任务契约（`task_contract.schema.json`、跨语言共用样例与破坏性变更检查器） | 修改后台任务、SSE 推送、流水线结果或 API 响应字段前必读 |
| [docs/COLLABORATION.md](docs/COLLABORATION.md) | 多 Agent 分支/worktree 协作、环境与端口隔离矩阵、五级验收与独立审查清单（任务卡见 [docs/TASK_CARD_TEMPLATE.md](docs/TASK_CARD_TEMPLATE.md)） | 并行开发、填写任务卡或执行合并审查前必读 |
| [PROGRESS.md](PROGRESS.md) | 当前基线状态、已交付里程碑速览、待推进 Backlog 与近期迭代日志（历史归档见 [docs/archive/PROGRESS_ARCHIVE.md](docs/archive/PROGRESS_ARCHIVE.md)） | 领取任务或提交收尾更新进度时必读 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 架构决策记录（ADR-001 ~ ADR-013），解释历史防坑、现行业务口径与架构取舍原因 | 怀疑某处设计“为什么这么写”时必读 |
| [docs/UI_DESIGN.md](docs/UI_DESIGN.md) | 桌面端 UI v2 无边框 `48px` 顶栏一体化壳、单行工具栏、5 Tab 压平规范与三套语义主题契约（交互原型见 [docs/prototypes/](docs/prototypes/kotodeck-ui-v2-prototype.html)） | 修改 `desktop/src/` 页面、抽屉或弹窗前必读 |
| [docs/README.md](docs/README.md) | `docs/` 现行规范、契约、交互原型与 `docs/archive/` 历史立项归档总目录 | 查找专项历史立项书或浏览全部文档时阅读 |

---

## 2. 统一验证、本地运行与远端打包命令

所有检查统一通过 `scripts/check.ps1` 执行（支持从任意子目录运行，PowerShell 5.1+ / 7+ 通用）：

```powershell
# 日常提交前默认检查（Ruff 关键错误 + 文件规模 + 架构边界 + Markdown 导航 + JS 语法 + Python 编译 + 全量单测）
.\scripts\check.ps1

# 完整检查（追加前端 npm ci + vue-tsc/vite build + Rust cargo check）
.\scripts\check.ps1 -Full

# 本地已有 node_modules 时快速跑完整检查
.\scripts\check.ps1 -Full -SkipNpmCi
```

目录整理前可生成逐文件元数据、占用、重复项与本地工作区状态清单（仅写盘点结果，不自动清除）：

```powershell
python scripts/audit_repository.py --out cache/repository-audit/latest
```

首轮盘点、保留项和后续合并顺序见 [仓库整理记录](docs/archive/REPOSITORY_CLEANUP_2027-01-01.md)。

本地开发启动（Debug 模式前后端分离；并行多实例时用 `--port` 与 `--data-dir` 隔离）：
```powershell
python run_server.py --port 8765
# 并行隔离实例示例：python run_server.py --port 18765 --data-dir "$env:TEMP\kotodeck-wt-a"
# 另开终端：cd desktop && npm run tauri dev
```

远端打包与发版（GitHub Actions `.github/workflows/release.yml`，**通过本机 `gh` CLI 与 `git push` 触发**，不依赖额外的 GitHub MCP 工具；`ci.yml` 仅跑测试不出包）：
```powershell
# 1. 内部预览打包（不发 Release、不影响正式用户，产物保留 7 天 Actions Artifact）
gh workflow run release.yml --ref main
gh run list --workflow release.yml -L 3       # 查看最新 run ID 后可用 `gh run watch <id>` 跟踪
# 构建成功后下载预览安装包：gh run download <run_id> -n kotodeck-win64-preview-<run_number>

# 2. 同步升级 6 处版本号（不会自动 commit/push，支持 --dry-run 与 --check）
python scripts/bump_version.py 0.20.9          # 正式版（Stable 通道）
# 或预发布版（Beta 通道，GitHub Pre-release，不影响 Stable 自动更新）：
# python scripts/bump_version.py 0.20.9-beta.1

# 3. 核对 diff、更新 PROGRESS.md 并跑完 .\scripts\check.ps1 后，提交并推 Tag 触发正式发布：
git commit -am "chore(release): bump v0.20.9"
git tag v0.20.9
git push origin main v0.20.9
```

---

## 3. 关键模块局部约束（集中索引，不依赖嵌套文件自动加载）

- **`core/`（业务核心：`translation/`、`ocr/`、`library/`、`runtime/`）**：
  - 严禁导入 `server` 或 `server.*`（由 `scripts/check_architecture.py` `ARCH-001` 强制拦截）。
  - 禁止新增对 `adapters.<engine>.*` 内部实现的直接导入（`ARCH-004`），统一通过 `adapters` 注册表或 `adapters.base.EngineAdapter` 调用。
  - 根目录 `core/*.py` 为向后兼容薄壳，保持 `sys.modules` 同对象映射，勿删除。
  - F11 已拆分 5 个历史超限模块。文件规模和架构检查现无历史豁免，子模块位置见 `docs/ARCHITECTURE.md`。保留历史兼容导入路径。
- **`adapters/`（引擎适配器：`renpy/`、`rpgmaker/`、`tyrano/`、`unity/`、`generic/`）**：
  - 严禁导入 `server`（`ARCH-002`）或跨引擎导入其他 `adapters.<other_engine>`（`ARCH-003`）。
  - 挂载必须非侵入式，保证 `uninstall_hook` 零残留还原，绝不覆写游戏原始资源。
- **`server/`（本地 HTTP / SSE 纯 API 网关）**：
  - 仅负责路由分发、鉴权（`X-NT-Token`）、Origin 校验与 SSE 推送；禁止托管旧版静态网页，禁止向 `server/app.py` 堆积大段业务逻辑。
- **`desktop/src/`（Vue 3 + TS + Tailwind CSS + Pinia）**：
  - 网络请求与 SSE 统一收敛在 `desktop/src/api/`；页面/组件单文件超过 400 行需预警，超过 500 行触发 CI 阻断（`SIZE-001`）。
- **`desktop/src-tauri/`（Tauri v2 Rust 原生壳与系统级热路径）**：
  - 严格使用 Tauri v2 插件与 `capabilities/default.json`，严禁混用 v1 `allowlist`。
  - 承担窗口、托盘、全局热键、Sidecar 生命周期（退出必杀子进程），以及通过本地随机端口 + 随机令牌回环桥接提供的 WinRT 进程内 OCR 与 Win32 原生截屏/框选遮罩（见 `ADR-012`）；禁止写入爬虫、游戏解包、LLM 调用或翻译业务逻辑。

---

## 4. 交付与提交纪律

1. **隔离变更**：架构重构与产品新功能分 Commit 提交，不混合。
2. **先测试后提交**：改动提交前必须通过 `.\scripts\check.ps1`（涉及前端/Rust 时跑 `-Full`），并在交付记录中写明实际验证结果与未验证项。
3. **兼容性底线**：不得破坏历史 `projects/` 目录结构、SQLite 词库（`cache.db` / `game_catalog.db`）、`.ntpack` 与 MTool `ManualTransFile.json` 兼容。
4. **清理前先查跟踪与引用**：整理任何目录前先检查 `git ls-files`、`git status` 及代码、测试、文档引用；未入仓不等于无用，不得据此判断可以删除。
5. **文档清理只归档、不删整文件**：禁止删除任何整文件；未入仓文件只许移动到归档目录，不许删除。移动前确认归档目标、保存原文与校验摘要，移动后同步引用并核验无文件丢失；母本、逐款评估和独立参考集必须保留。
6. **测试资料分开维护**：新增日常实测记录和原始附件默认放在 `测试/本地记录/`，按[实测资料维护规则](docs/agent/MAINTENANCE.md#实测资料如何保存)提炼可共享结论。保留已跟踪报告、对照工具和自动化测试的原路径。
