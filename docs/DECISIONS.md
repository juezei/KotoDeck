# DECISIONS.md — KotoDeck 架构决策记录（ADR）

> 记录项目演进中的关键技术取舍及背后的原因，防止后续迭代或 AI 协作时无意推翻历史防坑设计。

---

## ADR-001：保留 Python 后端，仅用 Tauri 2 + Vue 3 重写桌面端
- **日期**：2026-12-15
- **状态**：已采纳
- **背景**：
  - 现有 `core/`、`adapters/` 与 `tests/` 已沉淀完整的四引擎适配、双轨翻译、存档同步与 OCR 能力，深度依赖 Python 生态。
  - 现有前端 `web/app.js` 已膨胀至 110KB，原生 JS 在多视图复杂交互与 AI 辅助开发下维护成本急剧上升。
- **决策**：
  - 100% 保留 Python 后端，仅做结构拆分与路由瘦身。
  - 新建 `desktop/` 目录，采用 **Tauri v2 (Rust 薄壳) + Vue 3 + TypeScript + Tailwind CSS** 重写界面。
  - Rust 侧严格限制为桌面壳能力（窗口、托盘、热键、Sidecar 生命周期），不承担任何核心业务逻辑。
- **影响**：最大化复用现有业务与回归测试资产，同时获得现代前端组件化能力与轻量化桌面体验。

---

## ADR-002：直接废弃并移除旧前端，不维护双端并行
- **日期**：2026-12-15
- **状态**：已采纳
- **背景**：项目尚处早期个人演进阶段，同时维护旧版 `web/`（原生 JS + PyWebView）和新版 `desktop/`（Tauri 2 + Vue 3）会分散精力，且旧版 110KB `app.js` 留在仓库里容易污染 AI 检索上下文。
- **决策**：
  - 先对现有代码打 Git Tag `v0.9.5-legacy` 完整留档（随时可回查旧交互逻辑）。
  - 在工作区直接删除 `web/`（保留图标资源）、`start_desktop.py` 与 `启动NextTrans.bat`，`server/` 彻底转为纯 API 服务，全量投入 `desktop/`。

---

## ADR-003：坚持全引擎非侵入式挂载与统一词库资产
- **日期**：2026-12-15
- **状态**：已采纳（延续 v0.9.x 核心设计）
- **背景**：直接解包修改并重封游戏原始资源（尤其是 Unity AssetBundles / IL2CPP）极易导致游戏崩溃、校验失败或版本更新后译文丢失。
- **决策**：
  - Ren'Py / RPG Maker / Tyrano / Unity 均坚持“静态结构化提取 + SQLite 双层词库 + 运行期非侵入式挂载”双轨策略。
  - 统一兼容 `.ntpack` 与 MTool 的 `ManualTransFile.json` 格式，确保 `unmount` 零残留还原。

---

## ADR-004：引入单文件体积熔断与模块化测试纪律
- **日期**：2026-12-15
- **状态**：已采纳
- **背景**：`web/app.js`（110KB）与 `server/app.py`（50KB）体量过大已影响 AI 上下文命中率与修改安全性；历史测试按版本号命名（`test_v081_*` 等）不利于按模块定位回归用例。
- **决策**：
  - 设定单文件 400~500 行熔断线，超限先拆分再加功能；重构与新功能必须分 Commit 进行。
  - 新增测试按功能模块命名，老版本测试逐步归档至 `tests/regression/`。

---

## ADR-005：Runtime 安全边界、统一任务契约与 SQLite 按需查询（专项 A）
- **日期**：2026-12-16
- **状态**：已采纳
- **背景**：
  - 原 `/api/runtime/*` 对所有来源返回 `CORS: *` 且回环免 Token，存在外部网页通过本机回环跨站读取词库或消耗 LLM 额度的风险。
  - 任务中心存在前后端契约不一致（后端取消终态为 `stopped` 导致 SSE 不关闭、前端按数字读取对象型 `progress`）。
  - `CacheStore` 虽然使用 SQLite WAL，但 `runtime_translator` 与 `Project.stats()` 仍频繁全表 `load_dict()`；且翻译并发 worker 异常被静默吞掉。
