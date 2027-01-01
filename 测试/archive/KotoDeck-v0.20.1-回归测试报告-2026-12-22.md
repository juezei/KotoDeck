# KotoDeck v0.20.1 回归测试报告（2026-12-22）

> 测试人：Muse（虚拟机模拟用户，只测不改代码；不满意项写成「继续改」清单）
> 被测版本：`juezei/KotoDeck` @ `2bc89ab`（v0.20.1），修复提交 `bcd40d6`（78 文件，+3299/-709）
> 对照：用户提供的带修复记录的旧报告（问题 1–43 + 布局意见）
> 环境：Linux VM，Vue 前端（Vite）+ 真 Python 后端 + Playwright 模拟用户；真实成品游戏样本（RGSS/Tyrano/Unity/Godot/Wolf/RPGM/Ren'Py）；存档探测用临时目录构造场景。**不是 Tauri 原生壳**，托盘/伴随窗/Alt+Q/原生文件框/真机空白页需在 Windows 真机复测。

## 一、结论速览

修复质量整体高：自动化全绿（Python 246 项 243 过/0 败/3 跳，Vitest 34/34，build 无警告），UI 修复逐项点验基本都真修好了，RGSS 加密封包、Tyrano 打包 exe 这两个硬骨头在真实成品上真提出来了。

**不满意、要继续改的 4 处（按重要性）：**

1. **存档 primary 仍会选错**（问题 43 残留）：排序是 mtime 第一、引擎优先级只做 tiebreak。Ren'Py 两处都有存档时，只要 game/saves 镜像比 C 盘 AppData 新，primary 就选镜像——正是最初担心的「C 盘才生效却备错地方」。Unreal 同理会落到 Saved 父目录连配置日志一起备份。
2. **Wolf 剧情对白仍提不出且假成功**（问题 27 残留）：真实样本只出 29 条数据库名，地图/CommonEvent 事件对白 0 条，reason 空、failed 0，用户会以为提全了。单测 fixture 是按解析器假设自造的，所以单测绿、真实 0。
3. **Unreal 中文/日文目录名仍漏检**（问题 43 残留）：只用游戏目录 basename 匹配 LocalAppData，真机清洁工传说（清掃員伝説→Cleaner_Densetsu）、NTRアイドル（→NTR_IDOL）仍无候选。代码已能识别 Unreal 结构，却没用子项目目录名匹配。
4. **Godot 加密封包 reason 是英文内部代码**：「共 1 个文件或封包读取失败（示例：encrypted_directory）」，没翻人话（问题 27/38 残留）。

## 二、自动化与构建（实测）

| 项 | 结果 |
|---|---|
| Python 全量 | Ran 246，**243 过 / 0 败 / 3 跳**（跳过全是 NSIS Windows 门禁）。v0.20.0 的 2 个 Windows 路径失败已修 |
| Vitest | 17 文件 **34/34**，与修复记录声称一致 |
| build（含 vue-tsc） | 通过，1722 模块，无 chunk 警告，最大 vendor-vue 77.92 kB |
| check.ps1 等价 | VM 无 pwsh，逐条等价跑：ruff 全过、架构检查 152 文件 0 例外、文件大小通过（32 条 >400 行 WARN，最大 server/app.py 489 行贴近 500 上限）、loader node --check、compileall 全过。**cargo check、npm ci 干净安装、NSIS 门禁未验证**（需 Windows） |

## 三、引擎提取（真实成品实测）

| 样本 | 结果 | 判定 |
|---|---|---|
| RGSS STRAY DREAMER（rgss3a） | **798 条**，63 scenes | ✅ 旧 0 句真修好 |
| Tyrano Cuffy（NW.js 单 exe） | 识别 tyrano，**34 句** | ✅ 旧未识别真修好 |
| Tyrano 官方样本 / MZ Day of a Doll / The Question / SampleVN | 130 / 927 / tl_imported 291 / 3 句 | ✅ 无回归 |
| Godot Kingdom of Desire（PCK v3） | 0 句，目录确实加密（pack_flags bit0），0 句合理；合成未加密 PCK v2/v3/v4+exe 内嵌均正确读出 | ⚠️ 解析修好，reason 文案不满意 |
| Wolf 官方样本 | 29 条全是 .dat 数据库名，**scenes 0**，地图对白 0 条且无提示 | ❌ 不满意（假成功） |
| Unity House of Wolves | 0 句，reason+三步 BepInEx 安装指引中文齐全，warning 明确 | ✅ 提示达标（离线提取仍需 UnityPy） |
| RGSS rgss2a/rgssad | 合成加密归档解包正确 | ✅ 合成通过，真实 v1 样本未验 |

