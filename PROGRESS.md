# PROGRESS.md — KotoDeck 演进路线与开发存档点

> 项目进度总控表。每次新开对话先读 [AGENTS.md](AGENTS.md)、[CLAUDE.md](CLAUDE.md) 和本文件，按勾选顺序推进。
> 已完成的历史阶段（Phase 0 ~ 4、专项 A ~ E）及 `2026-12-17` 以前的详细迭代日志已归档至 [docs/archive/PROGRESS_ARCHIVE.md](docs/archive/PROGRESS_ARCHIVE.md)。

---

## 当前状态（每次迭代覆盖更新此区）

- **当前基线版本**：v0.20.42（无中文独立参考集与多引擎提取修复）
- **当前阶段**：
  - [x] **v0.20.42 无中文参考集与修复**：[逐款记录](测试/官中对照试验/11-v0.20.42-无中文参考集与逐款修复记录.md)。13 份中 12 份可计分，81.86% → 99.88%；纳入后 74 份合计 97.62%，补抓 5,895、新漏 0，6 份待核。
  - [x] **v0.20.41 抓取率修复**：[67 款逐项记录](测试/官中对照试验/10-v0.20.41-抓取率逐款修复记录.md)。主组 68.86% → 99.82%，62 款合计 76.96% → 97.54%，新漏 0。
  - [x] **中文抓取率回归**：[67 个固定输入与后端 API 逐句对比](测试/官中对照试验/09-全库固定参考集.md)。62 个有原文分母，5 个持续跟踪提取数。
  - [x] **v0.20.40 官中对照与更新差集**：[离线复跑与逐项修复记录](测试/官中对照试验/07-当前代码复跑-2026-12-31.md)。Godot 多语 CSV 按原文列和中文列配对，story_ 文件保留对白位置。
  - [x] **v0.20.39 封面、中文译名与横竖卡展示**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.38 选句送译、失败重试与预算续传**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.37 原文位置、对白分段与人物核对**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.36 重提保护人工人设与整组恢复补丁**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.35 重提保护人工人设与整组恢复**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.34 入库消歧、路径与卡组清理正式补丁**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.33 入库消歧、路径替换与卡组清理**：[修复记录](测试/KotoDeck-下一步方向评估-2026-12-31.md)。
  - [x] **v0.20.32 代码与自动化验证**：[#171–172 修复补页](测试/KotoDeck-v0.20.31-全面测试报告-2026-12-31.md)记录 Scarlet Law 卡片归并和 My Bully is My Lover 中文来源确认。
  - [x] **v0.20.31 代码与自动化验证**：封面标题区域保护、社区译名出处去重、批量刮削耗时统计、Ren’Py 动态署名、Wolf 事件页与 OCR 框选定位。
  - [x] **v0.20.30 代码与自动化验证**：[#168–170 修复补页](测试/KotoDeck-TelegramDesktop整批入库测试-2026-12-31-修复记录.md)、[封面译名逐项记录](测试/KotoDeck-v0.20.19-回归测试报告-2026-12-28.md)、[文本残留](测试/KotoDeck-文本分段分人物设计规格-2026-12-29.md)与[增强方案 22 处复核](测试/KotoDeck-v0.20.21-游戏入库封面、译名与文本抓取增强方案-2026-12-28.md)。
  - [x] **v0.20.29 D 版代码**：RPG Maker MV/MZ 地图、事件和页目录，Ren’Py、Tyrano、KAG 文件与标签导航，组合筛选、原文定位及校对冲突保护。
  - [x] **v0.20.28 C 版代码**：工作台与伴随窗共用运行期记录。Ren’Py、MV/MZ、Tyrano 与本地框选 OCR 按安装对照，选句估价后独立确认送译。
  - [x] **v0.20.27 B 版代码**：同版封面候选及失败报告、译名确认及晚到写入保护、回收站批量恢复和彻删。安装版和 58 款线上抽查由实测 Agent 验收。
  - [x] **v0.20.25 A 版**：统一三处封面显示，中文来源按安装核验且全库开放工作台，作品移出进入可恢复回收站。
  - [x] **v0.20.24 真机重导入复修**：补齐动态署名、Unity 词典统计、事件对白署名、译名统一与 Unreal 目录特征提示。
  - [x] **v0.20.23 文本分段分人物与 #160/#161**：统一条目和来源，按 speaker_id 筛选，重提保留人设、安装快照和运行期原文。逐款验收和部分实施项见[规格](测试/KotoDeck-文本分段分人物设计规格-2026-12-29.md)与[真机报告](测试/KotoDeck-v0.20.22-真机验证报告-2026-12-29.md)。
  - [x] **v0.20.22 增强首批**：安装编号冲突核验、原名和同版元数据候选、剧情结构与来源筛选、安装级重提保护。待验与后续能力逐项记录在[实施方案](测试/KotoDeck-v0.20.21-游戏入库封面、译名与文本抓取增强方案-2026-12-28.md)。
  - [x] **v0.20.20 真机样本补测**：修复 Digital 旧版 Ren’Py 自动挂载后启动崩溃。见[回归测试报告 #159](测试/KotoDeck-v0.20.19-回归测试报告-2026-12-28.md)。
  - [x] **v0.20.19 报告复修**：修复旧 Ren’Py 扫盘入库与 DLsite 官译前缀。见[回归测试报告](测试/KotoDeck-v0.20.19-回归测试报告-2026-12-28.md#新问题157-起)。
  - [x] **v0.20.17 与 v0.20.18 报告复修**：25 项均完成代码修复和回归。逐项证据见 [#132–#144](测试/KotoDeck-v0.20.17-全面测试报告-2026-12-27.md) 与 [#145–#156](测试/KotoDeck-v0.20.18-全面测试报告-2026-12-28.md)。
  - **专项 F（F1 ~ F15 工程治理）**：15 项全部完成并纳入 `scripts/check.ps1` 门禁（立项归档见 [PLAN_ENGINEERING_GOVERNANCE_F.md](docs/archive/PLAN_ENGINEERING_GOVERNANCE_F.md)）。
  - **产品增强第一批（A1 / A2 / B0 / B1 / C1 / C2）、第二批（A3 / A4 / B2 / B3 / B4 / C3 / C4）与 D2（局内连续 OCR）**：全部完成（立项归档见 [PLAN_PRODUCT_ENHANCEMENTS_ABC.md](docs/archive/PLAN_PRODUCT_ENHANCEMENTS_ABC.md)）。
  - **桌面端 UI v2 重构**：按 [docs/UI_DESIGN.md](docs/UI_DESIGN.md) 与 [交互原型](docs/prototypes/kotodeck-ui-v2-prototype.html) 全面落地。
  - **专项 D3**：已交付吉里吉里标准 XP3/KAG 实验性提取与 Wolf 来源审计。后续兼容验证事项见 [D3 评估报告](测试/kotodeck-d3-engine-eval-2026-12-27.md#61-首批-1220-人日)。
- **目标架构**：`Python 纯 API 后端 (core/ + adapters/ + server/)` + `Vue 3 + TS + Tailwind CSS v4` + `Tauri v2 (Rust 无边框原生壳 + OCR/截屏回环桥接)`（详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、`ADR-012`）
- **统一验证命令**：`.\scripts\check.ps1`（完整检查加 `-Full -SkipNpmCi`，覆盖 Python、Vitest、Playwright、Ruff、文件体积与架构边界、Vue 构建和 `cargo check --locked`）。本轮实测结果见下方迭代日志。
- **当前已知约束 / 注意事项**：
  - v0.20.42 的 13 份原文对照仍有 40 个参考键差异；Nothing 的 38 条仅为插件词汇，不代表剧情全文。Mad Father 缺可核实分母，另 5 份受保护样本未处理。所有比例限定于列明资源，目标安装版验收归 Muse。
  - v0.20.41 内置中文与精翻组尚有 736 个参考键未命中，主要涉及条件前缀、标点、转义、旧 UI 字符串与乱码。MTool 组残留 19,740 条，详见逐款记录。
  - 中文抓取率按列明的静态资源计算。Zixuan、清掃員伝説两版、Sickly Days 和 Self Defense Dojo 的原文分母待核，安装版实玩待验收。
  - 旧队列缺安装和快照绑定时需要重新确认。运行期实玩漏句和实际账单待 Muse 核验。
  - 静态窗口仍有菜单与界面分类差异及动态人物归属待核对；Charlie 的 10 个静态章节标题已核实抓取，纯变量模板保留为参考差异。
  - Windows 短路径恢复已覆盖旧日志。专用引擎和自动流水线的重提预览仍待接入。
  - v0.20.31 本轮缺少历史封面、隔离游戏副本与 W1 样本目录，12 项依赖这些目录的测试待补跑。
  - 历史脚本缺少显式标签标记时按旧解析器规则推断文件入口，重提后可区分同名标签。旧快照未保存的纯数字选项需重提才能显示。
  - 运行期观察按安装隔离。旧版无安装标识的回环仅接受归属明确的单安装，其他安装需刷新挂载。实机采集验收由实测 Agent 进行。
  - 检测到 Ren’Py 早于 6.99 或 Python 2 早于 2.7 时，仅支持原版启动，可离线提取或使用局内 OCR。启动前清理旧 Loader，退出后不恢复。
  - 名称库首次打开迁移至 v3，降级时关闭程序并恢复对应升级前备份（v2 为 `.bak.v2_*`）。多义编号交人工核对。K2 本轮采用同构 Hxv4 跳过样本，未复跑原包。
  - 39 款历史回放和 20 张横幅的 40 个布局组合已跑通。线上冷、热排名与耗时、社区独立来源、安装版卡面实读、运行期动态别名、Wolf 事件页和跨引擎独立源窗口仍待补证。真机升级、真实库及验收由 Muse 负责。
  - `server/app.py` 保持 ~11.8KB 纯网关，业务路由位于 `server/routes_*.py`；`core/` 按 `translation/`、`ocr/`、`library/`、`runtime/` 划分子包并在根目录保留 `sys.modules` 兼容薄壳。
  - 单文件体积硬红线：`400` 行预警、`500` 行阻断（当前 0 历史豁免）。
  - Tauri v2 主窗口已启用 `decorations: false` 无边框一体化 `48px` 顶栏；严禁混用 Tauri v1 `allowlist`；退出时必须显式清理 Python Sidecar 进程树。

---

### 2026-12-26 · v0.20.12 测试报告问题续修（#102–#111、方向 A1–A3）
- 修复批量替换路由、译文包停用词库恢复与确认、Sidecar 进程树托管、根目录存档恢复范围、空规则集合、导出计数、扫盘权限警告、WebDAV 地址提示、封面搜索引擎前缀、引擎状态和体检评分；连续 OCR 增加项目切换代次保护。
- A2 挂载同步结果在 API 与译文包页面呈现为部分修复。Python 全量 336/336、Vitest 26 文件 77/77、vue-tsc/Vite build、Rust cargo check --locked 通过；Playwright 两项均通过，但 WebServer 子进程在用例结束后未自行退出，收集到两个通过结果后中断了挂起的 runner。Vite/Vitest 使用 runner 配置加载器，以避开当前 Windows 运行器下 esbuild 读取上级目录 Access is denied。#105 仍部分修复，Job Object 测试未接入 Sidecar 运行时，目标安装版托盘退出仍待验收。
### 2026-12-27 · v0.20.15 桌面测试报告 #112–#131
- 修复行动队列异常文件自愈、WebDAV 坏快照隔离与云端管理、存档删除反馈、首次向导进度持久化、启动端口归属检查及引擎能力提示；补充真实样本回归、store 单测和 CI 向导脚本入口。报告逐条记录处置结果。
- scripts/check.ps1 -Full -SkipNpmCi 全过：Python 353/353，Vitest 30 文件 109/109，Playwright 2/2，Vue build 与 Rust cargo check --locked 通过。

## 已交付里程碑速览

| 阶段 / 专项 | 核心交付摘要 | 归档与参考文档 |
|---|---|---|
| **Phase 0 ~ 4 & 专项 A ~ E** | 移除旧 `web/` 前端，落地 Tauri v2 + Vue 3 + Python 纯 API 后端、多版本作品归类、本地名称库、QA 评分、场景校对、局内悬浮窗与统计看板 | [PROGRESS_ARCHIVE.md](docs/archive/PROGRESS_ARCHIVE.md) |
| **专项 F（F1 ~ F15）** | `check.ps1` 统一门禁、文件体积/架构 AST 校验、数据版本迁移与跨介质恢复、跨端契约校验、6 场景固定测试集、提示词版本注册、NSIS 发布验收、1 万/10 万性能基线、自动脱敏诊断包 | [PLAN_ENGINEERING_GOVERNANCE_F.md](docs/archive/PLAN_ENGINEERING_GOVERNANCE_F.md) |
| **产品增强第一批（P0）** | **A1/A2** 现成词典只读预览与无 Key 离线挂载、**B0** 保留习惯译名重译全文、**B1** 完成报告与仅重试失败项、**C1** 批量刮削防续作混淆、**C2** 存档恢复 `preview_token` 防误删与自动回滚 | [PLAN_PRODUCT_ENHANCEMENTS_ABC.md](docs/archive/PLAN_PRODUCT_ENHANCEMENTS_ABC.md) |
| **产品增强第二批（P1）+ D2** | **A3** 多译文包原子切换、**A4** 跨版本升级五类差异预览、**B2** 预算守护与持久化续传队列、**B3** 6 套文风与多模型分工、**B4** 三层翻译记忆与 `history.db`、**C3** 智能合集与原版启动、**C4** 6 项只读体检、**D2** 局内 dHash 稳定帧连续 OCR | [PLAN_PRODUCT_ENHANCEMENTS_ABC.md](docs/archive/PLAN_PRODUCT_ENHANCEMENTS_ABC.md) |
| **桌面端 UI v2** | 无边框 `48px` 一体化顶栏（取消左侧栏）、`Ctrl+K` 命令面板、三套语义主题（深曜石/暖墨炭/暖纸白）、单行工具栏 + 右侧快启抽屉、单游戏页压平 5 Tab + 校对同屏参考抽屉 | [docs/UI_DESIGN.md](docs/UI_DESIGN.md) |

---

## 待推进任务池（Backlog）

- [ ] **D1 · 实机局内渲染与存读档补测**：沙盒提取与零残留卸载已覆盖 Ren'Py 7/8、RPG Maker MV/MZ、Tyrano V5 Electron、Unity Mono/IL2CPP 及 7 类扩展引擎只读实测；后续在真实游戏窗口人工补测「局内显示」与「存读档」并回填 [docs/COMPATIBILITY_MATRIX.md](docs/COMPATIBILITY_MATRIX.md)。
- [ ] **英文界面增量国际化（`desktop/src/i18n/` 底座已预留）**：按「顶栏/设置 → 游戏库 → 详情/工作台 → 弹窗/悬浮窗」分批接入 `t()`，全量覆盖后再将 `'en'` 加入 `AUTO_ENABLED_LOCALES` 开放系统语言自动跟随。
- [ ] **D3 · 扩展引擎兼容性补测**：已交付 Wolf 手选语言和费用/来源统计、KAG 只读抽样审计工具与 K1 实样 AI 静态复核。K2 的受保护候选包无法得到脚本正例。仍需第二款可读吉里吉里正例、人工复核与逐帧 OCR 配对验收。通用挂载与原生补丁运行试验暂缓。

---

## 近期迭代日志（2026-12-18 ~ 2027-01-01；更早记录见 [docs/archive/PROGRESS_ARCHIVE.md](docs/archive/PROGRESS_ARCHIVE.md)）

### 2027-01-01 · v0.20.42 无中文独立分母与提取修复

- 新增原文独立读取器与逐项修复记录；12 份 26,778/32,711 → 32,671/32,711，补抓 5,893；旧 62 份补抓 2，全部新漏 0，80 份汇总见 [CSV](测试/官中对照试验/12-v0.20.42-全库抓取率.csv)。
- 修复静态姓名、信箱、场景字段、NScripter、Tyrano/Godot、MZ 插件及 VX 消息，保护 KAG/RGSS 旧键、位置与分支上下文锁；历史 09/10 报告保留。
- 完整门禁通过：Python 999 项（984 通过、15 跳过）、参考工具 15/15、Vitest 45 文件 265/265、Playwright 9/9、Vue 构建、Cargo；正式发布目标 v0.20.42，升级与真实库验收仍归 Muse。

### 2026-12-31 · v0.20.41 多引擎抓取率与人物归属

- Unity、Godot、Generic UE 与 NW.js 补整类资源。Ren’Py、RPG Maker、RGSS、Wolf、Tyrano 修复菜单、角色、字段及分行。固定 835,068 条补抓 171,827，新漏 0。
- 对照工具 14 项通过。完整门禁通过（Python 952 项含 15 跳过、Vitest 265、Playwright 9、Vue 构建与 Cargo）。安装升级与真机验收归 Muse。

### 2026-12-31 · 固定中文参考集与 API 抓取率回归

- 新增 [recall.py](测试/官中对照试验/official_comparison/recall.py) 和[复跑说明](测试/官中对照试验/09-全库固定参考集.md)。v0.20.39 → v0.20.40 内置中文与精翻组 45.36% → 68.86%，62 份差异 CSV 复跑一致。
- 更新实机脚本测试的地图名、物品说明和译文筛选断言。专项 13 项通过，完整检查通过（Python 939 项含 15 跳过、Vitest 265、Playwright 9、构建与 Cargo）。后续补齐 5 份可验证的语言表。

### 2026-12-31 · v0.20.40 官中对照、MTool 互转与更新差集

- 对照提取回填已有中文，默认只补缺口，可全量重译。按安装保留译文复用设置与更新差集，新增、改句送译范围可独立选择。
- 离线复跑 3D 魔方命中 175/175 并全部回填，Butterfly Soup 回填 4,697 条，Godot 密封样本标中文未知。引擎专项和完整门禁证据见[复跑报告](测试/官中对照试验/07-当前代码复跑-2026-12-31.md)。

### 2026-12-31 · v0.20.39 封面、中文译名与横竖卡展示

- scrape_report.py、title_translator.py 与批量报告组件区分社区、封面和译名错误。CoverImage.vue 和游戏卡保护标题区域、手工选图和主动清空。
- 完整门禁 -Full -SkipNpmCi 通过（447.45s）。Python 864 通过、4 跳过，Vitest 44 文件 242/242，Playwright 8/8，vue-tsc、Vite 1831 模块（7.56s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.38 选句送译、失败重试与预算续传

- translation_scope.py、translation_retry.py 和任务中心按任务预览失败句，续传校验安装、快照和新预算，跳过已成功项。
- 完整门禁 -Full -SkipNpmCi 通过（446.01s）。Python 838 通过、4 跳过，Vitest 42 文件 210/210，Playwright 8/8，vue-tsc、Vite 1829 模块（7.82s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.37 原文位置、对白分段与人物核对

- Ren’Py、Tyrano 数字选项按位置只读展示，补回跨行对白，RGSS 保留空行与历史键，Wolf 重复 UI 独立定位。audit_text.py 按人物、分段和分支计分。
- 完整门禁 -Full -SkipNpmCi 通过（423.80s）。Python 811 项，807 通过、4 跳过，Vitest 41 文件 203/203，Playwright 8/8，vue-tsc、Vite 1827 模块（7.94s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.36 重提保护人工人设与整组恢复补丁

- recovery.py 统一校验旧日志长短路径和重复目标。server/app.py 在提前响应后限时读取剩余请求体，修复本地回归间歇断连。
- 完整门禁 -Full -SkipNpmCi 通过（298.23s）。Python 785 项，781 通过、4 跳过，Vitest 41 文件 203/203，Playwright 8/8，vue-tsc、Vite 1827 模块（5.38s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.35 重提保护人工人设与整组恢复

- character_cards.py 按卡号保留人工值，通用手动重提支持预览与撤回，恢复前暂存并校验整批备份。覆盖历史词库、两张作品卡、多安装、场景锁和 OCR 记录。
- 完整门禁 -Full -SkipNpmCi 通过（491.51s）。Python 784 项，780 通过、4 跳过，Vitest 41 文件 203/203，Playwright 8/8，vue-tsc、Vite 1827 模块（9.40s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.34 入库消歧、路径与卡组清理正式补丁

- 沿用 v0.20.33 的入库、迁移和彻删修复。Windows runner 使用短路径时，按文件身份校验归并表的故障注入。
- 完整门禁 -Full -SkipNpmCi 通过（474.67s）。Python 751 项，747 通过、4 跳过，Vitest 40 文件 199/199，Playwright 8/8，vue-tsc、Vite 1825 模块（9.04s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.33 入库消歧、路径替换与卡组清理

- identity.py 收齐同层候选，project_relocation.py 同步安装和启动路径，work_groups.py 复核组关系。下一版保全重提人设并验证整组恢复。
- 完整门禁 -Full -SkipNpmCi 通过（452.72s）。Python 751 项，736 通过、15 跳过，Vitest 40 文件 199/199，Playwright 8/8，vue-tsc、Vite 1825 模块（8.43s）和 Cargo check --locked 通过。

### 2026-12-31 · v0.20.32 同作品归并与中文来源确认

- #171 入库匹配增加引擎内原名佐证，旧卡可核对后归并及撤销。各安装继续使用原项目词库和工作台，编号及路径冲突会拦截归并。原三卡安装路径和项目库由 Muse 复核。
- #172 中文来源可按安装手工确认，重判保留人工结果。确认官中后默认跳过自动流水线，工作台、手动提取和运行期查漏仍可用。库卡根据实际任务显示翻译状态。
- 完整门禁 `.\scripts\check.ps1 -Full -SkipNpmCi` 通过（184.17 秒）。Python 729 项，682 通过、47 跳过，含 Windows 8.3 短路径用例；Vitest 39 文件、192/192；Playwright 8/8；vue-tsc 与 Vite 构建通过（1,825 模块，Vite 3.06 秒）；Cargo check --locked 通过。

### 2026-12-31 · v0.20.31 封面、译名与文本来源

- `cover_visibility.py` 与 `CoverImage.vue` 保护封面标题，`community_usage.py` 采集译名出处，`batch_scrape.py` 统计请求量和耗时。
- `runtime_cast.py` 按安装和对白位置匹配署名，`event_layout.py` 解析 Wolf 事件页，`scripts/audit_text.py` 回放文本来源。
- 完整检查 `-Full -SkipNpmCi` 通过。Python 704 通过、12 跳过，Vitest 174/174，Playwright 7/7，Vue 构建及 Cargo locked 通过。下一步补齐样本后复测。

### 2026-12-31 · v0.20.30 入库及元数据与文本复核

- `identity.py`、`name_parser.py`、`cover_storage.py` 修复 #168–170。`store_provenance.py`、`catalog.py`、`batch_scrape_history.py` 补发行版、编号归属与撤销。`compiled_cast.py`、`text_evidence.py` 补别名和逐位置判别。
- `scripts/audit_cover_title.py` 计分 39 款，增强方案 22 处复核 12 已修复、10 部分修复。Muse 后续补真机验收。
- 完整门禁 `-Full -SkipNpmCi` 179.50 秒。Python 670 项，641 通过、29 跳过。Vitest 37 文件 165/165，Playwright 7/7，vue-tsc、Vite 1,822 模块（2.90 秒）和 Cargo locked 通过。

### 2026-12-30 · v0.20.29 D 版剧本阅读

- `workbench_scenes.py`、`SceneProofreader.vue` 支持按人物、场景、类型、状态和来源定位，选项及明确续句按组显示，保留原文键。安装或词条变更时拒绝迟到重翻。
- カルティベーター Map002 人物跳转、Map727 长页和 Map805 选项组通过离线样本回归。1 万、10 万词库基线达标。
- 完整门禁通过，Python 617 项（616 通过，Wolf W1 样本 1 跳过）、Vitest 35 文件 155 项、Playwright 7 项、Vue 构建与 Cargo 均通过。安装版交互由实测 Agent 验收。

### 2026-12-30 · v0.20.28 C 版运行期记录

- `runtime_sources.py`、`runtime_observer.py` 与 `RuntimeObservationsPanel.vue` 接入本地采集、核对、收录和去重选句，回环仅查已有译文。
- The Charlie’s Trial 隔离脚本覆盖幂等、重提、估价和清空。完整门禁通过，Python 596 项（595 通过，Wolf W1 样本 1 跳过）、Vitest 34 文件 152 项、Playwright 6 项、Vue 构建与 Cargo 均通过。实机验收由实测 Agent 进行。

### 2026-12-30 · v0.20.27 B 版同版封面、译名与回收站

- 封面候选保留渠道、发行版和素材规格，后台按安装身份及封面修订保护手选与手工清空。译名保留来源、语言与确认状态，社区名和机器拟译由用户确认采用。批量报告列出候选、失败和保护原因。
- 回收站支持批量恢复与二次确认彻删，逐项回报可重试错误。彻删校验最终路径、联接点与记录归属，保留游戏目录、另存导出、存档备份和共享名称库。
- v0.20.26 在 GitHub Windows 打包前因短路径误判中止。`project_purge.py` 逐级检查重解析点后核对 8.3 长名和最终路径，使用与写入锁一致的项目目录。`review.csv` 由用户移出后再彻删。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过。Python 583 项（582 通过，Wolf W1 授权样本 1 跳过）、Vitest 33 文件 141 项、Playwright 4 项、Vue 构建和 Rust `cargo check --locked` 通过。安装版及全库抽查见[逐项验收记录](测试/KotoDeck-新问题整理与实施顺序-2026-12-30.md)。

### 2026-12-30 · v0.20.25 A 版
- 三处共用封面铺底与占位，中文来源按安装记录，取消旧极简功能门槛，回收站保留原 ID 与安装和词库。
- 隔离重判、应用和回退各 58 款，原 9 条官中标记均待核验，9 款只读提取均出句。完整检查 Python 553 项（1 跳过）、Vitest 136、Playwright 3、Vue build 与 Cargo 通过。
- 安装版界面尚待验收。下版补齐封面与译名候选以及回收站批量恢复、彻底删除。[逐项修复记录](测试/KotoDeck-新问题整理与实施顺序-2026-12-30.md)

### 2026-12-29 · `v0.20.24` 真机重导入复修 #162–#167

- Goddesses’ Whim v0.4.5 未知人物 14,063 → 1、疑似漏句 15,293 → 9、去重原文 40,318 → 41,035。`mc` 归入 Ryo（15,270 处）。Charlotte、内心独白、未揭名与作者提示按语义归类，人设卡 61 → 59。
- 神彩の乙女界面 0 → 29,460 处，均来自 XUnity，其中 26,861 条有译文。NTRaholic 界面 0 → 7,319 处，包含 XUnity 4,836 处及 TextAsset 2,483 处，工作台去重 6,112 条，其中 4,591 条有译文。两款工作台位置数与流水线一致。
- カルティベーター对白 14 → 41,406、旁白 52,934 → 11,542，50,651 条去重原文与 27 张人设卡保留，`actor_1`（アルロ）筛选 0 → 12,278 处。ギャルベヤ对白 0 → 41。HOME 对白 1,379 → 7,582、人设卡 42 → 13，凪 619 → 2,286，自动生成的 `com`、`base`、`base_para` 卡已清理。
- Scarlet Law 两个实样导入后分别为「猩红法则 v0.4.0」和「猩红法则 v0.4.1」。清掃員伝説和 NTRアイドル 仍提取 0 条，提示 Unreal Engine 及实见的 `Engine/`、`Content/Paks` 与 Shipping EXE。
- 10 个真实安装在临时工程内重提，原文集合及有文本样本的锁定译文保留，游戏目录文件清单、大小和修改时间均相同。Butterfly Soup 5,140 条、Digital 142 条消息，May Sky 预览 3,559 行、3,320 条去重、3,465 段。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过。Python 543/543（含 Wolf W1 授权样本），Vitest 33 文件 135/135、Playwright 2/2、Vue 和 Rust `cargo check --locked` 均通过。七处版本字段一致。

### 2026-12-29 · `v0.20.23` 文本分段分人物与 #160/#161

- 提取快照增加结构、角色 ID、来源与缺口，工作台可分页按章节和场景查看。Butterfly Soup 人设卡归并后保留 16 张，Digital 保留 142 条消息。安装版本切换、重提、运行期原文和漏翻去重在隔离项目验收。
- 15 款授权样本合计 12,299 条去重原文。KAG 重放独立标注，抽样精确率 100/100、窗口召回率 137/137。其余引擎的独立正文评估、纯编译动态别名与 Wolf 事件页归属仍见规格记录。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过。Python 537/537（含 Wolf W1）、Vitest 33 文件 135/135、Playwright 2/2、Vue 构建 1,781 模块与 Rust `cargo check --locked`。1 万、10 万词库性能阈值均通过。

### 2026-12-29 · `v0.20.22` 入库、封面译名与文本抓取增强

- 冲突编号交由用户确认。候选使用安装原名与独立来源补证，详情可核对发行版、选择封面显示方式并保留出处。15 款授权副本离线回归合计 12,299 条去重原文。Butterfly Soup 4,108 处对白中 3,930 处有角色标识。Digital 补回 142 条字面消息。May Sky 提供 3,559 行只读预览。
- 词典增加人物、类型和场景检索，旧界面快照可筛选，纯编译 Ren’Py 识别字面别名。文本快照按安装隔离，重提保留运行期独有原文及人工锁定译文。按稳定人物 ID 筛选、运行期近似查漏及实机抽样仍待推进。
- `scripts/check.ps1 -Full -SkipNpmCi` 通过。Python 536/536（含 Wolf W1）、Vitest 33 文件 133/133、Playwright 2/2、Vue 构建 1,779 模块、Rust cargo check --locked 通过。文件规模 336 个、41 个预警、0 个超限，1 万及 10 万合成词库性能阈值通过。

### 2026-12-28 · `v0.20.21` 真机样本补测 #159

- `adapters/renpy/`、`core/runtime/launch_service.py` 与桌面挂载入口按运行时禁用不兼容的补丁。Digital 6.10.2e / Python 2.5 真机副本带旧补丁与干净启动各一次，窗口响应正常，均未生成 traceback.txt。
- `scripts/check.ps1 -Full -SkipNpmCi` 全过。Python 518/518、Vitest 33 文件 132/132、Playwright 2/2、Vue 构建 1,768 模块、Rust `cargo check --locked` 通过。

### 2026-12-28 · `v0.20.20` 桌面回归测试报告 #157–#158

- 统一旧 Ren’Py 布局的扫盘、识别与入库，授权 Digital 副本从扫盘到提取核对 301 句、已翻 8 句。DLsite 同号简繁官译剥离英文版和 DLsite 版标签。
- `scripts/check.ps1 -Full -SkipNpmCi` 复跑全过。Python 516/516、Vitest 33 文件 131/131、Playwright 2/2、Vue 构建 1,768 模块、Rust `cargo check --locked` 通过。首次运行的 Windows 回环连接中止在沙箱外复跑通过。

### 2026-12-28 · `v0.20.19` 桌面测试报告 #132–#156

- `audit_kirikiri.py` 拒绝无效审计，Wolf 修正语言过滤、扫描额度、空快照与进度，网关统一异常参数中文反馈。复验 K1 5,157 条，W1 日/英/中 538/549/534 条。
- `identity.py`、`catalog.py`、`batch_scrape_history.py` 等修复同名归并、编号与译名来源、手选封面、手工清空和乱序撤销。后续实机验收范围见原报告未验项。
- 设置 W1 授权样本目录运行 `scripts/check.ps1 -Full -SkipNpmCi` 通过。Python 512/512、Vitest 33 文件 131/131、Playwright 2/2、vue-tsc、Vite 1,768 模块、Rust `cargo check --locked` 通过。

### 2026-12-27 · `v0.20.18` 入库封面与中文译名

- 入库归并先核对商店编号，在线自动补全只采用已核验的候选。名称库按编号归属合并并隔离旧库冲突。封面完整解码后切换引用，批量撤销可恢复旧图标和原来源。
- 中文展示名保存商店本地化出处，社区候选用于检索别名。保护手工改名及主动清空。社区惯用名的实际用法证据、旧库冲突清单和真实卡片裁切待验证。[专项研究与修复记录](测试/KotoDeck-入库封面与中文译名专项研究.md)
- 完整门禁通过。Python 451/451，Vitest 31 文件 125/125，Playwright 2/2，Vue 类型检查和 Vite 构建 1,762 模块，Rust `cargo check --locked` 通过。

### 2026-12-27 · `v0.20.16` D3 只读提取

- 吉里吉里共用散件、外置与内嵌 XP3 资源视图，KAG 提取保留来源和上下文，工作台接入重提、词典导入导出与 OCR。两引擎校验并保护翻译控制符。
- 《True Remembrance》25/25 KS 严格解码，产出 5,262 个剧情文本位置、5,138 条去重原文。Wolf 报告语言来源、可读文件覆盖与截断原因。
- 全量检查通过。Python 398/398，Vitest 30 文件 116/116，Playwright 2/2，Vite 构建 1,758 模块，Rust `cargo check --locked` 和实样向导通过。

### 2026-12-27 · `v0.20.17` D3 后续验证

- Wolf 工作台支持 auto、日、英、韩、中、仅通用项手选，逐项展示地图、公共事件、数据库、MTool、通用明文、语言目录、扫描覆盖、截断、现有译文、校验失败缓存、中文免送翻及待译数。语言更改须重提；旧快照阻止翻译；纯中文增量无待译时停用，主动重译可译原文保留。
- 新增 `scripts/audit_kirikiri.py`。K1 固定审计窗口 100 个剧情位置召回 100/100，输出位置精确率抽样 100/100。静态界面回查新增抽验 37/37 个按钮明文 hint，并单列 55 个图形按钮中有明文提示的 37 个。均为 AI 静态复核，尚非人工或运行时验收。
- K2 的 12 个候选包均在第二段索引的首个顶层块遇到非标准 `Hxv4`，整包跳过并提示 OCR。
- 全量门禁：Python 417/417，Vitest 31 文件 125/125，Playwright 2/2，Vue build 1,762 模块，`cargo check --locked` 通过。含 K1 的真实样本浏览器向导也通过。
- 残留为第二款可读吉里吉里真实正例、人工盲审、两引擎 30 帧 OCR 配对验收，以及通用挂载与 `patch.xp3`（暂缓）。

### 2026-12-26 · `v0.20.14` 第二轮 WebDAV、上手与校对闭环
- 新增隔离本地 WebDAV 复跑验收脚本；Butterfly Soup 真样本覆盖双向、冲突、删除、中断恢复与友好错误。第三方账号验收待补。
- 首次成功向导贯通入库、提取、查看、挂载/导出，支持跳过和重开；真实样本脚本覆盖四种引擎能力。
- QA/翻译记忆行动队列接入既有工作台；真实 Witch House 样本完成/忽略状态回读通过。
- 修复 Playwright runner 清理挂起并接入 Windows Sidecar Job Object；#105/A2/A3 桌面安装版闭环仍有报告列明的残留。
- 验证 Python 338/338、Vitest 77/77、Playwright 2/2、Vue build、Rust check 和 4 项 Rust 单测通过。

### 2026-12-25 · `v0.20.12` 两份测试报告续修（#99 / #52 / #65 / #70 / #85 / #88 / #90 / #91 / #72 / #76 / #77 / #101）
- 词典撤销在归档失败时保留现有词库与快照，成功恢复时在同一事务内保留导入后人工锁定，并同步当前挂载。HTTP 导出入口拒绝空词库，已尝试提取 0 句时禁止全自动流水线。
- 伴随窗跟随主窗口项目并丢弃切换项目时返回的旧 OCR 结果；首次 Alt+Q 唤起遇到后端未连接时重试并在失败时展示日志入口。工作台提取接入后台进度，RGSS 显示地图和数据库阶段，项目 WebDAV 按本地备份快照启用并持久显示错误。
- 完整门禁通过。Python 316 项、Vitest 64 项、Playwright 2 项、Vue 类型检查与构建、Rust `cargo check --locked` 均通过。
- Windows 真机待验收包括 Alt+Q 与原生框选、伴随窗切换项目、实际游戏挂载恢复、Monmusu 大库提取和真实 WebDAV。详细状态见 [v0.20.11 修复优先级](测试/kotodeck-v0.20.11-fix-priority-2026-12-24.md)。

### 2026-12-24 · 多引擎切包/停用自动同步挂载与启动前词库指纹静默刷新
- **核心机制（四大挂载引擎通用）**：新增 `core/runtime/mount_sync.py` 与 `CacheStore.content_digest()`，基于 SQLite 流式摘要与人名/术语表状态计算 `mounted_cache_digest`；切包/停用/删除已启用译文包时（`translation_packs.py` / `routes_packs.py`），对已挂载游戏自动重刷目录词典（Ren'Py / RPG Maker MV·MZ / TyranoScript / Unity）或在剩余非 OCR 词库为空时自动卸载零残留还原，不支持挂载的引擎安静跳过。
- **启动前增量刷新与前端反馈**：`launch_service.py` 在从 KotoDeck 启动已挂载游戏前校验词库指纹，未变更跳过写盘，变更时静默重刷挂载词典后再拉起进程（返回 `mount_refreshed`）；`TranslationPacksManager.vue` 按 `mount_sync` 状态展示同步刷新/自动卸载/失败提醒。
- **回归验证**：扩展 `tests/test_a3_translation_packs.py`（覆盖四大挂载引擎幂等重刷 + 自动卸载 + 通用模式跳过）、`tests/test_c3_library_and_launch.py`（覆盖 Ren'Py 与 RPG Maker MZ 启动前指纹跳过与自动重刷）及 `desktop/tests/unit/translationPacks.test.ts`；全量 313 Python 单测、62 Vitest、2 E2E、Vue 构建、`cargo check --locked`、Ruff/体积/架构门禁全绿。

### 2026-12-24 · D1 兼容性矩阵沙盒实测刷新与 `CLAUDE.md` / `README.md` 基线对齐
- **D1 兼容性台账刷新**：在隔离沙盒中对仓库外匿名授权样本实测通过 Ren'Py 7.3.5 (Py2)、Tyrano V5 Electron、Unity Mono（预置 BepInEx/XUnity）与第二份 RPG Maker MV 的识别、提取、挂载与 SHA-256 零残留卸载，并补充 RPG Maker MZ EVB / RGSS2A / Godot 3&4 / Wolf / Kirikiri / NScripter 共 7 类扩展引擎只读实测至 `docs/COMPATIBILITY_MATRIX.md`（未在真机窗口人工验收的「局内显示」「存读档」严格保持 `待验证`）。
- **文档基线同步**：将 `CLAUDE.md`、`README.md` 顶部旧版本 `v0.20.0` 刷新至 `v0.20.10`，补齐 `ADR-012` Rust OCR/截屏热路径、`server/route_registry.py` 模块边界及全引擎支持范围说明。

### 2026-12-24 · 高水位核心模块预防性纯重构（6 个 >480 行文件全部压至 335 行以内）
- **后端 4 模块解耦（零破坏导出兼容）**：
  - `core/library/batch_scrape.py`（493 → 286 行）拆出 `batch_scrape_helpers.py`（102 行）与 `batch_scrape_history.py`（126 行）；
  - `server/app.py`（490 → 311 行）拆出 `server/route_registry.py`（234 行，路由懒加载与 GET/POST 分发链）；
  - `core/library/extra_scrapers.py`（485 → 223 行）拆出 `scrape_query_rules.py`（125 行）与 `bing_image_scraper.py`（169 行）；
  - `core/runtime/health_check.py`（485 → 255 行）拆出 `health_env_checks.py`（244 行）。
- **前端 2 组件解耦（零 Props/DOM 行为变更）**：
  - `desktop/src/OverlayApp.vue`（480 → 335 行）拆出 `OverlayLiveProofreadPanel.vue`（189 行，Tab 2 局内修译）；
  - `desktop/src/views/workbench/TabPipeline.vue`（486 → 327 行）拆出 `PipelineAutoCard.vue`（115 行）与 `composables/usePipelineTask.ts`（135 行）。
- **验证状态**：零修改既有测试全部一次通过——Python **311/311**、Vitest **62/62**、Playwright E2E **2/2**、Vue 构建、Tauri `cargo check --locked`、Ruff、277 文件体积（预警数 `43 → 37`，全仓 0 文件 `≥ 480` 行）与 175 架构边界全绿。

### 2026-12-24 · 收口 `v0.20.10` 全面测试报告 5 项真机问题（问题 64 / 63 / 62 / 59 / 52）
- **问题 64（卸载残留与空词库覆盖率）**：`adapters/renpy/adapter.py` 的 `uninstall_hook()` 补删根目录与 `game/` 下的 `nexttrans_missed.json(.tmp)`；`LibraryQuickDrawer.vue` 修复 `!total` 时误返 `100%`，改为显示「未提取」并在 tooltip 标注词库条数。
- **问题 63（扫盘并发 `PermissionError` 与静默 0 款）**：`core/common.py` 的 `load_json()` 补齐 5 次退避重试；`core/library/identity.py` 通过 `_safe_project_meta()` 隔离损坏/被占用项目元数据不再拖垮整次扫盘；`ScanModal.vue` 新增弹窗内持久化红色错误横幅。
- **问题 62（EVB 封包 RPG Maker MZ 识别）**：`adapters/rpgmaker/adapter.py` 在缺失明文 `data/System.json` 时凭 `js/rmmz_core.js` / `rpg_core.js` 等核心脚本识别为 `rpgmaker`（实测真机 `NothingWINDOWS` 准确命中），提取时尽力读取 `js/plugins.js` 并返回 Enigma Virtual Box 封包中文引导。
- **问题 59（启动失败 `rc=1` 漏报与持久提示）**：`core/runtime/process_manager.py` 将默认同步探活提至 `1.8s`、前 10 秒 `0.25s` 快轮询并补充 Electron 缺失 `resources/app/package.json` 空输出诊断；`app.ts` 兼容后端 `running` 字典/数组格式并维护 `lastLaunchError`，在 `LibraryQuickDrawer.vue` 与 `DetailHeroBanner.vue` 持久展示带「打开日志」按钮的报错条。
- **问题 52（单次截屏 OCR 静默空白与超时回退崩 500）**：`core/ocr/native_bridge.py` 与 `screen_ocr.py` 严格区分「未配置桥接」与「已配置超时/异常」（不再回退已剔除的 `tkinter` 崩 500），`routes_live_ocr.py` 捕获 `RuntimeError` 返回 400 JSON；交互式 Vision 回退收敛为 `timeout=35s / retries=1`；新增 `POST /api/ocr/capture` 实现悬浮窗两段式截屏（框选完立即恢复悬浮窗展示进度后再识别翻译），存在错误/警告时隐藏默认空白引导。
- **验证状态**：全量门禁通过——Python 单测 **311/311**、Vitest **62/62**、Playwright E2E **2/2**、Vue 构建、Tauri `cargo check --locked`、Ruff、268 文件体积（0 超 500 行）与 169 架构边界全绿。

### 2026-12-23 · `latest.json` 更新日志锚定上一版已发布 GitHub Release（跳过孤儿失败标签）
- **锚定逻辑抽离与接入**：新增 `scripts/release_manifest.py` 并接入 `.github/workflows/release.yml`（注入 `GH_TOKEN`），生成 `latest.json` 时优先通过 `gh release list --exclude-drafts` 选取严格更旧且已发布（按 Stable/Beta 通道与 SemVer 排序）且存在于本地 Git 的最高版本 Release 标签，跳过未发包的失败孤儿标签（如 `v0.20.9`）并自动过滤例行 `chore(release): bump` 提交，`gh` 不可用时无缝回退 `git describe`。
- **回归验证**：扩展 `tests/test_build_versions.py`（6/6 通过，覆盖孤儿标签跳过、草稿忽略、Stable/Beta 通道分流、真实临时 Git 仓库端到端生成与回退路径），并以本机仓库实测 `v0.20.10` 准确锚定至 `v0.20.8`；Ruff、文件体积、架构边界与单测全绿。

### 2026-12-23 · 修复 NSIS 覆装升级与卸载遗留旧版 `_internal/` 运行库文件（解决 `v0.20.9` 验收阻断）
- **根因与修复**：`v0.20.8 → v0.20.9` 因 ADR-012 剔除 `tkinter` 使 `_internal/` 由 1003 文件瘦身至 104 文件，覆装升级后旧版 Tcl/Tk 文件遗留导致新版卸载无法清空 `_internal/`；更新 `desktop/src-tauri/nsis/hooks.nsh`（保留 UTF-8 BOM 并通过本机 `makensis /WX` 零警告编译），在 `NSIS_HOOK_PREINSTALL` 识别已有安装时先清空旧 `$INSTDIR\_internal`，并在 `NSIS_HOOK_POSTUNINSTALL`（`$UpdateMode <> 1`）兜底清理 `$INSTDIR\_internal` 且保持 `projects/`、`config/`、`saves/`、`cache/`、`logs/` 零误伤。
- **验收诊断增强与回归验证**：`scripts/verify_release.py` 卸载残留报错补齐精确残留文件/数量摘要（`_describe_leftovers`）；扩展 `tests/test_nsis_and_i18n_config.py` 与 `tests/test_release_verification.py`，Ruff、文件体积、架构边界与全量 Python 单测全绿。下一步：升版 `v0.20.10` 推 Tag 正式发版。

### 2026-12-23 · 远端打包三轨闭环：`workflow_dispatch` 预览产物、一键升版脚本与发版文档对齐
- **预览打包与版本号同步工具**：`.github/workflows/release.yml` 将 `.sha256` 校验拆为通用步骤，并为手动 `workflow_dispatch` 补齐 7 天预览 Artifact 上传（`kotodeck-win64-preview-<run_number>`），正式 Release 与 `latest.json` 仍严格门禁于 `refs/tags/v*`；新增 `scripts/bump_version.py` 精确同步 Python/Node/Tauri/Rust 6 处版本号（支持 `--check`、`--dry-run` 与 `beta` 预发布号）。
- **文档与回归验证**：同步更新 `AGENTS.md`、`README.md`、`docs/COLLABORATION.md` 固化本机 `gh` 预览打包与三轨发版命令；扩展 `tests/test_build_versions.py`（4 项全绿），Ruff、268 文件体积、169 架构边界、`compileall` 与 308/308 Python 单测全绿。下一步：触发一次 `workflow_dispatch` 实测 ADR-012 瘦身预览包，验收后升版发 `v0.20.9`。

### 2026-12-23 · 方案 B 混合演进：WinRT 离线 OCR 与 Win32 截屏框选下沉 Rust 原生层（`ADR-012`）
- **Rust 原生热路径与随机令牌回环桥接**：新增 `desktop/src-tauri/src/{win_ocr,screen_capture,screen_picker,native_bridge}.rs`（均 `< 500` 行），实现进程内 `Windows.Media.Ocr.OcrEngine`、Per-Monitor V2 DPI 感知 GDI 截屏与双缓冲 Win32 暗化框选遮罩；`lib.rs` 启动仅绑定 `127.0.0.1:0` + 随机 24 字节 `X-Koto-Native-Token` 的桥接服务，Release 模式通过环境变量直传 Sidecar，Debug 模式由前端同步至 `POST /api/ocr/native-bridge`。
- **Python 原生优先无缝回退与剔除 `tkinter` 崩溃修复**：新增 `core/ocr/native_bridge.py`（直连 `HTTPConnection` 免疫全局代理）并接入 `core/ocr/{recognition,screen_ocr}.py`；`build_exe.py`（及本地 `kotodeck-server.spec`）排除 `tkinter`/`_tkinter`，同时将 `PIL.ImageTk` 移入 `_pick_screen_box_state()` 延迟导入，修复打包版无 `tkinter` 启动即报 `ModuleNotFoundError` 的隐患；同步更新 `AGENTS.md`、`CLAUDE.md`、`docs/ARCHITECTURE.md`、`docs/DECISIONS.md`（`ADR-012`）。
- **验证状态与下一步**：`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（`108.09s`：Ruff、`268` 文件体积、`169` 文件架构边界、Python `305/305`、Vitest `61/61`、Playwright E2E `2/2`、Vue 构建、`cargo check --locked`），`cargo test --lib` `3/3`；实测 `build_exe.py --sidecar-only` 瘦身后产物由 `1003 files / 49.6 MB`（`_internal/` 42.5 MB）降至 **`104 files / 42.01 MB`**（`_internal/` 103 个文件 / 34.97 MB，彻底无 `_tkinter.pyd` 与 Tcl/Tk 目录，仅余 14 KB 的 Pillow 内置 `PIL/_imagingtk.cp313-win_amd64.pyd`）；另已顺手给 `.github/workflows/release.yml` 的 `actions/checkout@v4` 补齐 `fetch-depth: 0`，避免 `latest.json` 的 `notes` 因浅克隆仅收录 1 条提交。

### 2026-12-23 · 自动更新防 GitHub 403 限流三层容错（CI `latest.json` + ETag 缓存 + Atom/网页降级）
- **CI 发布产物与三层容错检查**：`.github/workflows/release.yml` 打 Tag 时自动生成并随 Release 上传 `latest.json`；将更新器拆分为 `core/runtime/updater.py`（325 行）、`core/runtime/updater_github.py`（326 行）与 `core/runtime/updater_parsers.py`（213 行），实现 Stable 优先直拉 CDN `latest.json`、REST API 启用 `ETag` / `304` 缓存、遇到 `403/429` 自动降级重定向 / `releases.atom` 与 `expanded_assets` HTML 解析（兼容伴随 `.sha256` 校验与代理前缀）。
- **限流报错去误导与全量验收**：`server/routes_system.py` 接入 `format_github_http_error()` 准确识别限流响应头并提示预计恢复分钟数（不再误导切换更新通道）；新增 `tests/test_updater_resilience.py`（8 项），`.\scripts\check.ps1`（Ruff、263 文件体积、168 文件架构边界与 301/301 Python 单测）全绿。下一步：按需提交并发布新版本。

### 2026-12-23 · NSIS 自动多语言安装引导、安装目录防污染守卫与轻量化 `i18n` 底座预留
- **NSIS 安装引导自动跟随系统语言 + 防共享目录污染**：更新 `desktop/src-tauri/tauri.conf.json` 配置 `languages: ["English", "SimpChinese", "TradChinese", "Japanese"]`、`displayLanguageSelector: false` 与 `installerIcon: "icons/icon.ico"`，安装与卸载向导自动匹配 Windows 系统语言；扩展 `desktop/src-tauri/nsis/hooks.nsh`（保留 UTF-8 BOM 并通过 `makensis /WX` 严格零警告编译）：新增 `NSIS_HOOK_PREINSTALL` 在交互式安装中若用户手动粘贴已有其他文件的共享目录（如 `C:\Users\...\software`）或盘符根目录则自动落入 `\KotoDeck` 子目录（空目录、原地升级、静默更新 `/S` 均不误伤），并为 `NSIS_HOOK_POSTUNINSTALL` 卸载清数据确认弹窗补齐简中/繁中/日文/英文四语切换。
- **轻量化前端 `i18n` 底座预留（设置页暂不露出开关）**：`server/settings_store.py` 预留 `ui_language`（`auto` / `zh-CN` / `en`，默认 `auto`）；新增零依赖 `desktop/src/i18n/`（`index.ts`、`messages/zhCN.ts`、`messages/en.ts`）并在 `desktop/src/stores/app.ts` 启动时同步，当前 `auto` 安全回落 `zh-CN` 避免中英混杂；新增 `tests/test_nsis_and_i18n_config.py`（3 项）与 `desktop/tests/unit/i18nReserved.test.ts`（2 项），全量 Python 293、Vitest 61、Vue 构建与 `cargo check --locked` 全绿。

### 2026-12-23 · 隐藏检索词（`search_title_zh`）多通道免 Key 批量翻译防 429 修复
- **合并批量请求 + 三级免 Key 自动回退**：重构 `core/library/search_title_helper.py`，无 LLM 时按日/英分组每批最多 8 条合并提交，遇 Google `HTTP 429` 立即触发 180 秒熔断并无缝回退至 **有道移动免 Key 批量翻译（`m.youdao.com/translate`）** 与 **MyMemory 免 Key 批量翻译（`api.mymemory.translated.net/get`）**；严格保持仅写入 `search_title_zh`、不展示、不入词库。
- **单测与 24 款实机复测**：`tests/test_scrape_enhancements.py` 新增 Google 429 熔断 + 有道/MyMemory 逐级回退回归单测（Python 单测达 290/290 全绿，Ruff/文件体积/架构边界全绿）；对 61 款真实样本中 24 款无权威译名作品实机复测，无 LLM Key 下命中率由 `0/24` 提升至 `23/24`（95.8%，总耗时 8.05s）。

### 2026-12-23 · 封面与译名抓取全面增强（本地精确锚点、Steam 616x353、框选截屏设封面、简繁/拼音检索）与 CI 容器词误伤修复
- **本地精确锚点与高清封面升级**：新增 `core/library/local_anchors.py`（提取 `steam_appid.txt`/`steam_emu.ini`/顶层 `README` RJ 号与 Unity `app.info`/RPGM/Ren'Py/Tyrano 内部原名与开发商）并接入 `project.py` 与 `scrape_matcher.py`（支持 `steam_app_id` 100 分精准匹配）；拆出 `core/library/steam_scraper.py` 支持 AppID 直查与优先下载 `capsule_616x353.jpg`（404 无缝回退 `header.jpg`）；`metadata_scraper.py` `scrape_dlsite` 透出 `sample_covers` 样品 CG；`routes_project_media.py` 新增 `POST /capture-cover` 框选截屏设为手动锁定封面。
- **隐藏检索词 LLM 优先与中文宽容搜索**：新增 `core/library/search_title_helper.py` 在配置可用 LLM 时优先批量润色 `search_title_zh`（无 Key 回退 Google 翻译）；新增 `desktop/src/utils/zhSearchNormalize.ts` 接入 `projectSearch.ts` 与 `CommandPaletteModal.vue`，实现简繁/日文汉字折算（如 `時姦→时奸`、`清掃員伝説→清扫员传说`）与拼音首字母匹配（`xrkxq→夏日狂想曲`）；`DetailOverviewTab.vue`、`ProjectInfoModal.vue`、`CoverScrapeGallery.vue` 与 `BatchScrapePreviewPanel.vue` 补齐封面来源徽标、框选截屏设封面、隐藏检索词编辑、DLsite 样品 CG 直选与缩略图预览。
- **修复 `v0.20.5` 发布验收误清「测试作品」**：收紧 `core/library/chinese_detector.py` `_CONTAINER_DIR_RE` 仅拦截明确测试目录词，不再误伤含「测试」二字的正常游戏标题与 `verify_release.py` 沙盒数据；同步更新 `docs/DATA_MODEL.md`，新增 `tests/test_scrape_enhancements.py`（6 项）与 `searchAndCoverEnhancements.test.ts`（3 项），全量验证（Python 289、Vitest 59、Playwright 2、Ruff、258 文件体积、166 架构边界、Vue 构建与 `cargo check`）全绿。

### 2026-12-23 · 入库封面/译名抓取全链路修复与隐藏式 Google 中文检索名（`search_title_zh`）
- **隐藏式中文检索译名（不展示仅检索）**：`core/library/title_translator.py`（`fill_hidden_search_title_zh`）、`batch_scrape.py`、`project.py`、`collections.py`、`server/routes_library.py` 与前端 `client.ts`、`projectSearch.ts`、`CommandPaletteModal.vue` 新增 `search_title_zh` 字段——权威库无译名时默认用 Google 翻译后台补齐隐藏中文名供游戏库搜索框、`Ctrl+K` 命令面板与智能合集检索命中，绝不写入 `title_zh`/`aliases`/`game_catalog.db` 且界面不展示（同步更新 `docs/DATA_MODEL.md`）。
- **入库封面与译名 P0/P1 修复**：修复 `ScanModal.vue` + `appAutoMetadata.ts` 取消勾选 Bing 兜底无效；`routes_project_media.py` 为画廊选图/换图标记 `cover_source="manual"` 防后续覆盖；`extra_scrapers.py` 重写 `scrape_itchio` 嵌套 `div` 切片解析并保留浏览器 UA；`dlsite_cover_upgrader.py` + `routes_library.py` 改为去重后台队列 `enqueue_dlsite_bg_upgrade` 解决分片丢批；`chinese_detector.py`/`title_translator.py`/`metadata_scraper.py` 区分纯汉字日文并接入 DLsite 优先轨；`cover_extractor.py` 补齐 RGSS `Graphics/Titles1` 扫描与旧封面清理，`analytics.py` 补齐 `cover_is_icon` 筛选与质检下载。
- **全量回归验收**：新增 `tests/test_scrape_cover_and_search_title.py`（6 项）并扩展 `p2UxSemantics.test.ts` 与 `scanModal.test.ts`；Ruff、254 文件体积、163 文件架构、JS 语法、Python 283 项单测、Vitest 56 项、Playwright E2E 2 项、`vue-tsc` + `vite build` 与 `cargo check --locked` 全绿。

### 2026-12-23 · 更新器 SHA256 校验闭环（问题 17）与版本基线升级至 `v0.20.4`
- **自动更新 SHA256 全链路闭环**：`core/runtime/updater.py` 新增 `_parse_digest_sha256()`、`_parse_checksum_file()` 与 `_resolve_release_sha256()`，`check_update()` 按 **GitHub 资产 `digest` 字段 → Release 正文 → 伴随 `<installer>.sha256` / `SHA256SUMS.txt` 文件**（自动透传代理前缀、异常优雅降级）解析安装包 SHA256，与 `.github/workflows/release.yml` 产出的 `.sha256` 校验文件及 `UpdateCard.vue` 的 `applyUpdate` 校验无缝衔接。
- **全栈版本基线升级至 `v0.20.4`**：同步更新 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml`、`desktop/src-tauri/Cargo.lock` 与 `PROGRESS.md`（因远端已存在旧 `v0.20.3` 标签，升至 `v0.20.4` 可在 GitHub Actions 自动执行 `v0.20.3 → v0.20.4` NSIS 升级验收）。
- **发版前全量验收**：扩展 `tests/test_updater_nsis.py`；`.\scripts\check.ps1`（277 项 Python 单测）、Vitest（55/55）、`npm run build`、Playwright E2E（2/2）与 `cargo check --locked` 全绿。

### 2026-12-23 · P2 第二批：高水位核心文件拆分、C4 历史 `\game` 路径自愈与单测句柄警告清理
- **高水位文件职责拆分**：将 `server/routes_projects.py`（496 行）中的元数据查询/应用、资料修改、引擎重识与封面动作抽离至 `server/routes_project_media.py`（拆分后两文件均 `< 290` 行，保持 `GAME_PROCESSES` 与外部路由签名零破坏）；将 `desktop/src/views/SavesView.vue`（493 行）中的快照表格与时间线卡片抽离至 `desktop/src/components/SaveSnapshotsPanel.vue`（拆分后两文件均 `< 350` 行）。
- **C4 项目体检历史子目录自愈**：`core/runtime/health_check.py` 在主程序与目录检查中检测历史遗留的 `\game`/`\www`/`\resources\app` 内部子目录并提示 `normalize_game_dir`；`core/runtime/health_repair.py` 实现一键归位（同步更新 `game_dir`、`exe_path`、`installations`、硬指纹与内容签名）；`ProjectHealthModal.vue` 接入 `normalize_game_dir` 自动修复按钮。
- **单测句柄警告清理与文档同步**：`tests/test_import_pipeline_fixes.py` 清理 Keep-Alive 连接池前显式关闭 socket、`tests/test_offline_extract_upgrades.py` 全部改用 `with open(...)`，消除全部 `ResourceWarning`；扩展 `tests/test_c4_health_check.py` 与 `desktop/tests/unit/healthCheck.test.ts` 并同步 `PROGRESS.md` 顶部单测计数。

### 2026-12-23 · P2 第一批：状态语义统一、搜索容错、`\game` 纳管路径修正与 0 句细化原因
- **状态语义统一与无存档禁用备份**：`LibraryGameCard.vue` 与 `DetailHeroBanner.vue` 区分「已提取（待翻译）」与「未翻译」；`adapters/unity/adapter.py` 去除内部 Python 依赖术语并输出玩家友好的 BepInEx/XUnity/OCR 引导；`ProjectSavesCard.vue` 与 `SavesView.vue` 在探测到无存档目录或空目录时禁用备份按钮并显示中文提示。
- **游戏库搜索容错**：新增 `desktop/src/utils/projectSearch.ts` 并接入 `LibraryView.vue`，支持 NFKC 全角归一、忽略空格/标点差异（如 `ScarletLaw` ↔ `Scarlet Law`、`ptbr` ↔ `PT-BR`）及多词 AND 组合搜索。
- **`\game` 等内部结构路径规范化与 0 句原因细化**：新增 `core/library/path_normalizer.py` 并接入 `project_helpers.py`、`project.py`、`identity.py`，将误选的 `\game` / `\www` / `\resources\app` 自动归位至真正游戏根目录；`adapters/tyrano/adapter.py`（区分无 `.ks`、纯演出默剧与 `[iscript]` 脚本）与 `adapters/godot/adapter.py`（透出 Godot 版本与二进制编译资源 `.scn/.res/.gdc/.translation` 统计）补齐 0 句细化中文原因。
- **回归验证**：新增 `tests/test_p2_batch1_ux_and_reasons.py` 与 `desktop/tests/unit/p2UxSemantics.test.ts`；`.\scripts\check.ps1`、Vitest 与 `vue-tsc` + `vite build` 全绿。

### 2026-12-23 · 修复 P1 问题 56/57：吉里吉里（含内嵌 XP3 exe）与 NScripter 扫盘识别及中文说明
- **轻量特征探测与双适配器落地**：新增 `core/library/archive_probes.py`（毫秒级 PE overlay 偏移解析与 XP3 11 字节魔数探测，支持 True Remembrance 类内嵌 XP3 exe 及 May Sky 类 `0.txt + arc.nsa` / `nscript.dat`）；新增 `adapters/kirikiri/` 与 `adapters/nscripter/` 并注册至 `adapters/__init__.py` 与 `import_hygiene.py`，提取时返回清晰中文「暂不支持静态提取，建议局内 OCR」说明并兼容 `ManualTransFile*.json` 桥接。
- **前端引擎能力与扫盘提示同步**：`projectMetadata.ts`、`LibraryToolbar.vue` 与 `ScanModal.vue` 补全 `kirikiri`/`nscripter` 选项、不可挂载中文说明、引擎筛选及扫盘列表「暂不支持提取（可用 OCR）」徽标。
- **回归验证**：新增 `tests/test_adapter_kirikiri_and_nscripter.py` 并扩展 `desktop/tests/unit/taskReport.test.ts`；`.\scripts\check.ps1`、Vitest 与 `vue-tsc` + `vite build` 全绿。下一步：进入 P2 修复（状态语义统一、搜索容错、`\game` 路径与 0 句细化原因）。

### 2026-12-23 · 修复 P1 问题 61：刮削过滤父目录名与低置信结果，打通待确认队列批量处理
- **阻断父目录名错当作品名**：`core/library/chinese_detector.py` 新增 `is_container_or_noise_dir_name()`、`_is_multi_game_parent()` 与 `is_polluted_dir_title()`，收紧 `extract_local_chinese_title()` / `detect_bundled_chinese()` 仅在结构子目录且非多游戏/容器父目录下才参考父目录；`import_hygiene.py`、`batch_scrape.py`、`title_translator.py` 与 `routes_library.py`（`auto-fill-covers`）全链路过滤并自动清洗「Koto Deck测试」类历史污染名。
- **低置信结果宁可留空并进待确认队列**：`core/library/scrape_matcher.py` 将无 RJ 号且得分 `< 80` 的匹配统一转入 `needs_confirm`；`title_translator.py` 与 `analytics.py` 透出 `needs_confirm_items`；`BatchScrapeModal.vue` 与 `BatchScrapePreviewPanel.vue` 承接一键补全与批量刮削的低置信队列，支持按「待确认队列」筛选及「待确认全跳过 / 全采首项」批量处理。
- **回归验证**：扩展 `tests/test_c1_batch_scrape_matching.py` 与新增 `desktop/tests/unit/batchScrapeQueue.test.ts`；`.\scripts\check.ps1`、Vitest 与 `vue-tsc` + `vite build` 全绿。下一步：修复 P1 问题 56/57（吉里吉里 XP3 内嵌与 NScripter 扫盘识别及中文说明）。

### 2026-12-23 · 修复 P1 问题 62：引擎误判逃生口（手动改引擎 + 重新识别）与 generic 通用文本扫描
- **RPG Maker 散文件识别与 generic 通用扫描**：`adapters/rpgmaker/adapter.py` 支持 `game/` 与单层嵌套目录及无 `js/` 散文件 MZ 布局探测；新增 `adapters/generic/text_scanner.py` 并接入 `adapters/generic/adapter.py`，`generic` 模式开放 JSON/PO/CSV/INI/YAML/XML 与文本子目录通用扫描及 MTool 导出，0 句返回中文切换引擎/OCR 引导。
- **引擎手动修正与重新识别闭环**：`core/library/installations.py` 新增 `set_engine()`（同步更新当前版本记录、指纹与内容签名）与 `redetect_engine()`；`server/routes_projects.py` 新增 `POST /api/projects/<id>/redetect-engine`；`DetailHeroBanner.vue`、`DetailOverviewTab.vue`、`PipelineStepsGrid.vue` 与 `TabPipeline.vue` 提供引擎下拉切换与一键「重新识别」。
- **回归验证**：新增 `tests/test_adapter_generic_and_redetect.py` 与 `desktop/tests/unit/engineOverride.test.ts`；`.\scripts\check.ps1`、Vitest 与 `vue-tsc` + `vite build` 全绿。下一步：修复 P1 问题 61（刮削过滤父目录名与低置信待确认队列）。

### 2026-12-23 · 修复 P1 问题 59：启动探活防秒退、禁止假报「在玩」与一键打开日志
- **启动探活与环境净化**：重写 `core/runtime/process_manager.py`（新增 `GameLaunchError`、`logs/launch_<id>.log` 输出捕获、清理 `ELECTRON_RUN_AS_NODE`/`NODE_OPTIONS`/`_MEIPASS*` 等 Sidecar 遗留变量、1.2s 启动探活与 Windows 子进程存活检测、5 秒内异步崩溃回滚 `play_status`）；`core/runtime/launch_service.py` 改为探活通过后才将 `unplayed` 推进为 `playing`，启动失败自动回滚本次自动挂载。
- **Tyrano 挂载与错误出口加固**：`adapters/tyrano/adapter.py` 缺失 `index.html` 时明确报错且 `</body>` 大小写无关匹配；`import_hygiene.py` 排除 Electron 辅助进程；`server/routes_projects.py`（422 透出 `log_path`/`exit_code`）与 `server/routes_system.py`（`/api/diagnostics/open-logs`、`recent_failures`）补全日志定位接口。
- **前端全入口报错与日志按钮**：`toast.ts`/`ToastHost.vue`/`launchHelper.ts` 支持错误提示内嵌「打开日志」按钮，全站 7 处启动按钮与 `app.ts` 轮询全面接入；扩展 `tests/test_c3_library_and_launch.py` 与新增 `desktop/tests/unit/launchFailure.test.ts` 验证全绿。下一步：修复 P1 问题 62（引擎误判无逃生口）。

### 2026-12-23 · 修复 P0 问题 60：禁止不同名游戏自动归并，补齐标题相似度门槛与待确认队列
- **过滤引擎默认模板指纹**：`core/library/fingerprints.py` 拦截 Tyrano/Ren'Py/RPGM/Unity 默认工程占位标识，Tyrano 内容采样跳过 `system/` 模板脚本与 `[iscript]` JS 块，且 `content_similarity` 要求至少 3 句重合。
- **标题/路径相似度门槛与禁止跨作品自动归并**：新增 `core/library/merge_guard.py` 并在 `core/library/identity.py` 接入 `compute_title_path_similarity()`、`auto_merge` 与 `needs_confirm`；L1/L2 命中时必须满足 `title_similarity >= 0.55` 且 `confidence >= 0.85` 才允许自动归并，不同名或低置信一律拦截并转入待确认队列。
- **批量入库待确认闭环**：`server/routes_library.py` `/api/library/batch-open` 不再静默归并低置信项而是返回 `pending_confirmations`；`desktop/src/components/ScanModal.vue` 内嵌待确认归并队列（默认「单独入库（推荐）」防词库与启动路径污染）；新增 `tests/test_identity_merge_guard.py` 与 `scanModal.test.ts` 回归验证全绿。下一步：进入 P1 修复（问题 59 Tyrano Electron 挂载启动静默失败）。

### 2026-12-23 · 修复 P0 问题 58：Ren'Py 7 (Python 2) 挂载崩溃与挂载前兼容预检
- **Python 2/3 双兼容挂载器**：重写 `adapters/renpy/loader_template.rpy`，彻底移除 f-string（改用 `%` 格式化 + URL 编码），兼容 `urllib2`（移除 `method=` 与 `with urlopen`）、`basestring` / `u"..."`、`threading.Thread.daemon`、`io.open`、无 `os.replace` 兜底及旧版无 `gui` 对象保护。
- **挂载前兼容预检与旧缓存清理**：新增 `adapters/renpy/compat.py`（`inspect_renpy_runtime` 探测 Ren'Py/Python 版本、`validate_renpy_loader_code` 静态 AST 拦截 Py3 专属语法与 API）；`adapters/renpy/adapter.py` 挂载前先过预检（不通过零写入报错），成功后自动清理残留 `00_nexttrans_loader.rpyc` 并透出 `compat_warning` 至 `desktop/src/api/projectMetadata.ts`。
- **回归验证**：新增 `tests/test_adapter_renpy_compat.py` 与 `desktop/tests/unit/taskReport.test.ts` 用例；`.\scripts\check.ps1`、Vitest 与 `vue-tsc` + `vite build` 全绿。下一步：修复 P0 问题 60（不同游戏错误自动归并）。

### 2026-12-23 · 根治 P0 问题 52：统一 OCR 日志落盘至 `kotodeck.log` 与失败分因透传
- **日志命名空间对齐**：将 `core/ocr/{recognition,screen_ocr,live_ocr}.py`、`core/runtime/runtime_translator.py` 与 `server/{routes_ocr,routes_live_ocr}.py` 日志器统一归入 `kotodeck.*` 层级并在 `server/app.py` 预热阶段写入启动记录，彻底解决 `logs/kotodeck.log` 持续 0 字节且 OCR 故障无记录的问题。
- **失败分因与防静默留白**：`screen_ocr.py` / `routes_ocr.py` 新增 `capture_screen_region_detailed()` 区分主动取消、框选过小与抓屏失败并校验失效 `project_id`；`recognition.py` 支持 `-PreferredLang` 并回传 `lang`/`available_langs`；`screen_ocr.py`、`live_ocr.py` 与 `runtime_translator.py` 严格分开回报 `ocr_empty` / `ocr_failed` / `no_api_key` / `translate_failed` 中文提示；`OverlayApp.vue` 与 `LiveOcrOverlayPanel.vue` 持久展示中文提示条。
- **回归验证**：扩展 `tests/test_d2_live_ocr.py` 与 `desktop/tests/unit/liveOcrOverlay.test.ts`；`.\scripts\check.ps1`、Vitest（19 文件 46/46）、Playwright E2E、`vue-tsc` + `vite build` 与 `cargo check --locked` 全绿。下一步：修复 P0 问题 58（Ren'Py 7 / Python 2 挂载崩溃）。

### 2026-12-23 · 版本基线升级至 v0.20.3 与 Release 打包前置检查
- **全栈版本同步至 `0.20.3`**：统一更新 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml`、`desktop/src-tauri/Cargo.lock` 与 `PROGRESS.md` 基线版本。
- **Release 打包前置加固**：补齐 `desktop/src-tauri/nsis/hooks.nsh` UTF-8 BOM（避免英文 Windows CI 下 `makensis` 按 ACP 解码导致卸载提示中文乱码），并以本机 `NSIS-3.13/makensis.exe` 实测通过；核验 `.github/workflows/release.yml`、`.gitignore` 与 `build_exe.py` 无遗漏资源。
- **全量门禁通过**：`.\scripts\check.ps1`、`npx vitest run tests/unit`、`npm run build` 与 `cargo check --locked` 全绿。

### 2026-12-23 · 收口 3 项 P2 体验优化：Godot 中文目录存档、快启抽屉收窄与记忆、NSIS 卸载数据确认
- **Godot 中文目录名存档命中与模块拆分**：新增 `core/library/save_engine_probes.py` 承接各引擎存档探测（`core/library/save_detection.py` 由 438 行降至 ~320 行、脱离体积预警）；支持纯 Python 只读解析 Godot `.pck` / `.exe` 内嵌 `project.binary`（`ECFG`）与 `project.godot` 中的 `application/config/name`，并在候选匹配补充 `.pck` 基名与作品原名/别名。
- **右侧快启抽屉收窄与折叠记忆修复**：`LibraryQuickDrawer.vue` 宽度由 `340px` 收窄至 `w-[292px] xl:w-[308px]` 并加固主操作按钮防换行；`LibraryView.vue` 修复 `localStorage` 显式保存 `'0'` 时被窄窗默认折叠覆盖的问题，默认窄窗阈值调为 `< 1280px`。
- **卸载删除数据二次确认（问题 50）**：`desktop/src-tauri/nsis/hooks.nsh` 在交互式卸载勾选删除应用数据且非覆盖升级时弹出中文警示确认框（明列 `projects/`、`saves/`、`config/`、`cache/`、`logs/`），默认聚焦「否」防误清数据，同时保留 `IfSilent` 静默路径兼容 F12 发布门禁。
- **回归验证**：扩展 `tests/test_save_detection_priority.py` 与 `desktop/tests/unit/libraryOrg.test.ts`；`.\scripts\check.ps1`、Vitest（19 文件 44/44）与 `vue-tsc` + `vite build` 全绿。

### 2026-12-23 · 深度代码审查（Review）缺陷收口：OCR 参数/全屏遮罩、预算进度竞态、401/404 中文化与悬浮窗工作区钳制
- **OCR 与悬浮窗加固**：`core/ocr/screen_ocr.py` 修正通用模式 `call_llm(rt_cfg, msgs)` 参数顺序、恢复选区遮罩全屏 `geometry`/`cursor="cross"` 与清理死代码；`core/ocr/recognition.py` 将 Vision OCR 超时上限放宽至 `90s`；`desktop/src-tauri/src/lib.rs` 改用 `monitor.work_area()` 避开任务栏并先 `unminimize()` 再钳制坐标。
- **预算暂停与进度竞态修复**：`core/translation/translation_worker.py` `run()` 返回实际执行标志、`translator.py` 按 `ran is not False` 计数并在末尾补发终态 `progress_cb`；`server/tasks.py` 与 `desktop/src/api/projects.ts` 递归兼容嵌套 `pipeline` 预算暂停且 `getTaskStatusLabel()` 显示「预算暂停」；`TabPipeline.vue` 切换项目时重置活跃任务。
- **配置容错与回归验证**：`core/translation/llm.py` 中文化 HTTP 401/403/404 含 HTML 响应、`TabLlm.vue` 经 `await nextTick()` 自动展开模型下拉；补齐 4 处单测，`.\scripts\check.ps1`、Vitest（19 文件 43/43）、`vue-tsc` + `vite build` 与 `cargo check --locked` 全绿。下一步：收口 3 项 P2 优化（Godot 中文目录存档、快启抽屉收窄与记忆、NSIS 卸载清理提醒）。

### 2026-12-23 · 收口 P2 体验小项：统计弹窗 Esc 关闭与 Godot 零提取 OCR 引导
- **统计弹窗快捷键补齐**：`desktop/src/components/LibraryStatsModal.vue` 挂载时注册全局 `Escape` 监听并在卸载时清理，修复统计看板按 `Esc` 无法关闭的问题。
- **Godot 零提取下一步引导**：`adapters/godot/adapter.py` 在未发现可读文本或 `.pck` 未读出文本时的中文 `reason` 中补充「可直接尝试局内截屏/连续 OCR 翻译」引导。
- **回归验证**：扩展 `tests/test_adapter_godot.py` 与 `desktop/tests/unit/libraryOrg.test.ts`；`.\scripts\check.ps1`、Vitest（19 文件 43/43）与 `vue-tsc` + `vite build` 全绿。

### 2026-12-23 · 修复问题 53 & 问题 38 残留：自定义模型下拉、测试连接超时与缺 `/v1` 报错中文化
- **后端容错与慢模型超时放宽**：`core/translation/llm.py` `_http_json()` 捕获 `json.JSONDecodeError`，遇到 HTML 响应立即抛出 `NonRetryableHTTP` 给出中文提示（未含 `/v1` 时明确提示检查是否缺少 `/v1` 路径）并中文化超时/网络错误；`test_connection()` 超时上限由写死 `25s` 放宽至 `15–120s`（默认 `60s`）并同时返回 `ms` 与 `latency_ms`；`server/routes_llm.py` `/api/test-llm` 默认超时同步提升至 `60s`。
- **自定义模型下拉组件（替换 `<datalist>`）**：新增 `desktop/src/views/settings/ModelComboBox.vue` 并接入 `TabLlm.vue`（与 `desktop/src/api/system.ts` 透传 `timeout`），提供显式下拉箭头、已有文本一键展开全列表、键入过滤、键盘导航与拉取模型后自动展开，彻底解决 WebView2 下 `<datalist>` 点不开的问题。
- **回归验证**：新增 `tests/test_llm_client.py` 与 `desktop/tests/unit/modelComboBox.test.ts`；`.\scripts\check.ps1`（Ruff、240 文件体积、152 文件架构与全量 Python 单测）、Vitest（19 文件 42/42）与 `vue-tsc` + `vite build` 全绿。下一步：收口 P2 小项（统计弹窗 `Esc` 关闭与 Godot 零提取下一步引导）。

### 2026-12-23 · 修复问题 54：不支持挂载引擎禁用开关并透传 skipped 中文说明
- **统一挂载能力与反馈解析**：`desktop/src/api/projectMetadata.ts` 新增 `isEngineMountSupported()`、`getMountUnsupportedReason()` 与 `describeMountResponse()`，将 `wolf`、`godot`、`rpgmaker_rgss`、`generic` 统一归为暂不支持运行期挂载；挂载返回 `skipped` 时优先透传后端 `reason`（`toast.info`），不再误弹「已零残留卸载还原」。
- **全站 7 处挂载入口收口**：`LibraryQuickDrawer.vue`、`DetailHeroBanner.vue`、`WorkbenchView.vue`、`PipelineStepsGrid.vue`、`TabPipeline.vue`、`ExistingTranslationPanel.vue` 与 `TasksView.vue` 统一接入，不支持引擎隐藏/禁用开关并显示离线提取/OCR 引导。
- **回归验证**：`desktop/tests/unit/taskReport.test.ts` 新增问题 54 单测；Vitest（18 文件 41/41）、`vue-tsc` + `vite build` 与 `check_file_sizes.py`（239 文件 0 超限）全绿。下一步：修复问题 53（大模型自定义下拉、测试连接超时与缺 `/v1` HTML 报错中文化）。

### 2026-12-23 · 修复问题 55：翻译任务进度条百分比误报 100% 与 STEP 3 实时同步
- **后端进度与预算暂停收口**：`core/translation/translator.py` 在停止信号已置位后不再将短路返回的剩余 futures 计入 `done_jobs` 或刷进度，并在触发预算上限时上报 `phase: "paused_budget"`；`server/tasks.py` 将 `_normalize_progress` 改为优先按 `(translated + failed) / total_items` 计算百分比（未全部完成上限 `99%`），修复整数 `percent=1` 误乘 100 的缺陷，且预算暂停终态不强置 `percent=100`。
- **前端百分比与 STEP 3 联动**：`desktop/src/api/projects.ts` `getTaskPercent()` 优先按条目数计算并尊重 `paused_by_budget`；`desktop/src/views/workbench/TabPipeline.vue` 运行期间按 `taskBaseTranslated + progress.translated` 实时刷新 STEP 3 已翻句数与百分比，消除与任务进度条不一致。
- **回归验证**：新增 `tests/test_b2_budget_and_queue.py` 与 `desktop/tests/unit/taskReport.test.ts` 回归单测；`.\scripts\check.ps1`（Ruff、239 文件体积、152 文件架构、全量 Python 单测）、Vitest（18 文件 40/40）与 `vue-tsc` + `vite build` 全绿。下一步：修复问题 54（不支持挂载引擎的开关反馈错乱）。

### 2026-12-23 · 修复问题 52：局内截屏 OCR 静默空白、选区层取消反馈与伴随窗越界
- **后端 OCR 链路与日志贯通**：`core/ocr/recognition.py` 保留 WinOCR PowerShell 退出码与单图 `error` 并写入 `logging`；`core/runtime/runtime_translator.py` 将 `source="ocr"` 超时上限放宽至 `60s` 并在全失败时透出 `error`；`core/ocr/screen_ocr.py` 统一输出 `lines[].src`/`text`、规整 Vision 回退 `lines`、通用模式优先走已配置 LLM、透传中文 `warning`，并加固框选遮罩高对比提示条、可点击「取消」按钮与 `bind_all("<Escape>")`。
- **悬浮窗展示与坐标防越界**：`desktop/src/api/overlay.ts` 与 `desktop/src/OverlayApp.vue` 兼容 `src ?? text` 及 `ocr_text`/`translated` 兜底，持久展示中文 `warning` 并在无译文时给出明确提示；`desktop/src-tauri/src/lib.rs` 默认居中创建 `overlay` 并在每次显示前后按当前/主显示器边界钳制坐标，彻底消除越界出屏。
- **回归验证**：新增 `tests/test_d2_live_ocr.py` 与 `desktop/tests/unit/liveOcrOverlay.test.ts` 回归单测；`.\scripts\check.ps1`（Ruff、239 文件体积、152 文件架构与全量 Python 单测）、Vitest（18 文件 39/39）、`vue-tsc` + `vite build` 与 `cargo check --locked` 全绿。下一步：修复问题 55（翻译任务进度条百分比错误）。

### 2026-12-22 · v0.20.2 真机深测 UI 收口（封面 16:10 铺满、破图兜底与刮削保序）
- **封面贴合、破图兜底与优先级收口**：`CoverImage.vue`、`LibraryGameCard.vue`、`LibraryToolbar.vue`、`DetailHeroBanner.vue` 将默认横版比例调为 `16:10`、`useContain` 阈值放宽至 `1.42`（`4:3` DLsite 与 `16:9` 封面自动铺满、纯竖版保留氛围留边）并补齐 `@error` 手柄占位兜底；`project.py`/`client.ts`/`dlsite_cover_upgrader.py`/`extra_scrapers.py`/`title_translator.py`/`batch_scrape.py`/`appAutoMetadata.ts` 透出 `cover_source`、打通 `local` 图自动升至高置信权威库封面（7 天冷却 + `manual` 保护），并严禁任何 Bing 搜图覆盖正常本地图。
- **刮削保序防重排**：`appAutoMetadata.ts`、`app.ts`、`LibraryView.vue`、`ScanModal.vue`、`BatchScrapeModal.vue` 统一接入 `mergeProjectsInPlace()`、`refreshProjects({ preserveOrder: true })` 与 `dlsite_bg_upgrade_scheduled` 8s 防抖，彻底消除后台刮削导致卡片跳动重排。
- **引擎归属核验与报告同步**：实查本地《苍色之光》目录为 Electron 封装 RPG Maker MV/MZ（`resources/app/src` + `Save/*.rpgsave`），识别 `rpgmaker` 准确无误；同步回归报告第十三章并新增 `desktop/tests/unit/coverAndMetadataOrder.test.ts`。

### 2026-12-22 · v0.20.1 回归测试报告 P0–P2 收口、伴随窗防死锁与收尾补齐
- **P0/P1/P2 修复与验证（`fcf8db7` / `3646a5a` / `5921d68`）**：Wolf v3 LZ4 raw block 解压与防假成功 `reason`（官方样本 `SampleMapA.mps` 实测 `scenes=5`、285 句对白）；`save_detection.py` 已知生效层级优先 + Unreal 子项目名匹配与排除 `Saved` 父目录竞争；Godot 加密/异常 `reason` 中文化；`LibraryView.vue` 四弹窗与 `OverlayApp.vue` 统一接入 `namedAsync`；`LibraryGameCard.vue` 区分「已译完」（绿）与「翻译中」（橙）；Unity `bepinex_detected` 口径对齐；Tauri `lib.rs` 将 `toggle_overlay`/`show_overlay`/热键/托盘移至 `spawn_blocking` + `overlay_lock` 修复 WebView2 死锁。
- **收尾勘误与补全**：补落盘 `desktop/src/api/projects.ts` `browsePath()` 异常直接抛中文错误（修复此前 CRLF 未命中导致静默回退卡死）；清理 `adapters/godot/adapter.py` `_humanize_godot_reason()` 不可达死代码；`.github/workflows/release.yml` 增加 tag 发版 `.sha256` 生成步骤；同步回归测试报告第十二章与问题 44–49 修复记录（残留：Godot 中文目录名存档漏检（低）、右侧抽屉宽度）。
- **真机与虚拟机复测全过**：Python 249 项 0 败、Vitest 34/34、`vue-tsc` + `vite build` 0 警告；Windows 真机 42 款入库恢复、HS Tutor 挂载不崩溃并零残留卸载、伴随窗/Alt+Q、关闭至托盘、OCR 页与 `30 Days of Work` 存档定位均验证通过。

### 2026-12-22 · 2026-12-20 详细测试报告遗留项批量修复（共四批 27 项）
- **第一批（14 项）**：弹窗 `Escape` 关闭与 `Ctrl+K` 遮罩防叠加（`ScanModal` / `ProjectHealthModal` / `ProjectInfoModal` / `App.vue`）；质检 0 问题不自动切换至空白异常筛选（`TabDict.vue`）；校对编辑框双击自动聚焦并显示快捷键提示（`VirtualDictTable.vue`）；扫盘入库自动回填 `exe_path`（`core/library/project.py`）；存档快照时间戳格式化与 `zip_size` 展示（`SavesView.vue` / `api/system.ts`）；导出 CSV 改名「导出质检 CSV」并提示 0 行先跑质检；导出补丁/tl/`.ntpack` Toast 补全条数与路径（`TabExport.vue`）；任务中心空状态注明仅记后台长任务（`TasksView.vue`）；Wolf 0 句返回中文 `reason`（`adapters/wolf/adapter.py`）；引擎筛选器补全 Godot/RGSS/Wolf（`LibraryToolbar.vue` / `LibraryView.vue`）；收藏按钮点击即持久化（`DetailOverviewTab.vue` / `ProjectInfoModal.vue`）；`server/app.py` 静默忽略 `BrokenPipeError`/`ConnectionResetError`；顶栏 `shrink-0 whitespace-nowrap` 响应式防挤压（`App.vue`）；RGSS 根目录 `Save*.rvdata2/rvdata/rxdata` 检测与顶层安全压缩（`save_detection.py` / `saves.py`）。
- **第二批（7 项）**：Ren'Py 挂载启用自动字体时检测本机 CJK 字体缺失并返回 `font_warning`（`adapters/renpy/adapter.py` / `TabPipeline.vue`）；校对右侧人设抽屉新增 `compact` 单列模式防止 1440px 下标题竖排挤压（`TabMeta.vue` / `WorkbenchView.vue`）；已有译文页徽章口径明确为「词库已入库 / N 条（含内置/已有）」（`ExistingStatusBanner.vue`）；非 Windows/WinRT OCR 不可用时显式报中文错误，空状态区分「已扫描 N 张无外文」与「尚未扫描」（`core/ocr/image_ocr.py` / `TabOcr.vue`）；译文包条数标注「快照 N 条」（`TranslationPacksManager.vue`）；跨版本一键升级未配 API Key 时自动降级关闭补翻并返回中文 `warning` 提示（`server/routes_translate.py` / `DetailVersionsTab.vue` / `ProjectInfoModal.vue`）。
- **第三批（4 项）**：修复 2 处非 Windows 环境单测路径假设（`core/ocr/screen_ocr.py` `_exe_basename` + `tests/test_c4_health_check.py` 临时字体桩）；`CommandPaletteModal.vue` 命令面板支持按原名、别名、`original_title` 与 RJ 号检索；`appAutoMetadata.ts` 原地合并后台刮削结果避免列表重排、`LibraryView.vue` 锁定 `drawerProjectId` 防止右侧详情抽屉跳转；`core/library/asar_probe.py` + `adapters/tyrano/adapter.py` 支持 TyranoBuilder Windows NW.js 打包 `.exe`/`package.nw` 识别与只读 `.ks` 提取。
- **第四批（2 项核心中等级）**：`core/library/cache_store.py` 统一覆盖率与校对页非空译文口径、`adapters/renpy/adapter.py` 提取时同步导入内置 `tl/<zh>` 字符串译文、`TabDict.vue` 监听词库变化自动刷新；`batch_scrape.py` 与 `title_translator.py` 收紧无 RJ 号静默刮削落库阈值（`score >= 80`）与非权威 Bing 搜图门槛（`relevance >= 3`）。
- **第五批（专项推进：Godot PCK v3 + §十四界面布局优化）**：`adapters/godot/adapter.py` 新增 `_find_pck_start` 与 PCK v3/v4 `dir_offset` 解析，支持 Godot 4.5+/4.6 PCK v3 及 `.exe` 内嵌 PCK 只读提取；抽离 `desktop/src/components/LibraryGameCard.vue`（同时将 `LibraryView.vue` 从 492 行降至 368 行）消除封面徽标重叠、固定标题行高并落地 5 档语义状态色（官中/已挂载/翻译中 x%/含汉化包/未翻译）；`LibraryView.vue` 右侧详情抽屉支持一键折叠与 `< 1200px` 窄窗默认收起；`TabPipeline.vue` 将四步卡置顶、预算与文风设置折叠收拢为一行摘要；新增 `desktop/src/views/detail/DetailHeroBanner.vue` 并将 `DetailOverviewTab.vue` 改造为顶部游戏 Hero（封面 + 标题 + 开始游戏 + 挂载开关 + 版本切换）加下方折叠作品资料/封面管理面板。
- **第六批（RGSS `rgss3a` + Unity BepInEx 引导 + Wolf 二进制提取专项）**：新增 `adapters/rpgmaker_rgss/rgss_archive.py` 并在 `adapters/rpgmaker_rgss/adapter.py` 接入 `Game.rgss3a`（v3）/ `Game.rgss2a` / `Game.rgssad`（v1）纯 Python 内存只读解包；新增 `adapters/unity/bepinex_probe.py` 识别 Unity `Mono/IL2CPP + x64/x86` 及 BepInEx/XUnity 就绪态，配合 `UnityEnvGuideBanner.vue` / `PipelineStepsGrid.vue`（`TabPipeline.vue` 降至 421 行）与 `DetailHeroBanner.vue` 透传挂载提醒；新增 `adapters/wolf/binary_reader.py` 并在 `adapters/wolf/adapter.py` 接入未加密 `Data/MapData/*.mps`、`CommonEvent.dat`（101/102 事件指令）与 `BasicData/*.dat`（UTF-8/CP932）二进制只读提取，同步补全 RGSS/Unity/Wolf 单测。
- 验证：全量通过 `.\scripts\check.ps1 -Full -SkipNpmCi`（全部 Python 单测、Vitest 34/34、Playwright E2E 2/2、`vue-tsc` + `vite build`、`cargo check --locked`、Ruff、239 文件体积检查 0 超 500 行、152 文件架构边界检查 0 违例）。

### 2026-12-22 · 2026-12-21 实测报告 P0–P2 全量修复收口（10 组问题）
- **P0 核心链路**：修复 Ren'Py 挂载脚本 Windows 字体反斜杠路径崩溃（`adapters/renpy/loader_template.rpy`）；新增 `desktop/src/components/asyncView.ts` 为懒加载页面补齐加载态、错误重试与超时兜底，消除图片 OCR/存档/任务中心白屏；扩展 `core/library/save_detection.py` 与 `saves.py` 补全 Godot / Tyrano 打包版根目录 `*.sav` / Unreal 存档检测并按 `(latest_mtime, 引擎优先级)` 选定 `primary`。
- **P1 可用性与反馈**：Unity/Godot/RGSS 提取 0 句返回明确中文 `reason` 并在 `TabPipeline.vue` 提示；修复 `TabLlm.vue` 预设下拉字段映射、补全 Gemini 原生协议及默认翻译引擎（LLM / 免费 Google）切换；`server/app.py` / `project_helpers.py` / `routes_system.py` 实现报错中文化与堆栈仅入日志；`desktop/src-tauri/src/lib.rs` 伴随窗错误透传至前端 Toast、`UpdateCard.vue` 增加持久化检查更新反馈条。
- **P2 体验与数据可信度**：`CoverScrapeGallery.vue` 改为手动触发封面搜索；`workbench_queries.py` / `TabDict.vue` 新增按文件筛选、50/100/200 条切换与页码跳转；新增 `SceneGroupSidebar.vue` 实现场景按文件分组折叠与 1–2 句碎场景聚合；`project.py` 移除 `generic` 无条件官中误判、`import_hygiene.py`/`metadata_scraper.py`/`cover_extractor.py` 归一封面尺寸体积、`version_detector.py` 过滤 Unity 默认占位版本、`installations.py` 防止多版本合并降级激活旧版。
- 验证：`.\scripts\check.ps1`（242 项 Python 单测、Ruff、232 文件体积、149 文件架构）、`npx vitest run tests/unit`（34/34）、`npm run build`、`cargo check --locked` 全绿。

### 2026-12-21 · 代码防腐烂治理：高密度模块预防性拆分与 Ruff `F401/F841/B023` 门禁升级
- **7 个逼近 500 行红线高密度模块预防性拆分**：
  - Python 后端：新增 `core/ocr/live_ocr_storage.py`（`live_ocr.py` `496 → ~260` 行）、`core/library/chinese_detector.py`（`game_inspector.py` `490 → ~240` 行）、`core/translation/batch_fallbacks.py`（`translator.py` `487 → 437` 行，显式注入 `call_llm_with_usage`/`google_translate` 保持单测 `patch.object` 兼容），各原模块全部保留同对象兼容导出。
  - Vue / Pinia 前端：新增 `desktop/src/stores/appAutoMetadata.ts`（`app.ts` `495 → ~370` 行）、`desktop/src/views/settings/LlmProfileBar.vue`（`TabLlm.vue` `497 → 436` 行）、`desktop/src/views/workbench/ExistingActionFooter.vue`（`ExistingTranslationPanel.vue` `494 → 408` 行）、`desktop/src/components/BatchScrapePreviewPanel.vue`（`BatchScrapeModal.vue` `492 → ~380` 行），体积预警文件数由 37 降至 33。
- **Python 静态防腐烂零告警收口与门禁升级**：清理 136 处 `F401`（历史兼容导出改用 `X as X` 显式重导出）、`F841`（`upgrade_diff.py` 死变量 `old_set` 与 `test_release_verification.py` 死变量）、`B023`（`adapters/renpy/extractor.py` 抽离 `_extract_file` 消除外层循环闭包绑定隐患），并修复 `test_routes_translate.py:87` `ResourceWarning` 未关闭文件句柄；正式将 `F401,F841,B023` 纳入 `scripts/check.ps1` Ruff 硬门禁。
- `.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-21 · 移除全局「老板键」规划残留与全站 UI v2 三套语义主题 Token 收口
- **移除全局「老板键」规划残留**：清理 `CLAUDE.md`、`docs/UI_DESIGN.md` 与 `docs/prototypes/kotodeck-ui-v2-prototype.html` 中遗留的“老板键”描述，统一收敛为实际落地的局内截屏 OCR 热键（`Alt+Q`）与游戏封面隐私模糊开关（`Ctrl+Shift+H`）。
- **全站 UI v2 三主题语义 Token 清零收口**：为 `desktop/src/style.css` 补充原生 `select, option` 主题背景/文字变量映射，并将全站剩余 40+ 个页面、抽屉、弹窗与工作台子组件（`DetailOverviewTab`、`DetailVersionsTab`、`DetailHealthTab`、`ProjectSavesCard`、`CoverScrapeGallery`、`TabPipeline`、`TabExport`、`TabOcr`、`TabMeta`、`RulesPanel`、`SceneProofreader`、`ExistingTranslationPanel`、`MemoryHistoryPanel`、`TranslationPacksManager`、`PreserveNamesModal`、`NameLocksManageSection`、`TabLlm`、`UpdateCard`、`SavesView`、`BatchScrapeModal`、`VersionMatchModal`、`LibraryStatsModal`、`LibraryCollectionsBar`、`ProjectInfoModal`、`ProjectHealthModal`、`OverlayApp`、`LiveOcrOverlayPanel`、`ToastHost` 等）中的旧版 `indigo-*` 与 `dark:bg-zinc-900|950` 硬编码类清零，全面切换为 `kt-surface`、`kt-elevated`、`kt-bar`、`kt-border`、`kt-accent-btn`、`kt-play-btn` 与 `var(--accent)`，确保 `obsidian` / `warm-ink` / `paper` 三套主题在所有二级面板与弹窗内视觉对比度一致。
- `.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-21 · 词典校对大表动态行高虚拟滚动、触底流式续载与海量封面网格懒渲染
- **词典校对动态行高虚拟滚动 + 流式续载**：新增 `desktop/src/views/workbench/VirtualDictTable.vue` 并重构 `TabDict.vue`（由 `412` 行瘦身至 `335` 行，彻底对齐 `kt-*` 三主题语义 Token），通过 DOM 动态行高测量 + `O(log N)` 二分视口切片将数千条流式缓冲词典的挂载 DOM 行数恒定限制在 `< 30` 行，支持长台词多行折行、双击展开 `textarea` 无缝撑开、触底自动追加下一批（`server/routes_translate.py` 单批上限升至 `200`）与批次快捷跳转。
- **海量游戏卡片懒渲染优化**：`CoverImage.vue` 默认启用 `loading="lazy" decoding="async"`（抽屉头图与详情主图 `eager` 直出），`style.css` 与 `LibraryView.vue` 新增 `.kt-card-lazy`（`content-visibility: auto; contain-intrinsic-size: auto 220px`）跳过离屏卡片布局与高斯模糊合成。
- 新增 `desktop/tests/unit/virtualDictTable.test.ts`；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-21 · 10 万句级工作台按需 SQLite 查询、提取源 mtime 缓存与上下文覆盖零截断
- **SQLite 工作台只读索引查询扩展**：新增 `core/library/cache_query_mixin.py` 并接入 `CacheStore` / `ProjectCache`（`get_nonempty_keys`、`find_dst_matches`、`get_entries_page`、`get_context_by_hashes`），使 `cache_store.py` 降至 `438` 行且词典翻页/场景读取仅按主键 `IN` 拉取当前页，彻底消除 `get_scene_entries` 原 `list_context_entries(limit=5000)` 在大项目下的上下文覆盖截断缺陷。
- **提取源与 QA/失败字典 `mtime/size` 有界缓存**：新增 `server/workbench_queries.py`（`server/project_helpers.py` 保持兼容导出并由 `439` 行降至 `284` 行，脱离 `>400` 行预警），对 `dialogue_contexts.json`、`ui_texts.json`、`qa_report.json`、`failed_items.json`、`google_fallback.json` 建立 `(st_mtime_ns, st_size)` 有界缓存；10 万条词库实测词典翻页 `9.87 ms`、单场景 200 行加载 `14.87 ms`、全程 `0` 次整表 `load_cache()`。
- 扩展 `tests/test_scene_proofreader.py`（强制拦截 `load_cache`、验证 `>5,000` 条上下文覆盖不截断及文件更新自动失效）；`.\scripts\check.ps1` 全绿。

### 2026-12-21 · 桌面端主窗/悬浮窗按需拆包瘦身与局内悬浮窗原子就绪握手
- **双窗口动态分流与按需懒加载拆包**：`desktop/src/main.ts` 按 `?mode=overlay` 动态加载 `OverlayApp.vue` 与 `App.vue`；`App.vue`、`LibraryView.vue`、`WorkbenchView.vue` 与 `OverlayApp.vue` 将非首屏视图及低频重型弹窗切换为 `defineAsyncComponent`，配合 `vite.config.ts` `manualChunks`（`vendor-vue` / `vendor-icons` / `vendor-tauri`）彻底消除 `> 500 kB` 巨型单包与混合导入告警。
- **悬浮窗 `notify_overlay_ready` 原子握手**：`desktop/src-tauri/src/lib.rs` 移除首次懒创建悬浮窗时硬编码 `sleep(450ms)` 盲等，改为 `WindowPrefs` 原子标记 `overlay_ready` + `pending_overlay_ocr`；`OverlayApp.vue` 挂载首帧先注册 `listenOcrTrigger` 再在后端连通后调用 `notify_overlay_ready` 零延迟消费积压 `Alt+Q` 截屏请求。
- 扩展 `desktop/tests/unit/liveOcrOverlay.test.ts`；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-21 · 项目级写任务跨类型互斥锁、托盘关闭开关原生同步与标题机翻兜底开关收口
- **项目级写任务互斥锁**：`server/tasks.py` 将 `exclusive=True` 升级为同一 `project_id` 下所有独占写任务跨类型互斥（拦截 `pipeline` 运行期间并发发起 `translate` / `proofread` / `upgrade` 等词库与挂载写冲突，不同项目互不阻塞），并在 `_public_task_view` 过滤内部 `_` 前缀字段。
- **原生托盘关闭开关打通**：`desktop/src-tauri/src/lib.rs` 新增 `WindowPrefs`（`minimize_to_tray`）与 `set_minimize_to_tray` 命令，联动 `window_close` 与 `CloseRequested`；`desktop/src/api/overlay.ts`、`app.ts` 与 `SettingsView.vue` 在启动及保存设置时实时同步，取消勾选后点关闭按钮直接退出并清理 Sidecar。
- **标题机翻兜底开关与语义色对齐**：`server/routes_library.py` `/api/library/translate-titles` 将 `settings.auto_translate_titles` 透传至 `allow_machine_translate`；`SettingsView.vue` 修正默认状态与真实语义文案，开启时自动对未译标题触发补全，并将「外观与快捷键」面板残留硬编码色统一替换为 `kt-*` 语义 Token。
- 扩展 `tests/test_stability_v010.py` 与 `desktop/tests/unit/appShellV2.test.ts`；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-21 · 离线抓取增强与新引擎适配器扩展（Godot / RPG Maker RGSS / Wolf RPG）
- 增强现有四引擎离线提取：`adapters/rpgmaker/adapter.py` 新增 `js/plugins.js` 参数提取与 MV `code 356` 指令；`adapters/tyrano/adapter.py` 新增 `tyrano/lang(s).js` 提取；`adapters/renpy/rpyc_reader.py` 统一支持 `RPA-2.0/3.0/3.2` 头解析、新增 `TranslateString`/`Default`/`SLDisplayable` 关键字参数提取及 `.rpa`/`.rpyc` 失败审计透传（修复未关闭句柄）；`adapters/unity/adapter.py` 接入可选 `UnityPy`（已安装 `1.25.4`）离线直读 `TextAsset`（无依赖时优雅降级）。
- 新增三个纯 Python 零新依赖离线提取适配器并注册进 `adapters/__init__.py`：`adapters/godot/adapter.py`（PCK v1/v2 只读解包 + `.po/.csv/.tscn/.tres/.gd/.dtl` 提取）、`adapters/rpgmaker_rgss/`（轻量 Ruby Marshal v4.8 只读解析器 + 未加密 `.rvdata2/.rvdata/.rxdata` 提取，加密 `.rgss*` 归档记入 `audit.json`）、`adapters/wolf/`（`ManualTransFile*.json` 词库桥接 + 解包明文 `Data/*.txt|json` 提取，加密 `.wolf` 记入 `audit.json`）；均关闭未验证的运行期挂载能力。
- 新增 `tests/test_offline_extract_upgrades.py`、`tests/test_adapter_godot.py`、`tests/test_adapter_rpgmaker_rgss.py`、`tests/test_adapter_wolf.py`；适配器与旗舰流程单测、`ruff --select E9,F63,F7,F82` 与 `check_architecture.py`（142 文件）均通过。下一步：本地终端执行一次 `.\scripts\check.ps1` 全量校验，按需决定 `UnityPy` 是否纳入 Sidecar 打包或进行实机验证。

### 2026-12-21 · 批量入库与多源刮削链路全面优化
- **HTTP 连接池、按域名限流与多源熔断**：新增 `core/library/http_client.py`（`SourceCircuitBreaker`、`host_concurrency_slot`、`pooled_direct_request`、`urlopen_read_with_retry`、`run_source_tasks`）并统一接入 `metadata_scraper.py` 与 `extra_scrapers.py`，直连复用 Keep-Alive 连接（空闲断连无感重连回填，代理或单测 mock 自动回退 `urllib`），全源按域名限制并发防 TLS 握手风暴，连续失败 5 次短时熔断 25 秒（DLsite 地理封锁维持 300 秒）；`import_hygiene.py` 封面宽高比上限收紧至 `2.5` 拦截超宽网站横幅。
- **两级分层短路刮削**：`search_metadata(..., target_meta=..., tiered=True)` 先并发查第一梯队（本地库 / Steam / 月幕 / Bangumi / 有 RJ 号时的 DLsite），已命中带真实中文名与封面的同作品时立即短路，不再请求 VNDB/Booth/itch.io 等第二梯队慢源。
- **单请求批量入库端点与幂等去重**：`server/project_helpers.py` 抽取 `resolve_game_open_target`，`server/routes_library.py` 新增 `POST /api/library/batch-open`，一次加载已有项目列表、幂等跳过已入库目录（`skipped`）、支持同批次版本自动归并、并发提取本地封面且末尾仅写一次 `settings.json`；`ScanModal.vue` 改用 `batchOpenProjects` 并对齐三主题语义 Token。
- **按批次隔离的 Bing 封面兜底与顶栏拖拽修复**：`resolve_chinese_titles` 与 `POST /api/library/translate-titles` 新增 `bing_cover_fallback`，`app.ts` 按显式 `bingFallbackIds` 分批消费避免会话级全局粘滞；移除 `App.vue` 顶栏与 `data-tauri-drag-region` 冲突的双重 `dblclick`/拖拽监听，新增 `capabilities/overlay.json` 隔离主窗与悬浮窗最大化权限。
- 扩展 `tests/test_import_pipeline_fixes.py`（10 项回归）、`desktop/tests/unit/scanModal.test.ts` 与 `appShellV2.test.ts`；`.\scripts\check.ps1 -Full -SkipNpmCi`（223 项 Python 单测、31 项 Vitest、2 项 Playwright E2E、210 文件体积、135 文件架构、Vue 构建与 Cargo 检查）全部通过。

### 2026-12-21 · 实机入库与在线刮削补全链路根因修复
- **防结构子目录误合并**：`identity.py`、`fingerprints.py`、`project.py`、`installations.py` 统一改用 `resolve_meaningful_dir_name` 替代 `os.path.basename`，消除不同游戏下同名 `data` 子目录触发 L3 误合并与 `data_*` ID 问题。
- **DLsite 熔断与刮削防超时**：`metadata_scraper.py` 修复同域跳转到 `restricted-access-notice` / 返回 HTML 时未触发 `_DLSITE_GEO_BLOCKED_UNTIL` 的缺陷；`title_translator.py` 与 `desktop/src/stores/app.ts` 降并发（`CHUNK=4`、`workers=3`）并新增 `retryable_ids` 自动补扫一轮，解决批量入库 TLS 握手风暴漏刮 Steam 译名与封面。
- **远程封面质检与套娃解包**：`download_cover_to_project` 增加 `reject_low_quality=True`（拦截 `256x90` 窄条）与 Steam `capsule_231x87` 按需升高清，`batch_scrape.py`/`title_translator.py` 失败自动回退次候选封面，`routes_library.py` 的 `auto-fill-covers` 同步清理不可用旧封面；`import_hygiene.py` 新增 `unwrap_single_game_dir` 并接入 `POST /api/projects/open` 自动解包单子目录套娃文件夹。
- **封面自适应缩放**：新增 `desktop/src/components/CoverImage.vue`，并接入 `LibraryView.vue`（横版切换为 `16:9`）、`LibraryQuickDrawer.vue`（修复 `cover_is_icon` 在右侧抽屉头图被拉伸放大问题）与 `DetailOverviewTab.vue`；当封面原图与容器宽高比偏差 `> 1.15` 时自动切换「氛围模糊底图 + `object-contain`」完整呈现，消除 Steam/16:9 封面两侧裁字。
- 新增 `tests/test_import_pipeline_fixes.py`（5 项回归测试）；`.\scripts\check.ps1`（Python 218、Ruff、208 文件体积、134 文件架构）、Vitest 30、Vue 构建与 Playwright E2E 2 项全部通过。

### 2026-12-21 · 细分用户数据目录（`projects/config/saves/cache/logs`）
- 新增 `core/storage_paths.py`，将原混放于 `projects/` 下的系统文件按职责拆分为同级目录：`projects/`（纯净游戏项目）、`config/`（`settings.json`、`smart_collections.json`、`task_queue.json`）、`saves/`（存档备份库）、`cache/`（`catalog/game_catalog.db`、`translation_memory.db`、`batch_scrape_history/`）、`logs/`（`kotodeck.log`），同时保持任意临时目录测试隔离。
- 同步更新 `settings_store.py`、`saves.py`、`catalog.py`、`batch_scrape.py`、`collections.py`、`translation_memory.py`、`task_queue.py`、`diagnostics.py`、`import_hygiene.py`、`verify_release.py`、`docs/DATA_MODEL.md` 与 `tests/test_storage_paths.py`（开发阶段直接采用干净目录布局，不保留历史自动迁移代码）。
- 新增 `desktop/src-tauri/nsis/hooks.nsh` 并在 `tauri.conf.json` 注册 `bundle.windows.nsis.installerHooks`：卸载时勾选「删除应用数据」（或 `/DELETEAPPDATA`）且非覆盖升级时，一并清理 `$INSTDIR` 下的 `projects/`、`config/`、`saves/`、`cache/`、`logs/` 及空安装目录；安装/升级完成后触发 `SHChangeNotify` 刷新 Windows 桌面与任务栏图标缓存。
- 启动与退出响应优化：`core/runtime/diagnostics.py` 延迟导入 `Project`/`saves` 且 `server/app.py` 将日志初始化移至端口绑定后的后台预热线程；`desktop/src/api/client.ts` 的 `waitForBackendReady` 为单次握手加 350ms `AbortController` 超时，避免 Windows 回环 `ECONNREFUSED` 阻塞 2 秒；`desktop/src-tauri/tauri.conf.json`、`desktop/index.html`、`desktop/src/main.ts` 与 `lib.rs` 接入 `tauri-plugin-single-instance`（防双开并在托盘驻留时双击图标秒唤主窗）、将隐藏的 `overlay` 悬浮窗改为按需懒创建、主窗口设为 `visible: false` + 深色底色 `#090b0f` 并在 Vue 首帧挂载后立刻显示（消除白屏闪烁），托盘退出先立即隐藏窗口并先 `child.kill()` 再以 `CREATE_NO_WINDOW` 异步清理子进程树。

### 2026-12-20 · 实机导入全链路校验与修复（封包/通用扫盘、坏封面拦截、主程序防误启、防错配与移出清理）
- `core/library/asar_probe.py`、`adapters/tyrano/adapter.py`、`adapters/rpgmaker/adapter.py`：支持 Electron `app.asar` TyranoScript 只读探测/提取与 `resources/app/src` RPGM 识别；新增 `core/library/import_hygiene.py` 扩展 Generic 正资产扫盘（RGSS/吉里吉里/WolfRPG/Godot/UE/EVB-RPGM/Electron，排除 Cheat Engine），实测 `D:\Telegram Desktop` 28/28、`D:\Mygame` 42/42 全量识别零漏扫。
- 命名、启动与防错配：`resolve_meaningful_dir_name` 修复 `YARISUTEMESUBUTA~\data` 命名为 `data`；`find_best_game_exe` 排除 `SetupReiPatcherAndAutoTranslator.exe`/`chcp.exe`/`MTool.exe` 等并贯穿 `open_or_create_project` 与 `add_or_update_installation`；`name_parser.py` 剥离汉字紧贴版本号与 `.1（内层）`；`scrape_matcher.py` 新增英文词级防错配并下调无外部 ID `local` 优先级；`title_translator.py` 直通社区公认名（如 `NTRaholic`）且禁止 `google_fallback` 写入 `game_catalog.db`；`game_inspector.py` 忽略 `.bank`/`.ogg` 音频防误判官中。
- 封面、隔离与干净生命周期：`cover_extractor.py` 移除 Ren'Py `gui/overlay/main_menu.png` 并用 `inspect_cover_quality` 拦截全黑/半透明暗角/窄条图；新增 `desktop/tests/setup.ts` 拦截 Vitest 未 mock 的 `fetch` 并加固 `server/app.py` 对不存在 `project_id` 返回 `404` 不再建空壳目录；移除启动兜底重扫包袱，改为入库当刻一次到位（`chinese_checked=True`）+ 移出同步清理 `game_catalog.db` 本地未核验记录（`purge_deleted_project`）；`LibraryView.vue` 优化图标居中呈现、正式封面 `object-[50%_20%]` 与 `含汉化包` 提示，`ScanModal.vue`/`app.ts` 保持并发受控刮削与失败重试。

### 2026-12-20 · Sidecar 切换为 PyInstaller `--onedir` (`_internal/`) 目录模式随 NSIS 安装包分发
- `build_exe.py` 改用 `--onedir --contents-directory _internal --noupx`，同步 `kotodeck-server` 主程序与同级 `binaries/_internal/`（1003 files, 42.5 MB）；`tauri.conf.json` 通过 `bundle.resources` 映射 `_internal/` 至安装目录同级，保持 `kotodeck-server.exe` 位于安装根目录兼容 `projects/` 与原地升级。
- 同步更新 `.gitignore`、`scripts/check.ps1`（`cargo check` 临时占位与清理）、`.github/workflows/release.yml`、`scripts/installed_app.py`、`scripts/verify_release.py`（卸载零残留校验 `_internal`）及 `tests/test_release_verification.py`，顺带修正 `desktop/tests/unit/appShellV2.test.ts` 的 `projectsApi.fetchProjects` mock。
- NSIS 安装包由 `23.02 MiB` 降至 `17.11 MiB`；实测沙盒安装布局完整、冷启动握手最短 `558.1 ms`（旧 `--onefile` `1616–2294 ms`）、静默卸载零残留且 `projects/` 数据完整保留；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 200、Vitest 30、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-20 · 实机验收驱动修复：官中误判、RPGM 加密标题图与防错配、5 层扫盘、版本号持久化与 Unity AutoTranslator 适配
- `core/library/game_inspector.py` & `server/routes_library.py`：第三方机翻词库（`_AutoGeneratedTranslations.txt`）不再误判为 `official_zh` 锁死工作台，并为老项目增加自动解锁、默认图标升级与空版本号回写自愈。
- `core/library/cover_extractor.py` & `scrape_matcher.py`：重构封面提取顺序让 `.rpgmvp`/`.rpa` 加密标题图优先于 `icon.png`，加入 RPGM 默认图标 SHA-256 识别（标 `cover_is_icon=True`），收紧短标题防错配并补齐 `steam` 源优先级。
- `core/library/identity.py`、`name_parser.py`、`project.py`、`installations.py`、`ScanModal.vue`、`adapters/unity/adapter.py`：前后端扫盘默认深度升至 5 层；修复 `NTRaholic` 驼峰拆分与 `V1.3.1(内层)` 版本截断并持久化二进制版本号；Unity 适配器补齐 ReiPatcher 独立 `AutoTranslator/Translation` 提取、挂载与零残留卸载。
- `core/library/extra_scrapers.py`、`metadata_scraper.py`、`title_translator.py`：新增高频玩家社区公认译名表（解决 `【魔改版】あまえんぼ`→《夏日狂想曲》等）、优化 DLsite 长副标题联想自动回退主标题反查 RJ 号，并接入免 Key 的 `itch.io` 英文独立游戏封面/作者渠道；新增 `tests/test_adapter_unity.py` 及多项回归单测。

### 2026-12-20 · 修复提取句数显示为 0、支持 MTool 原文模板导出并优化冷启动与封面加载
- 对齐 `Project.stats()` 同时透出 `total_lines`/`translated_lines` 与 `total_unique`/`translated`，并在 `desktop/src/api/client.ts` 新增 `getProjectTotalLines`/`getProjectTranslatedLines`，修复 `TabPipeline.vue`、`LibraryQuickDrawer.vue`、`WorkbenchView.vue`、`LibraryView.vue`、`VersionMatchModal.vue`、`ExistingTranslationPanel.vue` 的字段错位及提取完成日志提示；`POST /api/projects/<id>/export-mtool` 透传 `include_empty`/`out_path`，`TabExport.vue` 支持导出未翻译原文待翻模板并显示 `result.out` 与条数。
- 启动与封面优化：`core/library/project.py` 与 `game_inspector.py` 增加带 mtime/size 校验的有界缓存，`server/app.py` 将路由与适配器延迟导入并在绑定端口后后台预热，`build_exe.py` 开启 `--noupx`；前端 `app.ts` 并发拉取首屏数据、`waitForBackendReady` 加速初期轮询，并增加 `canLoadCovers` 防止 Sidecar 未就绪时封面提前裂图。
- 新增 `tests/test_routes_translate.py` 与 `desktop/tests/unit/appShellV2.test.ts` 回归单测；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 195、Vitest 30、Playwright 2、Vue 构建、Cargo 检查）。

### 2026-12-20 · 修复标签栏异常白色原生滚动条、默认直显安装目录存档备份路径并精简更新设置
- 修复 `WorkbenchView.vue` 标签栏因 `overflow-x-auto` + `-mb-px` 触发的 `1px` 纵向溢出原生白色滚动条，并在 `style.css` 补充三主题 `color-scheme` 与全局 `6px` 语义细滚动条及 `.kt-no-scrollbar`。
- `server/settings_store.py` 透出 `default_save_backup_dir`（默认安装目录下 `projects/_saves_vault`），`SettingsView.vue` 直接在输入框显示默认路径并支持自定义与一键「恢复默认」；`UpdateCard.vue` 移除冗余的 GitHub 下载加速前缀输入框；`appShellV2.test.ts` 新增回归单测。

### 2026-12-20 · 生成并替换 KotoDeck 全套品牌应用图标（双层卡组 × 台词角括号 × 琥珀译文星芒）
- 设计并生成 `1024px` 深曜石毛玻璃双层卡组 + 视觉小说对白括号 `「 」` 主图标，导出全尺寸 Windows `.ico` / 高分屏 `.png`（`desktop/src-tauri/icons/`、`assets/icon.ico`、`assets/icon-256.png`）与同款纯矢量 `favicon.svg`（`assets/favicon.svg`、`desktop/public/favicon.svg`）。
- 同步接入 `tauri.conf.json`、`desktop/index.html`、`App.vue` 48px 顶栏品牌入口、`OverlayApp.vue` 悬浮窗标题栏与 `README.md`；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿。

### 2026-12-19 · 发布 v0.10.0 正式版（清理旧版 v0.9.5 正式包并同步全栈版本基线）
- 清理历史旧版 PyWebView 正式 Release 记录（`v0.9.5` 与 `v0.9.5-legacy`，保留 Git Tag 历史归档），将 `core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml` 与 `desktop/src-tauri/Cargo.lock` 6 处版本号及文档基线统一升级至 `0.10.0` 正式版。

### 2026-12-19 · 仓库 Markdown 文档体系梳理、分类归档与架构规范同步
- 分类归档：新建 `docs/archive/` 与 `docs/prototypes/`，将早期立项概念草稿（`BLUEPRINT_INITIAL.md`）、`v0.7.1` 历史审计报告（`COMPETITOR_ANALYSIS_V071.md`）、已完成立项书（`PLAN_ENGINEERING_GOVERNANCE_F.md`、`PLAN_PRODUCT_ENHANCEMENTS_ABC.md`）与历史日志（`PROGRESS_ARCHIVE.md`）统一归入 `docs/archive/` 并添加归档说明头；将 OpenDesign 交互原型归入 `docs/prototypes/kotodeck-ui-v2-prototype.html`。
- 现行规范对齐：精简根目录 `PROGRESS.md`（归档 `2026-12-16 ~ 12-17` 早期流水日志），新增 `docs/README.md` 文档分层索引，同步刷新 `AGENTS.md`、`CLAUDE.md`、`README.md`、`docs/ARCHITECTURE.md`、`docs/UI_DESIGN.md`、`docs/DECISIONS.md`（补充 `ADR-011` UI v2 顶栏一体化决策）与 `docs/COMPATIBILITY_MATRIX.md` 的代码现状与交叉链接。

### 2026-12-19 · 桌面端 UI v2 全面落地（无边框 48px 一体化顶栏、单行工具栏、右侧快启抽屉、单游戏 5 Tab 压平与三套语义主题）
- 应用壳与主题底座：按 `docs/UI_DESIGN.md` 与 OpenDesign `v2.1` 原型移除左侧常驻边栏，重构 `App.vue` + `tauri.conf.json` + `capabilities/default.json` 为无边框 `48px` 一体化顶栏（融合拖拽与最小化/最大化/关闭控制、`Ctrl+K` 全局命令面板 `CommandPaletteModal.vue`、封面隐私模糊 `Ctrl+Shift+H`、统计热力图、局内伴随窗及主题快切）与 `28px` 极细状态底栏；`style.css` 与 `app.ts` 落地 `obsidian` / `warm-ink` / `paper` 三套语义化 Design Tokens，`SettingsView.vue` 新增三主题预设卡片。
- 游戏库与单游戏页瘦身：`LibraryView.vue` 拆出单行工具栏 `LibraryToolbar.vue`（收拢智能合集与多维筛选 Popover）及右侧状态感知快速启动抽屉 `LibraryQuickDrawer.vue`；`WorkbenchView.vue` 取消「详情/工作台」二级模式切换，压平为单行紧凑头 + 5 个一级标签（自带官中游戏自动裁剪为 2 个极简标签），校对工作台支持与右侧「人设·术语·规则」抽屉同屏联动。
- 新增 `desktop/tests/unit/appShellV2.test.ts`（2 项），修复 `desktop/vite.config.ts` 忽略 `src-tauri/` 防止 `tauri dev` 编译触发 `EBUSY` 监听退出，并同步更新交互原型；`.\scripts\check.ps1 -Full -SkipNpmCi` 全绿（Python 193、Vitest 26、Playwright 2、文件规模 204、架构边界 130、`vue-tsc` + `vite build`、`cargo check --locked`），且已在本机 125% DPI (`120 DPI`) 实机拉起 Tauri v2 桌面进程验证无边框 `48px` 一体化顶栏、边框缩放与最大化/还原状态切换正常。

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

### 2026-12-25 · v0.20.11 修复优先级续接（代码与自动化验收完成，未发布）
- 修复健康检查与翻译路由的工作区结构损坏；新增 15 个仓库外真实样本只读引擎识别回归，并补接库排序、引擎分级徽章、热键与设置反馈等界面。
- 补齐 P0/P1/P2/P3 自动化回归：词典撤销保留锁定项并需要确认、单次截屏 OCR 请求与持久错误提示、按引擎能力收口导入/流水线/导出入口、体检不适用状态、统计与状态刷新、集合/热键/WebDAV/退出与伴随窗接线。
- 验证：`GIT_CONFIG_NOSYSTEM=1` 隔离环境下 `scripts/check.ps1 -Full -SkipNpmCi` 全绿，Python 314 项、Vitest、Playwright、Vue 构建与 `cargo check --locked` 均通过。
- 备注：仅完成自动化验收，单次截屏 OCR、撤销锁定保留和不支持引擎按钮仍需按测试报告进行 P0 真机操作验收；版本未升级，未提交或推送。
