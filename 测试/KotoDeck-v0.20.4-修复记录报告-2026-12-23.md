# KotoDeck v0.20.4 问题修复与验证记录报告（2026-12-23）

> **说明**：本报告为 v0.20.3 → v0.20.4 迭代的专项修复记录与实测台账，**不修改既有测试报告中的任何测试结论与判定**，仅逐项记录本轮 P0 / P1 / P2 修复明细、验证方式（自动化单测 + 本机 `D:\Mygame` 42 款真实商业/同人游戏只读实测）、残余待真机项及明确延后/不修项说明。
> - **基线起点**：`v0.20.3`（`9b97f70`）
> - **目标发布版本**：`v0.20.4`（因远端已存在旧 `v0.20.3` 标签，本次升级为 `v0.20.4` 以触发 `v0.20.3 → v0.20.4` NSIS 升级门禁）
> - **本机真实游戏样本库**：`D:\Mygame`（42 款实装游戏：`renpy: 6`、`godot: 2`、`unity: 15`、`tyrano: 2`、`rpgmaker: 14`、`wolf: 1`、`generic/Unreal: 2`；另含 `Cheat Engine 7.5` 非游戏工具干扰目录）

---

## 一、全量自动化验证与构建结果汇总

| 验证项 | 执行命令 | 实测结果 |
|---|---|---|
| **Python 静态门禁 + 全量单测** | `.\scripts\check.ps1` | **277/277 通过**（0 失败 / 0 报错 / 0 `ResourceWarning`；Ruff 0 报错；254 文件体积检查 0 超 500 行；163 文件架构 AST 检查 0 违例；JS loader 语法与 `compileall` 通过；F12 模拟安装/升级/卸载与 Sidecar `0.20.4` 验收通过） |
| **前端单元测试（Vitest）** | `npx vitest run tests/unit` | **23 文件 55/55 通过**（0 失败） |
| **前端类型检查与生产构建** | `npm run build`（`vue-tsc --noEmit && vite build`） | **通过**（`kotodeck-desktop@0.20.4`，1728 模块，0 TypeScript / Vite 报错） |
| **浏览器端到端测试（Playwright E2E）** | `npx playwright test --reporter=list` | **2/2 通过** |
| **Tauri v2 Rust 原生壳编译检查** | `cargo check --locked` | **通过**（`kotodeck-desktop v0.20.4`） |
| **本机 42 款真实游戏只读扫盘与抽样提取** | `D:\Mygame`（只读零写入，产物落临时目录） | **42/42 识别准确**，`Cheat Engine 7.5` 命中 0；父目录污染 0；跨游戏指纹碰撞 0；抽样提取与 0 句细化原因全部达标 |

---

## 二、P0 问题修复记录

### 问题 52：OCR 失败静默留白、`logs/kotodeck.log` 持续 0 字节且无故障记录
- **状态**：`[部分修复 · 2026-12-23]`（代码、单测与日志落盘闭环完成；Windows 真实游戏全屏/前台窗口遮罩交互待打包版真机复测）
- **关联提交**：`7b45c7a`
- **修改文件**：
  - `core/ocr/live_ocr.py`、`core/ocr/recognition.py`、`core/ocr/screen_ocr.py`
  - `core/runtime/runtime_translator.py`
  - `server/app.py`、`server/routes_live_ocr.py`、`server/routes_ocr.py`
  - `desktop/src/OverlayApp.vue`、`desktop/src/components/LiveOcrOverlayPanel.vue`、`desktop/src/api/liveOcr.ts`、`desktop/src/api/overlay.ts`
  - `tests/test_d2_live_ocr.py`、`desktop/tests/unit/liveOcrOverlay.test.ts`
- **修复方式**：
  1. 将所有 OCR、运行期翻译及 OCR 路由模块日志器统一归入 `kotodeck.*` 命名空间，并在 `server/app.py` 预热阶段写入启动记录，根治 `logs/kotodeck.log` 持续 0 字节无记录问题。
  2. 新增 `capture_screen_region_detailed()` 严格区分用户主动取消、框选区域过小与抓屏失败，并校验失效 `project_id`。
  3. `recognition.py` 支持 `-PreferredLang` 并透出 `lang`/`available_langs`；`screen_ocr.py`、`live_ocr.py` 与 `runtime_translator.py` 分因返回 `ocr_empty` / `ocr_failed` / `no_api_key` / `translate_failed` 中文提示，避免静默吞错。
  4. `OverlayApp.vue` 与 `LiveOcrOverlayPanel.vue` 持久展示分因中文提示条，不再一闪而过或空白。