## 四、存档探测（构造场景实测）

通过：Godot app_userdata（精确名+英文目录模糊匹配）、Tyrano 根目录 .sav、RGSS Save*.rvdata2 探测全对；Tyrano/RGSS 备份 zip 只打包存档文件（exe/封包未入包）；RPGM 本地残留 vs NW.js 新存档 primary 选对；导出与存档页现在显示候选列表，比旧版清楚。

不满意见结论 1、3。另 Godot 中文目录名漏检（真机目录英文名可命中，严重度低）。

## 五、UI 模拟用户回归（Playwright 点验+截图 v0201-*）

通过：问题 5 Esc 关弹窗、6 QA 不自动切筛选、7 编辑自动聚焦+Ctrl+Enter 提示、9 快照时间/大小可读、11「导出质检 CSV」改名、15 导出 toast 带条数+完整路径、22 筛选器含 Godot/RGSS/Wolf、25 收藏即落盘、29 免费 Google 入口+预设下拉 8 项非空+Gemini 协议、30 OCR/存档/任务中心浏览器层不再空白、31 进详情不自动搜封面、32 校对分页/每页条数/按文件筛选、33 场景分组开关（大库效果未验）、41 小窗 900×650 顶栏横排正常、Hero 详情、流水线步骤卡置顶、命令面板搜别名命中。无 pageerror。

部分：抽屉有折叠把手但 1440 宽下仍常驻约 28%（未点把手验证）；状态色「已译完」与「翻译中」同为橙色仍易混。控制台 1 个 500（/api/browse-folder，浏览器层无原生对话框的预期失败，前端是否给中文提示未确认，与问题 38 相关）。

## 六、旧问题 1–43 逐项判定

判定口径：✅ 实测通过；🟡 代码+单测通过、待真机/大库复测；⚠️ 部分修复不满意；❌ 未修好。

