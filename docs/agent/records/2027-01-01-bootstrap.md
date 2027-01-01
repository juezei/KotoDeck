# 2027-01-01　项目记忆体系建立与核验

[导航](../INDEX.md) · [维护协议](../MAINTENANCE.md) · [偏差台账](../DRIFT.md)

**任务卡**　项目记忆初始化，由本次会话独立整理。基点 `main@7e715896d8077fa23238bd0842398363735ea41a`，开始时主工作区未显示改动。本页是当日调查记录。后续状态查 [CURRENT.md](../CURRENT.md) 和 [PROGRESS.md](../../../PROGRESS.md)。

## 取舍与范围

- 在 [AGENTS.md](../../../AGENTS.md) 添加恢复、接单、收尾三步，经用户同意在 [CLAUDE.md](../../../CLAUDE.md) 增补进度表读取范围。新增 `docs/agent/`，保留原有入口全文。没有改动程序、用户数据、测试、原有决策或进度总表。
- [产品概览](../../../README.md)、[架构](../../ARCHITECTURE.md)、[数据模型](../../DATA_MODEL.md)、[API 契约](../../../contracts/README.md)、[ADR](../../DECISIONS.md) 和[协作规范](../../COLLABORATION.md) 已有维护位置。任务、阻塞和变更继续使用进度总表对应区段。独立重复维护三份列表会增加冲突和状态分歧。
- 模块页只补充操作路径、易混淆的分支、影响和测试。短摘要保留少数优先信息及源码基点。重大技术取舍仍走原决策册。本次仅建立协作机制，未新增产品架构决策。
- 需要撤回时，先比对后续修改，仅撤回本次新增的入口段落。按仓库归档规则保留已写文档，处理索引引用后复核路径。业务数据没有迁移或回滚步骤。

## 初始证据

| 范围 | 此基点的核对结果 |
|---|---|
| 仓库 | `git ls-files` 共 838 个跟踪文件，无 Git 子模块。`origin`、默认更新仓库同指 `juezei/KotoDeck`。`git worktree list` 共 62 项。[历史独立副本和目录副本](../../archive/REPOSITORY_CLEANUP_2027-01-01.md)保留在本机归档，未作为当前实现读取。未请求远端同步 |
| 版本与工程 | 六个版本文件同为 `0.20.43`。本地标签 `v0.20.43` 指向 `bf21e2a`，之后有 `7a5bb9d` 和 `7e71589`。从[交付页](../modules/DELIVERY.md)列出的依赖锁文件核对到 Vue 3.5.47、Pinia 3.0.4、TypeScript 5.7.3、Tailwind CSS 4.3.5、Vite 6.4.6、Rust 依赖 tauri 2.13.1。此处版本仅对应本次快照 |
| 结构 | 解析 `core/`、`adapters/`、`server/` 里 271 个跟踪 Python 文件的 AST。`core/library/` 有 96 个文件。按[规模配置](../../../scripts/file_size_baseline.json)统计 432 个跟踪源文件，48 个超过 400 行，0 个超过 500 行。[projects.ts](../../../desktop/src/api/projects.ts) 恰为 500 行。此为静态盘点 |
| 业务边界 | 沿源码追踪桌面调用、HTTP 分发、队列、LLM、引擎、SQLite 建表与迁移、存档和打包链。对照 13 条 ADR，记录[已知偏差](../DRIFT.md)，保留现有规范待核 |
| 静态参考集 | 重算 [v0.20.42 汇总](../../../测试/官中对照试验/12-v0.20.42-全库抓取率.json) 的 `records`。80 个不同 ID，74 份可计分，合计 847,161 / 867,779，约 97.62%。其余 6 份缺分母。本次未重新提取或做安装版实玩 |

## 模拟新会话

用独立的 Python 进程从 `AGENTS.md` 解析入口链接，按任务词选取索引行，再查对应模块页链接指向的实际源码与测试标识。九条路径均可到达。下表给出下次复查的判断标准。这是检索演练，未运行九条完整业务流程。