- **决策**：
  - **Runtime 权限隔离**：强制拦截外部 `http(s)://` 网页 Origin（返回 403 且不发 CORS 头），仅放行本地可信源与游戏引擎运行环境（无 Origin / `null` / `file://` / `chrome-extension://`）；为每个游戏分配独立 `runtime_token` 阻止跨游戏越权。
  - **统一任务协议与互斥**：取消终态统一为 `cancelled`，SSE 在终态退出并显式关闭连接；所有后台任务规范化 `progress.percent (0~100)`，同项目同类型任务启用 `exclusive=True` 防重入（冲突返回 409）。
  - **SQLite 索引按需查询**：`CacheStore` 提供 `get()` / `get_many()` / `count_entries()` / `count_existing()`，运行期翻译与项目列表统计不再全表加载。
  - **翻译异常可观测**：并发 worker 异常写入日志并汇总 `worker_errors` 与 `partial_failure`，不再静默丢弃。

---

## ADR-006：游戏库向“作品 + 多版本安装 + 本地名称库”平滑演进（专项 B 一期 & 二期）
- **日期**：2026-12-16
- **状态**：已采纳（一期与二期全部落地）
- **背景**：同款游戏不同版本目录（如 `ScarletLaw-standard-0.4.2-pc`、`ScarletLaw-0.4.1-pc`、`【PC】Scarlet Law`）在原模型下只能覆盖迁址，无法在同一作品下共存，且缺少中文译名/原名/别名体系与多源元数据自动补全。
- **决策**：
  - **一期**：在现有 `meta.json` 上平滑扩展 `title_zh`、`original_title`、`developer`、`aliases`、`rj_code` 与 `installations[]` 多版本列表，当前激活版本同步映射至顶层 `game_dir`/`exe_path`，100% 兼容现有词库与存档目录；新增 `core/library/name_parser.py` 负责多段目录名清洗与版本/渠道/平台/RJ 号提取。
  - **二期**：新增轻量本地 SQLite 名称库 `core/library/catalog.py`（`<PROJECTS_DIR>/_catalog/game_catalog.db`）沉淀作品/别名/外部 ID 映射，并接入 `identity.py` 实现跨中英文名/别名桥接识别；新增零重依赖多源刮削器 `core/library/metadata_scraper.py`（DLsite / Bangumi / VNDB）与安全封面下载器，用户在工作台一键应用元数据后自动反哺本地库，越用越准。

---

## ADR-007：翻译质量量化评分、三层规则可视化与 CI 静态门禁（专项 C 一期）
- **日期**：2026-12-16
- **状态**：已采纳
- **背景**：单纯展示「已翻译 90%」无法体现译文可用性，且后端已有的 `rules.py` 三层规则缺少前端入口，CI 也缺少 Python 静态检查与 Rust 编译验证。
- **决策**：
  - 在 `core/translation/qa.py` 中补充固定术语一致性检测（`term_mismatch`）与加权扣分模型（占位符损坏 > 拒答/重复/错位 > 残留外文 > 人名/术语不一致），产出 0~100 综合质量分与 S/A/B/C/D 评级，并在词典页顶部以 `QaScoreCard.vue` 呈现。
  - 在人设与术语页下方独立挂接 `RulesPanel.vue`，可视化维护 DNT 禁翻词典与译前/译后正则替换规则，直连现有 `/api/projects/<id>/rules` 接口。
  - 在 `.github/workflows/ci.yml` 加入 `ruff check --select E9,F63,F7,F82` 与 `cargo check`，守住后端高危语法与 Rust 壳编译底线。

---

## ADR-008：上下文场景校对器与双层缓存直连（专项 C 二期）
- **日期**：2026-12-16
- **状态**：已采纳
- **背景**：全量词典按去重原文平铺，校对时缺少前后句语境与角色归属，且无法针对“同一短句在不同场景下译法不同”直接操作底层的 `context_entries` 覆盖层。
- **决策**：
  - 后端按需提供 `/scenes`（场景导航目录）与 `/scene-entries`（单场景顺序上下文），直接基于 `compute_context_hash` 关联全局词库与上下文覆盖层，不增加冗余存储表。
  - 前端在词典页提供「全量词典 / 场景上下文」双视图切换，独立封装 `SceneProofreader.vue` 支持保存全局译文、保存仅当前语境生效的上下文覆盖层及一键撤销恢复。

---