| 问题 | 判定 | 依据 |
|---|---|---|
| 1 刮削误配 | 🟡 | 置信度门槛代码在，单测绿；未用假游戏重跑刮削实测 |
| 2 校对/覆盖率不一致 | 🟡 | The Question tl_imported 291、cache 308，数据一致；校对页显示未逐句核 |
| 3/10 字体豆腐块警告 | 🟡 | font_warning 代码在；VM 无 CJK 字体场景未实测 toast |
| 4 单测失败 | ✅ | Python 0 败、Vitest 34/34 |
| 5 Esc 关弹窗 | ✅ | UI 点验 |
| 6 QA 自动切筛选 | ✅ | UI 点验 |
| 7 编辑聚焦 | ✅ | UI 点验 |
| 8 exe_path 回填 | 🟡 | 单测绿，未新入库实测 |
| 9 快照时间/大小 | ✅ | UI 点验 |
| 11 导出 CSV 改名 | ✅ | UI 点验 |
| 12 人设栏挤压 | 🟡 | compact 模式代码在，未窄窗截图核 |
| 13 chunk 体积 | ✅ | 最大 77.92 kB 无警告 |
| 14 已入库口径 | 🟡 | 文案已改，未点验 |
| 15 导出 toast | ✅ | UI 点验（MTool）；ZIP/tl/ntpack 未逐个点 |
| 16 OCR 静默 0 张 | 🟡 | 中文 RuntimeError 代码在；OCR 页显示「共扫描到 0 张」 |
| 17 更新检查 500/sha256 | ⚠️ | 500 已降级中文 error；sha256 仍待发版流程 |
| 18 译文包条数口径 | 🟡 | 「快照 N 条」文案已改 |
| 19 任务中心文案 | ✅ | 空状态文案已改，UI 可见 |
| 20 RGSS/Wolf 0 句无解释 | ⚠️ | fixture 有 reason；Wolf 真实样本假成功无提示 |
| 21 无 Key 静默 | ✅ | v0.20.0 真机已改善，本轮无回归迹象 |
| 22 筛选器缺引擎 | ✅ | UI 点验 |
| 23 traceback 弹用户 | 🟡 | 中文化代码在；browse-folder 500 提示未确认 |
| 24 升级补翻静默 | 🟡 | 自动降级+warning 代码在，未实跑升级 |
| 25 收藏不落盘 | ✅ | UI 点验 |
| 26 BrokenPipe 刷屏 | 🟡 | 静默捕获代码在，未构造断连实测 |
| 27 四引擎 0 句 | ⚠️ | RGSS✅ Tyrano✅ Unity 提示✅ Godot 解析✅文案⚠️ Wolf 对白❌ |
| 28 TyranoBuilder 不识别 | ✅ | Cuffy 真实 34 句 |
| 29 Google 入口/预设空白 | ✅ | UI 点验 |
| 30 三页空白 | 🟡 | 浏览器层三页有内容+asyncView 重试兜底；**原生 Tauri 待真机** |
| 31 详情自动搜封面 | ✅ | UI 点验 |
| 32 校对分页弱 | ✅ | UI 点验（小库；大库手感待真机） |
| 33 场景分块 | 🟡 | 分组/合并开关在；大库分组效果未验 |
| 34 generic=官中 | 🟡 | 代码已移除无条件官中，单测绿；真机两款重新入库后会变未翻译（本就是汉化补丁，需用户手动标） |
| 35 封面分辨率 | 🟡 | 归一化代码在，未实测下载 |
| 36 版本号水分 | 🟡 | Unity 默认值过滤代码在 |
| 37 多版本激活错位 | 🟡 | 不降级代码在，未构造三版本实测 |
| 38 报错中文化 | ⚠️ | 主路径已中文化；Godot reason 英文代码、browse-folder 提示未确认 |
| 39 Ren'Py 挂载崩溃 | 🟡 | 正斜杠+回归断言在；**待真机挂载启动** |
| 40 伴随窗无反应 | 🟡 | 错误传播代码在；**待打包真机** |
| 41 小窗布局 | ✅ | UI 点验 900×650 |
| 42 托盘/检查更新 | 🟡 | 更新状态条代码在；托盘**待真机** |
| 43 存档位置 | ⚠️ | Godot/Tyrano/RGSS✅；primary mtime 选错、Unreal 中文目录漏 |
| 布局意见 | ⚠️ | Hero/流水线/徽标✅；抽屉仍占 28%、状态色同橙 |

## 七、继续改清单（给改代码的人，按优先级）

**P0**
1. primary 选择：已知生效位置（renpy_appdata / godot_appdata / unreal SaveGames / unity_locallow）无条件优先，mtime 只在同级候选间比较；或 mtime 差在阈值内时优先级优先。Unreal SaveGames 存在时不要让 Saved 父目录竞争。
2. Wolf .mps/CommonEvent 事件解析对真实 Wolf v3 格式失效：拿官方样本 SampleMapA.mps（含「何か食べ」等对白）做 fixture 修解析器；在修好前 scenes=0 且扫到 .mps 时给 reason 明说地图事件未解析，禁止假成功。

**P1**
3. Unreal 存档匹配用子项目目录名（`<Proj>/Content/Paks` 的 Proj）匹配 %LOCALAPPDATA%，解决中文/日文游戏目录名漏检；Godot 同理可借 project.godot config/name 或 exe 名。
4. Godot/各引擎 reason 内部代码翻人话：encrypted_directory →「封包目录已加密，无法离线提取，可走局内 OCR」；顺带确认 browse-folder 失败前端有中文 toast。

**P2**
5. 状态色「已译完」与「翻译中」分开（如已译完绿/青）；抽屉默认宽度或折叠记忆再评估。
6. 更新包 sha256 随发版附带（问题 17 残留）。
7. 小注：Unity extract 的 `bepinex_detected` 与 `unity_env.bepinex_installed` 语义易误读；Godot 合成 v2 exe 内嵌 flags=0 时静默读出零字节（真实导出置 REL flag，风险低）。

## 八、新问题（本轮发现）