- **验证方式**：
  - Python 单测 `tests/test_d2_live_ocr.py`、前端 Vitest `desktop/tests/unit/liveOcrOverlay.test.ts` 全绿。
- **残留说明**：真实 Windows 桌面打包环境下，全屏/无边框游戏窗口叠加框选遮罩与真实 WinOCR 语言包链路需在安装 `v0.20.4` 后实机点验。

---

### 问题 58：Ren'Py 7（Python 2.7，如 *Butterfly Soup*）挂载后启动崩溃
- **状态**：`[部分修复 · 2026-12-23]`（Python 2/3 双兼容挂载器、静态 AST 预检与沙盒执行已全绿；本机游戏库不含 *Butterfly Soup* 等 Ren'Py 7 样本，真实 Ren'Py 7 运行时启动待实机复测）
- **关联提交**：`1fbe2b7`、本轮 `v0.20.4`（补充 `_NT_FLUSH_LOCK` 修复异步落盘竞态）
- **修改文件**：
  - `adapters/renpy/loader_template.rpy`、`adapters/renpy/compat.py`、`adapters/renpy/adapter.py`
  - `desktop/src/api/projectMetadata.ts`
  - `tests/test_adapter_renpy_compat.py`、`desktop/tests/unit/taskReport.test.ts`
- **修复方式**：
  1. 重写 `adapters/renpy/loader_template.rpy` 为 Python 2.7 / Python 3 双兼容：移除全部 f-string（改用 `%` 格式化 + URL 编码），兼容 `urllib2`（移除 `method=` 与 `with urlopen`）、`basestring`/`u"..."`、`threading.Thread.daemon`、`io.open`、无 `os.replace` 原子替换兜底及旧版无 `gui` 对象保护，并增加 `_NT_FLUSH_LOCK` 防异步写盘竞态。
  2. 新增 `adapters/renpy/compat.py`：`inspect_renpy_runtime()` 探测 Ren'Py 版本与 Python 2/3 运行时；`validate_renpy_loader_code()` 通过 AST 静态拦截 Py3 专属语法与 API。
  3. `RenPyAdapter.install_hook()` 写入前先过兼容预检（不通过零写入报错），成功后自动清理残留旧 `00_nexttrans_loader.rpyc` 并通过 `compat_warning` 透传前端提示。
