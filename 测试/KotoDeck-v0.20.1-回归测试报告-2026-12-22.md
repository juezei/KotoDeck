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
- **问题 45**：primary mtime 压过引擎优先级，Ren'Py 镜像更新时选错（见继续改 1）。
- **问题 46**：Unreal 中文/日文目录名漏检 + primary 落 Saved 父目录（见继续改 1、3）。
- **问题 47**：Godot reason 英文内部代码直抛用户（见继续改 4）。
- **问题 48**：状态色已译完=翻译中同橙；抽屉 1440 宽常驻 28%。
- **问题 49**：/api/browse-folder 500 前端中文提示未确认。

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

### 新问题 51（高）：扫盘入库弹窗真机打不开，添加游戏卡死
点「扫盘入库」「去扫盘入库」均无弹窗、无提示（助手远程点与用户手动点均复现）；点「添加游戏」按钮变灰卡住，原生选文件夹框不出现。根因定位（代码）：`LibraryView.vue` 的 ScanModal/BatchScrapeModal/LibraryStatsModal/VersionMatchModal 仍是裸 `defineAsyncComponent`，没接入问题 30 修复的 `namedAsync`（加载态/重试/错误兜底）；Tauri 里 chunk 加载失败即静默无反应。App.vue/WorkbenchView 已接入所以存档/任务中心页恢复了，LibraryView 这 4 个弹窗漏了。OverlayApp 的 LiveOcrOverlayPanel 同样是裸 defineAsyncComponent，伴随窗无反应可能同源。
后果：空库状态下无法扫盘入库，软件真机不可用（只能等修复或手动往数据目录塞项目）。
- **修复记录** `[已修复 · 2026-12-22]`：将 `desktop/src/views/LibraryView.vue` 四弹窗与 `desktop/src/OverlayApp.vue` `LiveOcrOverlayPanel` 统一改为 `namedAsync`；修复 `desktop/src/api/projects.ts` `browsePath()` 异常静默回退卡死；CDP 实测 `C:\software\KotoDeck\kotodeck-desktop.exe` 点击「扫盘入库」可正常弹出（无 chunk/console 报错），伴随窗 `toggle_overlay` 原生 IPC 超时残留待后续 Windows 窗口级复测。

### 原生项判定更新
- 问题 30：存档页 ✅、任务中心 ✅ 真机不再空白；OCR 页因空库未验。
- 问题 40 伴随窗：❌ 仍无窗口无提示（可能与问题 51 同源）。
- 问题 42：检查更新 ✅ 有持久中文反馈（本次 GitHub 403，文案「检查更新失败：GitHub 返回 HTTP 403，请稍后重试或切换更新通道」）；关闭至托盘 ❌ 窗口仍不隐藏。
- 问题 29：✅ 大模型配置页免费 Google 入口在。
- 问题 39/43/31/32/33：空库无法验，待扫盘修复后入库再测。