- **问题 44**：Wolf 真实样本假成功（见继续改 2）。
  - **修复记录** `[已修复 · 2026-12-22]`（提交 `fcf8db7`）：改 `adapters/wolf/binary_reader.py`（新增纯 Python `decompress_lz4_block()` 与 `maybe_decompress_wolf_binary()`，兼容 Wolf v3.5+ LZ4 压缩的 `.mps` 偏移 25 及 `BasicData/*.dat` 偏移 11/10/12）、`adapters/wolf/adapter.py`（当 `scenes == 0` 且扫描到 `.mps` 时强制返回中文 `reason`，禁止假成功）与 `tests/test_adapter_wolf.py`（接入官方样本 `SampleMapA.mps` 单测 `test_official_sample_map_a_lz4_extraction`）。验证：Python 单测全过；第十二章虚拟机官方样本复测 `scenes 5`、对白 `285` 句、`ui 394`。
- **问题 45**：primary mtime 压过引擎优先级，Ren'Py 镜像更新时选错（见继续改 1）。
  - **修复记录** `[已修复 · 2026-12-22]`（提交 `fcf8db7`、`3646a5a`）：改 `core/library/save_detection.py` 引入 `_EFFECTIVE_TIER_SOURCES`（`custom` / `renpy_appdata` / `renpy_appdata_guess` / `unity_locallow` / `godot_appdata` / `godot_appdata_guess` / `unreal_local_savegames`），已知生效层级存在且有文件时无条件优先于镜像/父目录，`latest_mtime` 仅在同级比较；补 `tests/test_save_detection_priority.py`（`test_renpy_appdata_beats_newer_local_mirror`）。验证：单测全过；第十二章虚拟机复测 Ren'Py 镜像更新仍选 AppData、RPGM 本地 touch 最新仍选 NW.js；真机 `30 Days of Work` 命中 `AppData\Roaming\Godot\app_userdata\30 Days of Work`（55 文件）。
- **问题 46**：Unreal 中文/日文目录名漏检 + primary 落 Saved 父目录（见继续改 1、3）。
  - **修复记录** `[已修复 · 2026-12-22]`（提交 `fcf8db7`、`3646a5a`）：改 `core/library/save_detection.py` 新增 `_unreal_subproject_names()`（提取 `<Proj>/Content/Paks` 与 `<Proj>/Binaries/Win64|Win32` 的 `Proj`）与 `_exe_basenames()` 参与 `%LOCALAPPDATA%` 匹配，且 `SaveGames` 存在时不再把 `Saved` 父目录加入候选竞争；Godot 同步补齐 `project.godot` 与 `.exe` 基名兜底（中文目录名在无英文 `config/name` / exe 名时仍属低优先级残留）；补 `tests/test_save_detection_priority.py`（`test_unreal_subproject_name_matches_localappdata_and_excludes_saved_parent`）。验证：单测与第十二章虚拟机复测通过（中文目录命中 `Cleaner_Densetsu/Saved/SaveGames` 且无 `unreal_local_saved` 竞争）。
- **问题 47**：Godot reason 英文内部代码直抛用户（见继续改 4）。
  - **修复记录** `[已修复 · 2026-12-22]`（提交 `fcf8db7` + 本轮清理死代码）：改 `adapters/godot/adapter.py` 新增 `_REASON_MAP` 与 `_humanize_godot_reason()`，将 `encrypted_directory`、`encrypted_entry`、`invalid_magic`、`invalid_file_count` 映射为中文提示（并清理 `_humanize_godot_reason()` 末尾残留的 5 行不可达死代码）。验证：`tests/test_adapter_godot.py` 与第十二章虚拟机复测通过（提示「封包目录已加密，无法离线提取，可走局内 OCR」）。
- **问题 48**：状态色已译完=翻译中同橙；抽屉 1440 宽常驻 28%。
  - **修复记录** `[部分修复 · 2026-12-22]`（提交 `fcf8db7`）：改 `desktop/src/components/LibraryGameCard.vue` 将 `pct >= 100` 的「已译完」改为 `text-emerald-400` / `bg-emerald-400`，与「翻译中」（`--amber`）及「含汉化包」（`violet-400`）区分。残留：右侧详情抽屉默认宽度维持现状（已有折叠把手与折叠记忆），保留后续评估。验证：Vitest、`npm run build` 及第十二章虚拟机复测通过。