- **验证方式**：
  - 单测：`tests/test_adapter_renpy_compat.py`（4 项用例，含 Py2 语法拦截、隔离命名空间执行两个 `init python` 块、F8 原文切换与无 `os.replace` 兜底写盘）与 `desktop/tests/unit/taskReport.test.ts` 全绿。
  - 真实样本实测：`D:\Mygame` 实装 6 款 Ren'Py 真实游戏（`ScarletLaw-pc` 8.4.0/Py3、`MY PLACE IS CURSED` 8.3.7/Py3、`【PC】Agent 17` 8.5.2/Py3、`【PC】Goddesses' Whim` 8.3.4/Py3 等）运行时探测全部准确。
- **残留说明**：本机 `D:\Mygame` 仅有 Ren'Py 8（Py3）真实游戏，*Butterfly Soup* 等 Ren'Py 7（Py2.7）真实运行启动需在外部测试机复测。

---

### 问题 60：不同名游戏错误自动归并（如 *Wordless Christmas Eve* 与 *The Sky Above* 串合并）
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：`227cbf2`
- **修改文件**：
  - `core/library/fingerprints.py`、`core/library/merge_guard.py`、`core/library/identity.py`
  - `server/routes_library.py`
  - `desktop/src/api/libraryOrg.ts`、`desktop/src/api/projects.ts`、`desktop/src/components/ScanModal.vue`
  - `tests/test_identity_merge_guard.py`、`desktop/tests/unit/scanModal.test.ts`
- **修复方式**：
  1. `fingerprints.py` 新增 `_GENERIC_HARD_FP_TOKENS` 过滤 Tyrano / Ren'Py / RPG Maker / Unity 默认工程模板占位标识；Tyrano 内容采样跳过 `system/`、`macro.ks`/`make.ks`/`config.ks`/`builder.ks` 与 `[iscript]...[endscript]` JS 代码块；`content_similarity()` 要求至少 3 句重合。
  2. 新增 `core/library/merge_guard.py` 实现 `compute_title_path_similarity()` 与 `finalize_match()`：L1 硬指纹与 L2 内容相似度命中时必须同时满足 `title_similarity >= 0.55` 且 `confidence >= 0.85` 才允许自动归并，并拦截数字续作号冲突；不同名游戏严禁自动归并，下调置信度并强制标为 `needs_confirm=True`。
  3. `/api/library/batch-open` 拦截低置信/不同名归并项并返回 `pending_confirmations`；`ScanModal.vue` 内嵌「待确认归并队列」（每条默认选中「单独入库（推荐）」），支持逐项切换「归入该作品」后再入库。
- **验证方式**：
  - 单测：`tests/test_identity_merge_guard.py` 与 `desktop/tests/unit/scanModal.test.ts` 全绿。
  - 真实样本实测：对 `D:\Mygame` 全部 42 款真实游戏扫盘检验，非目录硬指纹仅归组真正的同名多版本 `Scarlet Law`（`ScarletLaw-0.4.1-pc` 与 `【PC】Scarlet Law`），42 款不同作品间零错误碰撞。

---

## 三、P1 问题修复记录

### 问题 59：Tyrano Electron 挂载后点「开始游戏」静默失败且状态假报「在玩」
- **状态**：`[部分修复 · 2026-12-23]`（启动探活、环境净化、日志落盘、422 报错与全站「打开日志」入口已全绿；真实 Tyrano Electron 样本 *The Sky Above* 挂载拉起需在外部测试机复测）
- **关联提交**：`e3c8824`
- **修改文件**：
  - `core/runtime/process_manager.py`、`core/runtime/launch_service.py`
  - `adapters/tyrano/adapter.py`、`core/library/import_hygiene.py`
  - `server/routes_projects.py`、`server/routes_system.py`
  - `desktop/src/api/launchHelper.ts`、`desktop/src/api/projects.ts`、`desktop/src/stores/app.ts`、`desktop/src/stores/toast.ts`、`desktop/src/components/ToastHost.vue`
  - `desktop/src/components/LibraryQuickDrawer.vue`、`ProjectLaunchOptionsSection.vue`、`ProjectVersionsSection.vue`、`desktop/src/views/LibraryView.vue`、`WorkbenchView.vue`、`detail/DetailHeroBanner.vue`、`workbench/ExistingTranslationPanel.vue`
  - `tests/test_c3_library_and_launch.py`、`desktop/tests/unit/launchFailure.test.ts`
- **修复方式**：
  1. 重写 `process_manager.py`：剥离 `ELECTRON_RUN_AS_NODE`、`NODE_OPTIONS`、`_MEIPASS*` 等 Sidecar/PyInstaller 遗留环境变量；将子进程 `stdout/stderr` 落盘至 `logs/launch_<project_id>.log`；新增 1.2s 启动探活（Windows 通过 `CreateToolhelp32Snapshot` 区分正常启动器子进程与真正秒退），秒退/非 0 退出立即抛出 `GameLaunchError`；5 秒内异步崩溃自动写入 `recent_failures` 并将刚由 `unplayed` 推进的 `play_status` 回滚为 `unplayed`。
  2. `launch_service.py` 改为探活通过后才将 `unplayed` 推进为 `playing`，若本次自动挂载后启动失败则自动卸载回滚挂载。
  3. `adapters/tyrano/adapter.py` 缺失 `index.html` 时明确报中文错且 `</body>`/`</head>` 大小写无关匹配；`import_hygiene.py` 排除 `chrome_crashpad`、`squirrel`、`update.exe`、`elevate` 等 Electron 辅助进程。
  4. `routes_projects.py` 对 `GameLaunchError` 返回 HTTP `422`（携带 `exit_code`/`log_path`/`stderr`/`project`）；`routes_system.py` 新增 `POST /api/diagnostics/open-logs`（支持在资源管理器直接定位选中日志文件）与 `/api/games/running` 透传 `recent_failures`；全站 7 处启动入口统一接入错误提示 + 一键「打开日志」按钮。
- **验证方式**：
  - Python 单测 `tests/test_c3_library_and_launch.py`、前端 Vitest `desktop/tests/unit/launchFailure.test.ts` 全绿。
- **残留说明**：本机 `D:\Mygame` 的 Tyrano 样本为 `HOME`（Electron `app.asar` 封包，按安全策略拒绝改写封包），*The Sky Above* 散文件 Electron 挂载启动需在外部测试机实机点验。

---

### 问题 62：引擎误判无逃生口（被判为 `generic` 后卡死无法修正或扫描文本）
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：`a542246`
- **修改文件**：
  - `adapters/rpgmaker/adapter.py`、`adapters/generic/text_scanner.py`、`adapters/generic/adapter.py`
  - `core/library/installations.py`、`server/routes_projects.py`
  - `desktop/src/api/projectMetadata.ts`、`desktop/src/views/detail/DetailHeroBanner.vue`、`DetailOverviewTab.vue`、`desktop/src/views/workbench/PipelineStepsGrid.vue`、`TabPipeline.vue`
  - `tests/test_adapter_generic_and_redetect.py`、`desktop/tests/unit/engineOverride.test.ts`
- **修复方式**：
  1. `adapters/rpgmaker/adapter.py` 支持 `game/` 子目录及无 `js/` 的散文件 MZ 布局（`data/System.json` + `MapInfos.json`/`Actors.json`/`CommonEvents.json`）。
  2. 新增 `adapters/generic/text_scanner.py` 并接入 `GenericAdapter.extract()` / `export_mtool()`：`generic` 模式不再直接拒绝提取，可只读扫描 JSON（含 RPGM `code 401/405/102` 兜底）、`.po`、`.csv`/`.tsv`、`.ini`/`.yaml`/`.xml` 与文本子目录 `.txt`（过滤根 `README`/`notes`/`package.json` 及资源路径），0 句时给出中文重识/切换引擎/OCR 引导。
  3. `installations.py` 新增 `set_engine()`（同步当前激活版本 `installations[]`、硬指纹与内容签名）与 `redetect_engine()`；`routes_projects.py` 新增 `POST /api/projects/<id>/redetect-engine`。
  4. 详情页 Hero 栏、作品资料区及翻译流水线 STEP 1 全部提供手动切换引擎下拉框与「重新识别 / 重识」按钮。
- **验证方式**：
  - 单测：`tests/test_adapter_generic_and_redetect.py`（3 项）与 `desktop/tests/unit/engineOverride.test.ts`（2 项）全绿。

---

### 问题 61：刮削错名（将中文父目录名如「KotoDeck测试」当作品名，低置信结果直接覆写）
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：`befc6bb`
- **修改文件**：
  - `core/library/chinese_detector.py`、`core/library/game_inspector.py`、`core/library/import_hygiene.py`
  - `core/library/scrape_matcher.py`、`core/library/batch_scrape.py`、`core/library/analytics.py`、`core/library/title_translator.py`
  - `server/routes_library.py`
  - `desktop/src/api/libraryOrg.ts`、`desktop/src/components/BatchScrapeModal.vue`、`desktop/src/components/BatchScrapePreviewPanel.vue`
  - `tests/test_c1_batch_scrape_matching.py`、`desktop/tests/unit/batchScrapeQueue.test.ts`
- **修复方式**：
  1. `chinese_detector.py` 新增 `is_container_or_noise_dir_name()`、`_is_multi_game_parent()` 与 `is_polluted_dir_title()`，收紧 `extract_local_chinese_title()` 与 `detect_bundled_chinese()` 仅在当前目录为结构子目录且父目录非多游戏/容器目录时才回溯一层，彻底阻断父目录名污染。
  2. `routes_library.py`（`/api/library/auto-fill-covers`）与 `title_translator.py` 自动清洗历史上已被「Koto Deck测试」等容器/父目录名污染的 `title_zh`。
  3. `scrape_matcher.py` 设定 `AUTO_SCRAPE_MIN_SCORE = 80`，无 RJ 号且最高分 `< 80` 的匹配不再自动写入（宁可留空），统一转入 `needs_confirm`；`title_translator.py` 与 `analytics.py` 透出 `needs_confirm_items`。
  4. `BatchScrapeModal.vue` 与 `BatchScrapePreviewPanel.vue` 承接一键补全中文名与批量刮削产生的待确认队列，默认选中「跳过此游戏，保留原名留空（推荐）」，并提供筛选标签与「待确认全跳过 / 待确认全采首项」批量操作。
- **验证方式**：
  - 单测：`tests/test_c1_batch_scrape_matching.py`（模拟 5 款英文游戏位于 `KotoDeck测试/` 下零污染、历史污染自动清洗、低置信进待确认队列）与 `desktop/tests/unit/batchScrapeQueue.test.ts` 全绿。
  - 真实样本实测：遍历 `D:\Mygame` 42 款真实游戏（位于 `ending/`、`playing/`、`engingupdate/` 父目录下），本地中文名提取污染数为 **0**。

---

### 问题 56 & 问题 57：吉里吉里 XP3 内嵌 `.exe`（如 *True Remembrance*）与 NScripter（如 *May Sky* 的 `0.txt + arc.nsa`）扫盘漏扫且无中文说明
- **状态**：`[部分修复 · 2026-12-23]`（扫盘识别、专用引擎标签、中文「暂不支持提取，建议 OCR」说明及 `ManualTransFile*.json` 桥接已全绿；本机游戏库不含 *True Remembrance* 与 *May Sky*，真实样本扫盘待外部测试机复测；两引擎的深度静态解包与运行期挂载属于 D3 新引擎评估范围，当前版本按设计提示走局内 OCR）
- **关联提交**：`f1a4cd2`
- **修改文件**：
  - `core/library/archive_probes.py`
  - `adapters/kirikiri/__init__.py`、`adapters/kirikiri/adapter.py`
  - `adapters/nscripter/__init__.py`、`adapters/nscripter/adapter.py`
  - `adapters/__init__.py`、`core/library/import_hygiene.py`
  - `desktop/src/api/projectMetadata.ts`、`desktop/src/components/LibraryToolbar.vue`、`desktop/src/components/ScanModal.vue`
  - `tests/test_adapter_kirikiri_and_nscripter.py`、`desktop/tests/unit/taskReport.test.ts`
- **修复方式**：
  1. 新增 `core/library/archive_probes.py`：解析 Windows PE 节表计算 overlay 起点并只读探测 11 字节 XP3 魔数（`XP3\r\n \n\x1a\x8b\x67\x01`），精准命中内嵌 XP3 的 `.exe`、外置 `.xp3` 及吉里吉里特征 DLL；同时探测 NScripter 的 `nscript.dat`/`nscr_sec.dat`/`pscript.dat`、`0.txt + arc.nsa/.sar` 及 `*define/*start` 脚本特征，排除普通 `0.txt` 工具目录。
  2. 新增 `KirikiriAdapter` 与 `NScripterAdapter` 注册至引擎表：提取时给出明确中文说明（含检测到的封包/脚本名与局内 OCR 引导），若存在外部导出的 `ManualTransFile*.json` 可自动桥接；挂载返回 `skipped=True` 及中文说明。
  3. 前端补齐引擎筛选、不可挂载中文说明与扫盘列表「暂不支持提取（可用 OCR）」徽标。
- **验证方式**：
  - 单测：`tests/test_adapter_kirikiri_and_nscripter.py`（覆盖合法 PE 节表+overlay XP3 内嵌、外置 `.xp3`、`0.txt + arc.nsa`、`nscript.dat`、普通工具防误报与 `ManualTransFile.json` 桥接）与 `desktop/tests/unit/taskReport.test.ts` 全绿。
  - 真实样本防误报实测：`D:\Mygame` 42 款游戏 + `Cheat Engine 7.5` 扫盘无一误判为 `kirikiri`/`nscripter`。

---

## 四、P2 体验、工程治理与发版闭环修复记录

### P2 第一批：状态语义统一、搜索容错、`\game` 纳管路径修正与 0 句细化原因
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：`8a0038d` + 本轮 `v0.20.4`（修复真实 Godot 4 样本 `若山先生のNTR教室` 命中条件）
- **修改文件**：
  - `desktop/src/components/LibraryGameCard.vue`、`desktop/src/views/detail/DetailHeroBanner.vue`
  - `desktop/src/views/detail/ProjectSavesCard.vue`、`desktop/src/views/SavesView.vue`
  - `desktop/src/utils/projectSearch.ts`、`desktop/src/views/LibraryView.vue`
  - `core/library/path_normalizer.py`、`server/project_helpers.py`、`core/library/project.py`、`core/library/identity.py`
  - `adapters/unity/adapter.py`、`adapters/tyrano/adapter.py`、`adapters/godot/adapter.py`
  - `tests/test_p2_batch1_ux_and_reasons.py`、`desktop/tests/unit/p2UxSemantics.test.ts`
- **修复方式**：
  1. **状态语义统一**：已提取但未翻（`total > 0 && translated === 0`）在游戏卡片展示蓝色「已提取」、在详情头展示「已提取 N 句 · 待翻译」；无存档目录或空目录时禁用「立即备份存档 / 立即备份」按钮并显示中文提示；Unity 0 句提示去除开发者内部依赖名 `UnityPy`，改为面向玩家的 BepInEx/XUnity/OCR 引导。
  2. **搜索容错**：`projectSearch.ts` 支持 NFKC 全角归一、忽略空格/标点差异（`ScarletLaw` ↔ `Scarlet Law`、`ptbr` ↔ `PT-BR`）与多词 AND 组合检索。
  3. **`\game` 纳管路径归位**：`path_normalizer.py` 自动将误选的 `\game`、`\www`、`\resources\app` 回溯归位至真实游戏根目录。
  4. **0 句细化原因**：Tyrano 区分无 `.ks`、含 `[iscript]` 自定义脚本与无对白默剧（如 *Wordless Christmas Eve*）；Godot 统计 PCK 总资源数与二进制编译资源数（`.scn`/`.res`/`.gdc`/`.translation`/`.remap`），精准告知玩家为何提取为 0 句并引导使用局内 OCR。
- **验证方式**：
  - 单测：`tests/test_p2_batch1_ux_and_reasons.py` 与 `desktop/tests/unit/p2UxSemantics.test.ts` 全绿。
  - **真实样本实测（并抓出并修复 1 处真实缺陷）**：
    - `D:\Mygame\ScarletLaw-standard-0.4.2-pc\ScarletLaw-pc\game` → 归位至 `ScarletLaw-pc` ✅；
    - `D:\Mygame\ending\NTRサッカー`（Unity Mono x64 0 句）→ 输出完整 BepInEx 5.4.x / XUnity / OCR 中文指引，无 `UnityPy` 字样 ✅；
    - `D:\Mygame\ending\若山先生のNTR教室`（真实 Godot 4.1.2 封包，12,825 个资源含 302 个编译二进制资源及少量无台词 `.gd`）实测发现旧条件 `pck_entries_read == 0` 过严，已即时放宽并在单测中复现，修复后准确输出：`已解析 Godot 4.1.2 封包（PCK v2，共 12825 个资源，含 302 个二进制编译资源 .scn/.res/.gdc/.translation），未发现可提取的明文对白...建议直接使用局内截屏/连续 OCR 翻译` ✅；
    - `D:\Mygame\ending\30 Days of Work`（Godot 4.2.2）正常提取 3,134 句、`D:\Mygame\ending\HOME`（Tyrano asar）正常提取 2,638 scenes / 667 ks、`D:\Mygame\ending\Fallen  Brand New World`（Unity）正常提取 172 句，零回归 ✅。

---

### P2 第二批：高水位文件拆分、C4 历史 `\game` 路径自愈与单测句柄警告清理
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：`89c5cd7`
- **修改文件**：
  - `server/routes_projects.py`（496 → 287 行）、`server/routes_project_media.py`（223 行）
  - `desktop/src/views/SavesView.vue`（493 → 381 行）、`desktop/src/components/SaveSnapshotsPanel.vue`（143 行）
  - `core/runtime/health_check.py`、`core/runtime/health_repair.py`、`desktop/src/components/ProjectHealthModal.vue`
  - `tests/test_c4_health_check.py`、`desktop/tests/unit/healthCheck.test.ts`、`tests/test_import_pipeline_fixes.py`、`tests/test_offline_extract_upgrades.py`
- **修复方式**：
  1. 拆分两条最贴近 500 行硬红线的核心文件，使其全部退出 `>400` 行预警且保持外部路由/组件契约 100% 兼容。
  2. C4 项目体检新增历史内部子目录检出与 `normalize_game_dir` 一键归位安全修复（同步更新 `game_dir`/`exe_path`/`installations`/硬指纹/内容签名）。
  3. 显式关闭测试连接池 socket 并将裸 `open()` 改为 `with open(...)`，消除全部 Python `ResourceWarning`。
- **验证方式**：
  - `python -W default -m unittest tests.test_import_pipeline_fixes tests.test_offline_extract_upgrades tests.test_c4_health_check -q` 28/28 通过、0 `ResourceWarning`；`.\scripts\check.ps1` 与 Vitest 全绿。

---

### 问题 17（残留收口）：自动更新器读取发版 `.sha256` 校验文件与 GitHub 资产 `digest`
- **状态**：`[已修复 · 2026-12-23]`
- **关联提交**：本轮 `v0.20.4` 发版提交
- **修改文件**：
  - `core/runtime/updater.py`、`tests/test_updater_nsis.py`
  - 版本同步：`core/common.py`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/Cargo.toml`、`desktop/src-tauri/Cargo.lock`、`PROGRESS.md`
- **修复方式**：
  - 在 `core/runtime/updater.py` 中新增 `_parse_digest_sha256()`、`_parse_checksum_file()` 与 `_resolve_release_sha256()`，`check_update()` 按 **资产 `digest` → Release 正文 → 伴随 `<installer>.sha256` / `SHA256SUMS.txt` 文件** 顺序解析 SHA256（自动套用代理前缀、网络异常优雅降级），与 `.github/workflows/release.yml` 产出的 `.sha256` 资产形成端到端校验闭环。
- **验证方式**：
  - `tests/test_updater_nsis.py`（含 `digest` 直读、代理拉取 `.sha256`、多行 `SHA256SUMS.txt` 匹配与网络降级）与 `tests/test_build_versions.py` 全绿。

---

## 五、明确决定暂不修复 / 延后项说明（不默默跳过）

| 项目 | 决策 | 明确原因 |
|---|---|---|
| **吉里吉里 XP3 与 NScripter 深度静态解包及运行期挂载** | 延后至后续 D3 新引擎专项 | XP3 存在多种加密变体（游戏私有解密 DLL / 自定义头），NScripter 存在 `nscript.dat` 异或编码与非标准字体渲染；在无充分授权真机样本集前强行写回风险高。本版先完成精准扫盘识别、防漏扫、中文说明与 MTool 词库桥接，并明确引导使用局内 OCR。 |
| **Godot 4 编译二进制资源（`.scn`/`.res`/`.gdc`/`.translation`）离线反编译与 override `.pck` 挂载** | 延后至后续引擎专项 | 二进制 `RSRC` / `GDShader` / `GDScript` 字节码跨 Godot 4.x 小版本变化频繁且涉及回封签名风险；本版已补齐精准版本与二进制资源计数原因并引导局内 OCR。 |
| **其余 470–490 行源码文件进一步拆分**（`server/app.py` 490、`TabPipeline.vue` 486、`health_check.py` 485、`batch_scrape.py` 482、`extra_scrapers.py` 481） | 延后至下一迭代按需拆分 | 当前均在 500 行硬红线以下且 `check_file_sizes.py` 全绿；发版前夕为行数做无功能收益的大面积重构反而引入回归风险，留待后续触及对应模块时自然拆分。 |
| **历史数据目录由安装目录迁移至 `%APPDATA%`**（问题 50 延伸） | 维持现契约，暂不破坏迁移 | 已在 `hooks.nsh` 为交互式卸载增加中文警示二次确认（默认选「否」防误删），并受 F12 升级/卸载门禁保护；整体迁移默认数据根路径涉及存量 42+ 款便携库升级兼容与多介质恢复策略，需单独设计迁移向导后再动。 |
| **Godot 合成 PCK v2 内嵌 `.exe` 且 `flags=0` 边界** | 暂不处理 | 真实 Godot 4 导出内嵌 `.exe` 均置 `PACK_REL_FILEBASE` 标志位，该场景仅出现在非标准合成样例中，风险极低。 |

---

## 六、待 Windows 外部测试机真机复测清单（随 `v0.20.4` 安装包一并验收）

1. **问题 52（局内 OCR）**：安装 `v0.20.4` 后触发框选 OCR 与连续 OCR，确认 `logs/kotodeck.log` 有真实落盘记录，失败时悬浮窗持久显示中文分因提示。
2. **问题 58（Ren'Py 7 / Py2.7）**：在 *Butterfly Soup* 等 Ren'Py 7 样本上验证一键挂载、启动不崩溃、中文正常显示及 `F8` 切换原文。
3. **问题 59（Tyrano Electron 启动）**：在 *The Sky Above* 上验证挂载后点击「开始游戏」的窗口拉起、异常退出中文报错与「打开日志」定位。
4. **问题 56/57（吉里吉里 / NScripter）**：在 *True Remembrance* 与 *May Sky* 目录验证扫盘命中、`kirikiri`/`nscripter` 标签与「暂不支持提取（可用 OCR）」提示。