## ADR-009：Tauri 独立半透明悬浮窗与全局热键截屏 OCR（专项 D）
- **日期**：2026-12-16
- **状态**：已采纳
- **背景**：面对未知引擎、加密游戏或运行期未捕获 UI 文本，以及边玩边修译文的场景，切回主窗口打断感强；需要原生置顶半透明悬浮窗与全局快捷键一键框选翻译。
- **决策**：
  - 在 Tauri 2 Rust 侧接入 `tauri-plugin-global-shortcut` 并暴露 `toggle_overlay` / `show_overlay` / `hide_overlay` / `register_ocr_hotkey` 四个原生命令；启动默认绑定 `Alt+Q`，支持在设置页热更新并在系统托盘右键菜单与主窗口底栏提供快捷入口。
  - 在 `tauri.conf.json` 定义独立隐藏窗口 `overlay`（`url: "index.html?mode=overlay"`、无边框、透明背景、始终置顶、跳过任务栏），前端 `main.ts` 按 URL 参数分流挂载 `OverlayApp.vue`，零额外构建入口与 npm 依赖。
  - 悬浮窗内置「截屏 OCR 即译」（截屏前自动隐藏防遮挡、完成后自动唤回，支持一键复制与写入词库锁定）与「局内实时修译（最近 20 句自动轮询、点击即改并热推送、AI 单句重翻）」。

---

## ADR-010：批量元数据刮削与游玩时长数据看板（专项 E）
- **日期**：2026-12-16
- **状态**：已采纳
- **背景**：批量扫盘入库后逐个手动补全译名与封面效率低，同时启动器缺乏游玩时长排行与年度游玩趋势可视化。
- **决策**：
  - 在 `core/library/analytics.py` 聚合每日游玩时长记录（`meta.play_daily` 保留近 400 天，兼容旧项目 `last_played_at` 兜底）、游玩时长排行榜、状态/引擎分布与年度 53 周热力图，并在 `process_manager.py` 游戏退出时自动入账。
  - 新增 `batch_scrape_projects()` 按「仅补全缺失字段，绝不覆盖人工译名与已有封面」原则并发/顺序调用本地名称库与 DLsite/Bangumi/VNDB，接入统一后台任务与 SSE 实时进度（独立路由 `server/routes_library.py` 避免 `routes_projects.py` 超 500 行）。
  - 前端在游戏库顶部与全局顶栏提供「游玩统计热力图」（`LibraryStatsModal.vue`）与「批量刮削」（`BatchScrapeModal.vue`）两个独立弹窗组件。

---

## ADR-011：桌面端 UI v2 转向无边框 `48px` 一体化单顶栏与单游戏页 5 Tab 压平
- **日期**：2026-12-19
- **状态**：部分被 ADR-013 取代；官中裁剪为极简标签的历史规则已失效，无边框顶栏、5 Tab 与主题设计继续有效。
- **背景**：
  - KotoDeck 全站仅有 4 个固定一级入口（游戏库 / 存档 / 任务中心 / 设置），旧版 `208px` 左侧宽边栏下半部 75% 空间闲置，同时严重挤压了「游戏封面墙 + 右侧快速启动抽屉」的列数以及「词典双语校对大表 + 右侧人设/术语抽屉」的水平宽度。
  - 旧版单游戏页先切「游戏详情 / 翻译工作台」大模式、再切子 Tab 的两层嵌套增加了点击深度，且把「词典校对」与「人设/术语规则」割裂在两个互斥页签中无法同屏对照。
- **决策**：
  - **无边框 `48px` 一体化顶栏**：Tauri v2 主窗口启用 `decorations: false`，将窗口拖拽区、最小化/最大化/关闭按钮、4 个一级入口、单游戏面包屑、`Ctrl+K` 全局命令面板与封面隐私模糊（`Ctrl+Shift+H`）合并进唯一一条 `48px` 顶栏，彻底移除左侧栏并省去 Windows 原生 `32px` 标题栏。
  - **单屏最多 1 条工具栏 + 右侧快启抽屉**：游戏库筛选、合集、画幅切换与低频批量入口全部收进单行 `LibraryToolbar.vue` Popover，单击卡片在右侧 `LibraryQuickDrawer.vue` 完成一键开玩、原版启动与非侵入挂载切换。
  - **压平单游戏页 + 同屏参考抽屉**：取消二级模式切换，压平为单行紧凑头 + 5 个一级标签，校对工作台右侧常驻可折叠「人设 · 术语 · 条件规则」同屏抽屉。历史上的 `official_zh` 裁剪规则已由 ADR-013 取代，全部游戏的工作台入口常开。
  - **三套语义化 Design Tokens**：在 `style.css` 统一落地深曜石 `obsidian`、暖墨炭 `warm-ink`（长文护眼校对）与暖纸白 `paper` 三套主题变量。