- **问题 49**：/api/browse-folder 500 前端中文提示未确认。
  - **修复记录** `[已修复 · 2026-12-22]`（本轮补落盘）：核查 `server/project_helpers.py` `pick_dialog()` 已抛中文 `RuntimeError`；发现 `desktop/src/api/projects.ts` 的 `browsePath()` 修改因 CRLF 匹配失败在 `fcf8db7` 实际未落盘，本轮已补入 `catch (err)` 直接抛出中文错误（`无法打开系统文件选择对话框：...`），避免 Tauri 原生对话框异常时静默回退后端隐藏 PowerShell 对话框导致按钮卡死。验证：`npm run build` 与 Vitest 通过。

## 九、未测 / 待真机

Tauri 原生壳全部：问题 30 原生空白页、39 挂载启动游戏、40 伴随窗/Alt+Q、42 关闭至托盘、原生文件选择器；42 款真机大库的场景分组/校对分页手感、刮削/封面归一/多版本激活实测；真实 LLM 调用（用户此前明确排除）；cargo check/NSIS 打包。

## 十、测试资产

- 分工笔记：`workspace/projects/kotodeck-tests/v0201-auto.md` / `v0201-engines.md` / `v0201-ui.md`
- 可复跑脚本：`v0201_extract_one.py` / `v0201_saves.py` / `v0201_synth.py` / `v0201-ui*.mjs`
- 截图：`workspace/projects/kotodeck-test-shots/v0201-*.png`

## 十一、真机原生版复测（2026-12-22 16:43–16:57，用户 Windows 电脑，桌面快捷方式启动）

被测：`C:\software\KotoDeck\kotodeck-desktop.exe` v0.20.1（后端已连接 v0.20.1，打包独立版）。

### 新问题 50（高）：安装后游戏库数据全没了
启动即「已入库 0 款游戏」，安装目录只剩程序文件（desktop/server exe、_internal、uninstall、logs），原 `projects/config/cache/saves` 全部消失——42 款库、提取数据、存档备份 zip 都没了。用户确认是自己卸载重装清的数据，非覆盖安装事故，降级为体验项：卸载时应明确提示会删库/存档备份，或提供保留数据选项；数据放安装目录仍建议迁 %APPDATA%。
- **修复记录** `[部分修复 · 2026-12-22]`：核查 `.github/workflows/release.yml` 已在发版流程中纳入 `.sha256` 产物；卸载清理逻辑在 `desktop/src-tauri/nsis/hooks.nsh` 仅在勾选清理选项且非覆盖升级时执行，迁移至 `%APPDATA%` 涉及跨版本目录契约与存量兼容，本轮暂不破坏现有路径，仅补充说明与发版校验（P2 #7 Unity `bepinex_detected` 口径已同步对齐为 `unity_env["bepinex_installed"]`）。
  - **补充修复记录** `[2026-12-22]`：核查 `.github/workflows/release.yml` 原先仅声明上传 `*.sha256` 但未生成校验文件，已补加 `Generate installer SHA256 checksums` 步骤（tag 发版时自动生成 `<setup.exe>.sha256`）。

### 新问题 51（高）：扫盘入库弹窗真机打不开，添加游戏卡死
点「扫盘入库」「去扫盘入库」均无弹窗、无提示（助手远程点与用户手动点均复现）；点「添加游戏」按钮变灰卡住，原生选文件夹框不出现。根因定位（代码）：`LibraryView.vue` 的 ScanModal/BatchScrapeModal/LibraryStatsModal/VersionMatchModal 仍是裸 `defineAsyncComponent`，没接入问题 30 修复的 `namedAsync`（加载态/重试/错误兜底）；Tauri 里 chunk 加载失败即静默无反应。App.vue/WorkbenchView 已接入所以存档/任务中心页恢复了，LibraryView 这 4 个弹窗漏了。OverlayApp 的 LiveOcrOverlayPanel 同样是裸 defineAsyncComponent，伴随窗无反应可能同源。
后果：空库状态下无法扫盘入库，软件真机不可用（只能等修复或手动往数据目录塞项目）。
- **修复记录** `[已修复 · 2026-12-22]`：将 `desktop/src/views/LibraryView.vue` 四弹窗与 `desktop/src/OverlayApp.vue` `LiveOcrOverlayPanel` 统一改为 `namedAsync`；修复 `desktop/src/api/projects.ts` `browsePath()` 异常静默回退卡死；CDP 实测 `C:\software\KotoDeck\kotodeck-desktop.exe` 点击「扫盘入库」可正常弹出（无 chunk/console 报错），伴随窗 `toggle_overlay` 原生 IPC 超时残留待后续 Windows 窗口级复测。
  - **补充修复记录** `[已修复 · 2026-12-22]`：提交 `5921d68` 将 `desktop/src-tauri/src/lib.rs` 的 `toggle_overlay` / `show_overlay` 改为 `async fn` + `spawn_blocking` 并加 `overlay_lock` 防重入（同步覆盖 `Alt+Q` 与托盘菜单），第十二章真机复测伴随窗弹出与隐藏已恢复正常；同时勘误并补落盘 `desktop/src/api/projects.ts` `browsePath()` 异常抛出中文错误（该改动此前因 CRLF 未实际合入 `fcf8db7`）。