| 只给出的问题 | 预期能定位的证据 |
|---|---|
| 词库代码分组先看哪里 | [词库](../modules/DICTIONARY.md)与[交付](../modules/DELIVERY.md)中的旧入口、共享锁、兼容测试和 PyInstaller 收集 |
| 为什么词典导入返回 409 | [词典预览](../modules/DICTIONARY.md)到 `StalePreviewError`，检查旧预览、锁保护和无写入测试 |
| 为什么翻译结束后仍能续传 | [翻译队列](../modules/TRANSLATION.md)中执行任务、预算暂停、快照绑定和旧队列拒绝路径 |
| 有官中时是否应隐藏工作台 | [桌面端](../modules/DESKTOP_API.md)的 `flattenedTabs` 和 ADR-011 被 ADR-013 取代的具体范围 |
| 框选漏句会不会发给模型 | [运行期](../modules/RUNTIME.md)中观察操作与连续翻译两个入口、安装绑定和模型调用条件 |
| 为什么不能对游戏根目录完整替换存档 | [存档](../modules/SAVES.md)中 `restore_target`、令牌复核及备份期间目标变化的测试 |
| 扫盘时如何避免错并两份安装 | [游戏库](../modules/LIBRARY.md)的候选复核、安装修订、独立快照与卡组回归 |
| 重提预览能否直接用于 Wolf 和 KAG | [提取](../modules/EXTRACTION.md)的专用分支、通用快照检查和回归入口 |
| Cargo 检查通过能否证明 Sidecar 可交付 | [构建](../modules/DELIVERY.md)的占位检查、真实打包和安装验收分别取证 |

## 实际验证与限制

- 在仓库根目录运行[状态页 PowerShell 命令](../CURRENT.md)。从 578 行中选出 69 行，含全部 4 个待办，未选中历史迭代标题。启动时再按任务词查日志。
- Python 3.13.2 使用 `-B -X utf8`，在进程内限制写盘、网络、SQLite 连接和子进程。只读运行[契约测试](../../../tests/test_api_contracts.py)的共享样例、版本基线和破坏性变更 3 项，[版本测试](../../../tests/test_build_versions.py)的版本与发布流程 2 项，[兼容入口测试](../../../tests/test_module_compatibility.py)的模块同一性 1 项，以及[控制符测试](../../../tests/test_engine_tokens.py) 4 项。10 项通过，0 跳过，退出码 0。
- 同样限制下核对 20 个兼容模块的对象同一性、项目锁、10 个适配器和 4 个默认运行期能力标志、两种目录布局的五类路径。用合成输入验证旧预览失效、旧队列无绑定被拒绝、同项目跨类型独占冲突和预算暂停。后者复现 `done`、`paused_budget` 与 33% 进度并存。
- 只读导航检查在本页建立前检出 2 条悬空链接，补齐后重跑[检查命令](../MAINTENANCE.md#复查导航是否可用)，15 页零问题。另核对本地链接、章节锚点、关键符号、Git 差异和未跟踪文件。`git diff --check` 通过，旧入口原文逐行保留。沙箱读取全局 Git 忽略文件时出现权限警告，仓库状态仍列出本次全部新增文件。
- 初次建立知识库时是文档工作，未跑完整 `scripts/check.ps1`、构建、真实服务、真实库、NSIS 或远端发布。历史门禁结果见[原始记录](../../archive/REPOSITORY_CLEANUP_2027-01-01.md)。初始工作区未提交、推送，也未宣称独立人工验收。

## 后续建议落地

- 在 [INDEX.md](../INDEX.md) 增加 ADR-001 至 ADR-013 主题入口，原始决策仍唯一保存在 [DECISIONS.md](../../DECISIONS.md)。后续索引覆盖由 `test_adr_index_covers_each_decision_once` 检查。
- 新增 `test_agent_memory_docs.py` 检查入口和模块文档的目标文件、章节锚点与模块覆盖，包含故意断链的失败样例。已接入 `scripts/check.ps1` 的 Python unittest 步骤，因此现有 CI 会运行此检查。
- [MAINTENANCE.md](../MAINTENANCE.md) 明确模块拆分触发条件和语义检索的评估门槛。当前索引规模仍可浏览，语义检索不引入服务、依赖或新数据副本。
- 补充后实跑 `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1`，退出码 0，1,012 项通过、16 项按既有规则跳过。Ruff、文件规模、架构边界、JS 语法和 Python 编译通过，含新文档测试。未运行 `-Full` 下的 Vitest、Playwright、Vue 构建与 Cargo 检查。未改动产品代码或用户数据。
- 此次补充仍与既有记忆工作区改动保持未提交状态，不更改 `PROGRESS.md` 中的产品版本或测试里程碑。