---

## ADR-012：混合演进——WinRT 离线 OCR 与 Win32 截屏框选下沉 Rust 原生层（方案 B）
- **日期**：2026-12-23
- **状态**：已采纳
- **背景**：
  - Python 后端 3.6 万行代码承担 10 种引擎适配、四层作品归并、多源刮削、翻译调度与 301 项单测；10 万词库翻页实测 `9.87 ms`，主要耗时在 LLM / 刮削网络 I/O 与 Ren'Py Pickle v5 / UnityPy 生态解析，全量用 Rust 重构 ROI 极低。
  - 真正拖慢局内体验与增加打包负担的只有两处系统级热路径：1）`core/ocr/recognition.py` 每次识别拉起 PowerShell 子进程调用 WinRT OCR；2）`core/ocr/screen_ocr.py` 仅为全屏框选遮罩将 `tkinter` 打进 PyInstaller Sidecar。
- **决策**：
  - 保留 Python 后端主业务与全部引擎适配器；仅在 `desktop/src-tauri/src/` 新增 `win_ocr.rs`（进程内 WinRT `OcrEngine`）、`screen_capture.rs`（Per-Monitor V2 DPI 感知 GDI 截屏 + 快速 PNG 编码）、`screen_picker.rs`（双缓冲 Win32 原生暗化框选遮罩）与 `native_bridge.rs`（绑定 `Ipv4Addr::LOCALHOST:0` + 随机 24 字节 `X-Koto-Native-Token` 的回环桥接服务）。
  - Release 模式通过 `KOTODECK_NATIVE_PORT` / `KOTODECK_NATIVE_TOKEN` 环境变量直传 Sidecar；Debug 模式由前端经已鉴权的 `POST /api/ocr/native-bridge` 同步。
  - Python 侧新增 `core/ocr/native_bridge.py`（使用 `http.client.HTTPConnection` 免疫系统全局代理），优先走原生桥接，纯 CLI 或单测环境下无缝回退原兼容路径；`build_exe.py` 与 `kotodeck-server.spec` 移除 `tkinter` 隐式打包并显式排除 `tkinter` / `_tkinter`。
  - Rust 侧依然严禁承担网页爬虫、游戏解包、LLM 调用或翻译业务逻辑。

---

## ADR-013：中文有无、来源标签、统一词库与独立抓取率口径
- **日期**：2027-01-01
- **状态**：已采纳；取代 ADR-011 中按官中来源裁剪功能入口的规则，其他布局决策继续有效。
- **背景**：历史文档混用「官中 / 精翻 / MTool」质量判断、中文存在性与入口限制，导致已有中文的游戏无法采用同一套查漏、校对及全量处理流程；提取结果也不能作为自身抓取率的分母。
- **决策**：
  - 中文存在性只分「有中文 / 无中文」。官方、人工精翻、MTool 等来源保留为证据和标签，不决定功能权限、工作台可见性或默认流程分支。待核表示证据不足，不是新增的来源等级。
  - 全部游戏的工作台入口常开。有中文默认对照现有译文查漏，也允许用户选择全量；无中文从原文提取开始。来源不自动排除游戏或强制切换极简界面。
  - MTool 导入后合并到统一词库，与其他来源采用相同的匹配、校对、锁定保护和导出规则，支持双向转化；保留来源记录不等于维护两套词库或两套行为。
  - 抓取率分母必须由独立读取器针对列明资源建集，记录原文、位置与指纹，再与后端提取结果比较；不能用后端产物反推分母，不能把无分母或读取失败计为成功。
  - Zixuan's Defeat Chess、清掃員伝説、清掃員伝説EX、Sickly Days and Summer Traces、Self Defense Dojo 共 5 款受保护或缺可读独立资源的样本保留「待核」；Mad Father 另因原文分母未核实待核。现行静态汇总见 [12-全库抓取率](../测试/官中对照试验/12-v0.20.42-全库抓取率.json)，不等同于真机全文验收。
  - **译名分档继续有效**：官方译名、社区公认译名、机器拟译的来源证据、确认与采用规则不受中文有无口径调整影响；不得自动把机器拟译提升为公认译名。
- **影响**：现行说明以本 ADR、README 与 UI_DESIGN 为准；母本和旧评估保留原文并标记历史范围。真机升级、真实游戏库实测与验收由 Muse 承担，本次文档整理不补造实测结论。