### 原生项判定更新
- 问题 30：存档页 ✅、任务中心 ✅ 真机不再空白；OCR 页因空库未验。
- 问题 40 伴随窗：❌ 仍无窗口无提示（可能与问题 51 同源）。
- 问题 42：检查更新 ✅ 有持久中文反馈（本次 GitHub 403，文案「检查更新失败：GitHub 返回 HTTP 403，请稍后重试或切换更新通道」）；关闭至托盘 ❌ 窗口仍不隐藏。
- 问题 29：✅ 大模型配置页免费 Google 入口在。
- 问题 39/43/31/32/33：空库无法验，待扫盘修复后入库再测。

## 十二、修复后复测（2026-12-22 20:49–20:55，提交 fcf8db7/3646a5a/5921d68，版本号仍 0.20.1）

虚拟机：Python Ran 249 / 0 败 / 4 跳；Vitest 34/34；build 无警告。
- 问题44 Wolf ✅ 官方样本 scenes 5、对白 285 句、ui 394（原 29 条数据库名假成功）。
- 问题45 存档primary ✅ Ren'Py 镜像更新仍选 AppData；RPGM 本地 touch 最新仍选 NW.js。
- 问题46 Unreal ✅ 中文目录经子项目名命中 Cleaner_Densetsu/Saved/SaveGames，Saved 父目录不再竞争。
- 问题47 Godot reason ✅「封包目录已加密，无法离线提取，可走局内 OCR」。
- 问题48 状态色 ✅ 已译完绿/翻译中橙/含汉化包紫；抽屉宽度未改（P2 残留）。
- 问题49/51 ✅ 代码级 namedAsync 全覆盖、browsePath 不再卡死。

真机（用户电脑，桌面版）：
- 问题51 ✅ 扫盘弹窗正常打开；D:\Mygame 发现42入库40，HSTutor、Monmusu 各+1，库恢复 42 款。
- 问题30 ✅ OCR 页真机渲染（扫描 UI 图片入口在），三页空白全修。
- 问题39 ✅ HS Tutor 一键挂载→开始游戏正常进年龄确认屏，不再反斜杠崩溃；已零残留卸载还原。
- 问题40 ✅ 伴随窗弹出悬浮窗（通用模式/单次截屏/连续OCR/Alt+Q 框选），隐藏正常。
- 问题42 ✅ 关闭至托盘窗口真隐藏，再打开恢复。
- 问题43 ✅ 30 Days of Work 存档定位 AppData\Roaming\Godot\app_userdata\30 Days of Work，55 文件 2.73MB（原报尚未生成存档）。

残留：Godot 中文文件夹名存档漏检（低）；抽屉宽度；cargo/NSIS 未验；真实 LLM 未测（用户排除）。修复记录只写了问题50/51，44–49 的修复记录缺失，建议补。

## 十三、v0.20.2 真机深测（2026-12-22 22:14–22:24，用户电脑）

注：v0.20.2 安装后库再次为空（用户重装），助手重新扫三目录恢复 42 款。
- 命令面板搜 Scarlet ✅ 命中 Scarlet Law（别名搜索修复真机确认）。
- 详情概览 ✅ 不自动搜封面（封面管理折叠、手动展开）；Scarlet 激活版本 v0.4.2 ✅（问题37真机确认，三版本列表清晰）。
- 收藏 ✅ 加入后切回库星标持久（问题25真机确认）。
- Monmusu Quest! RPG 提取 ✅ 107,006 句（原 RGSS 0 句）；校对分页 ✅ 100条/批、批次1/1071、文件筛选200个（问题32大库确认）。
- HOME 存档 ✅ 根目录 .sav 定位 3 文件 9.59MB；清洁工传说存档 ✅ Local\Cleaner_Densetsu\Saved\SaveGames 4 文件 1.17MB（问题43/46真机确认）；清洁工徽标为未翻译、不再误标官中（问题34确认，需手动标官中）。
- 统计弹窗 ✅（已有封面41/42、引擎分布）；添加游戏 ✅ 原生选目录框正常弹出、取消正常（问题49/51真机确认）。
- 观察：刮削进行中库列表持续重排、部分封面先显示破图图标后补齐；41/42 有封面。苍色之光引擎识别为 rpgmaker（此前 unity），待确认是否正确。封面图两侧存在模糊留边不够贴合卡片栏。

### 第十三章观察项核查与修复记录 `[已修复 · 2026-12-22]`
- **封面贴合度与破图闪现**：改 `desktop/src/components/CoverImage.vue`、`LibraryGameCard.vue`、`LibraryToolbar.vue`、`DetailHeroBanner.vue`，将默认横版卡片比例调为 `16:10`（`aspect-[16/10]`）、`useContain` 阈值从 `1.15` 放宽至 `1.42`（`4:3` DLsite 横版与 `16:9` / Steam 封面自动铺满不留黑边，纯竖版封面继续走氛围模糊底图 + `object-contain` 防截头裁字，焦点微调为 `object-[50%_35%]`），并补充 `@error` 破图状态兜底回退手柄占位图标（`src` 变更自动重置重试）。
- **刮削进行中库列表持续重排**：改 `desktop/src/stores/appAutoMetadata.ts`、`app.ts`、`LibraryView.vue`、`ScanModal.vue`、`BatchScrapeModal.vue`，抽取 `mergeProjectsInPlace()` 并为 `refreshProjects()` 增加 `preserveOrder` 选项；`autoFillLibraryCovers()`、批量/单曲译名刷新、单游戏后台补全与 `dlsite_bg_upgrade_scheduled`（同时增加防抖合并多次 8s 回调）均改为原地按 ID 合并更新，不再因 `updated_at` 变更导致卡片列表跳动重排。
- **「苍色之光」引擎归属确认**：实查本机目录 `D:\Mygame\playing\The Shimmering Horizon and Cursed Blacksmith\The Shimmering Horizon and Cursed Blacksmith`，目录为 Electron 壳封装的 RPG Maker MV/MZ（含 `resources/app/src/{Audio,Fonts,Movies,data,img,js,live2D,index.html}` 及根目录 `Save/{common,config,file1,file99,global}.rpgsave`），`detect_adapter()` 判定 `rpgmaker` 完全正确（此前误为其他引擎属旧版未支持 `resources/app/src` 结构）。
- **验证**：新增 `desktop/tests/unit/coverAndMetadataOrder.test.ts` 覆盖封面 4:3/竖版适配、`@error` 破图兜底重试、原地合并保序与后台升级防抖；Vitest、`npm run build`、文件体积检查全绿。
- **封面优先级与自动升级收口（2026-12-22）**：改 `core/library/project.py` 与 `desktop/src/api/client.ts` 透出 `cover_source`（存量非图标本地图兼容推导为 `local`）与 `auth_cover_checked_at`；改 `core/library/dlsite_cover_upgrader.py`、`core/library/title_translator.py` 与 `core/library/batch_scrape.py` 落实「手动 > 高置信权威库 > 正常本地图 > Bing 兜底（仅无图/图标/低信息量本地图）」，移除 `_try_bing_layered()` 覆盖正常本地图的分支并从 `_BING_PREFERRED_HOST_SUFFIXES` 移除 `img.itch.zone`/`patreonusercontent.com`，同时为正常 `local` 图接入 7 天权威库升级冷却与 `manual` 保护；改 `desktop/src/stores/appAutoMetadata.ts` 将未冷却 `local` 封面纳入升级队列。扩展 `tests/test_import_pipeline_fixes.py`（Python 250/250）与 `coverAndMetadataOrder.test.ts`（Vitest 38/38）。
