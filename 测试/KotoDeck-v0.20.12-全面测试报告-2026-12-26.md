# KotoDeck v0.20.12 全面测试报告（2026-12-26）

> 验收依据：桌面 `KotoDeck\测试\kotodeck-v0.20.11-fix-priority-2026-12-24.md`（12-24 优先级 + 12-25 修复/续修验收记录，问题累计至 101）。
> 用户补充要求：应用内升级、清除 KotoDeck 旧数据按全新用户验收（不动游戏本体、源码、测试文档）。

## 结论速览

- **应用内升级 ✅**：真机 v0.20.11（57 款）→ 设置里「发现新版本 v0.20.12」→ 一键下载静默升级 → 自动重启 v0.20.12，57 款与挂载状态保留，设置页显示「当前已是最新版本」。
- **P0 三件全部修好（真机实证）**：#52/#65 OCR、入口收口/空导出、#99 撤销导入（确认弹窗/Esc/锁定保留/回滚/挂载同步/不可重复，真机全流程通过）。
- **文档末尾五项待复测：Alt+Q 原生截屏 ✅、伴随窗跟随 ✅、Monmusu 大库进度 ✅、真实挂载 ✅、真实 WebDAV 同步未验（只验失败路径）。**
- **清除旧数据 ✅（含 logs）**：`projects/cache/config/saves/logs` 全部移入回收站（可恢复，未永久删除）；空库验证通过，重新扫盘重建 **57 款**，与清除前一致。logs 清理时发现托盘退出后后端孤儿进程残留（新问题 105）。
- **深挖新增问题 105-111**：105 托盘退出后端孤儿（间歇）、106 批量替换 API 未注册（高，真机+VM 双实证）、107 封面搜索显式 query 带引擎前缀、108 已汉化/导出计数含未命中词条、109 扫盘无权限静默 0、110 停用词库包清词库无确认、111 WebDAV 无 scheme 英文原始错误。

## 虚拟机自动化（main 0718f1a，v0.20.12）

- Python unittest **316 项 OK（skipped=5）**；指定样本目录后真实样本引擎识别 **15/15**（默认路径在 VM 跳过，属环境跳过）。
- Vitest **64/64**（25 文件）；`vue-tsc + vite build` 通过；Playwright E2E **2/2**（chromium channel；默认 msedge 在 VM 不存在）。
  - 修复记录 [已完成 · 2026-12-26] 第二轮复现两项通过后停在 `Terminating the WebServer`，Windows 沙盒拒绝 `taskkill /T /F`，Vite 子进程仍占用 15420。`desktop/playwright.config.ts`、`desktop/tests/browser/global-setup.ts` 改用 runner 进程内 Vite 构建和预览、临时目录、随机回环端口及显式关闭。`npm --prefix desktop run test:e2e` 连跑两轮均 2/2 且自行退出 0，55051 可重新绑定。追加 `-- --timeout=100 --max-failures=1` 触发失败后自行退出 1，51213 可重新绑定，临时构建残留 0。
- 前轮 1 败 `test_c4_health_check` 本轮通过。

## 虚拟机 UI/API（干净数据目录，15 款真实样本）

- 空库 → 扫盘发现 15 → 入库 15；卡片能力徽章：kirikiri/nscripter「仅 OCR」、godot/wolf/rgss「离线提取」。
- 空导出拦截：kirikiri 与空词库 Butterfly 的补丁 ZIP / .ntpack / MTool 均 **400**，文案中文且说明原因（#70/#85/#88/#90/#91 ✅）。
- 0 句流水线：kirikiri、godot `auto-pipeline` 均 **400**「当前引擎不支持运行期挂载，无法执行全自动流水线」；kirikiri 工作台 STEP2/3/4 与导出按钮全部禁用并写明不支持原因（#83/#89/#92 文案统一 ✅）。
- 体检：kirikiri/rgss/godot/nscripter/wolf 的 mount_deps/residue/font 均为 **na** 并写明引擎能力，不再写「挂载环境正常」；但五者总分仍同为 90（backup warn 扣分），模板感残留（#69/#87/#93 部分修好）。
- 提取：Butterfly 64 句、RGSS Witch House 967 句；kirikiri/godot/wolf/unity 0 句均返回中文原因（内嵌 XP3、PCK 二进制、加密 .wolf 等）。
- 热键冲突：设置里填 Ctrl+K 即时报错并拦截保存（#82 ✅，真机复测同样拦截）；批量替换入口在校对页但执行报 `unknown endpoint`（#97 ❌，见 106）；人设·术语栏可展开（#96 ✅）；排序入口在筛选面板（最近游玩/名称/覆盖率/入库时间）；存档/任务中心页正常打开。
- 空条件集合：UI 拦截并提示禁止匹配全库（#79 UI ✅），但 **API 仍可建空 rules 集合且计数=全库 15**（见新问题 102）。

## 真机（用户 Windows，C:\software\KotoDeck）

- 升级前 v0.20.11、57 款（截图 v2012-pc-00）；应用内静默升级后 v0.20.12、57 款（截图 v2012-pc-01）。
- **Alt+Q/框选 OCR（#52/#65 ✅）**：伴随窗「框选截屏」与全局热键 Alt+Q 均唤起全屏遮罩（截图 v2012-pc-02）；拖拽框选后伴随窗出 OCR 结果与译文（winocr en-US，截图 v2012-pc-03）；Esc 取消后伴随窗显示「已取消框选截屏」并带「打开日志」。
  - 日志实证（`logs\kotodeck.log`）：`screen capture request received` → `Native bridge POST /native/screen/pick done: status=ok box=[150,200,650,470]` → `image OCR finished: engine=winocr lines=2`；取消路径 `status=cancelled reason_code=cancelled`。不再静默空白。
- **伴随窗跟随（#72 ✅）**：主窗选 kirikiri 时伴随窗绑定 kirikiri true remembrance；切换主窗选 Butterfly 后再开伴随窗，绑定变为「蝴蝶汤」。
- **真实挂载 ✅**：Butterfly 抽屉关挂载 →「已零残留卸载还原 / 未挂载·以原版运行」；重开 →「已挂载非侵入式汉化补丁 / Loader 生效 · 0 原文件改动」。
- **Monmusu 大库（#76 ✅）**：重新提取 107,006 句，进度细到「正在提取地图 704/843 83%」并有阶段日志与停止任务，约 15 秒完成，任务中心同步显示百分比。
- **WebDAV（#77 失败路径 ✅ / 真实同步未验）**：填 `http://127.0.0.1:9/dav` 测试连接，出现持久报错条「WebDAV 网络连接失败: [WinError 10061]…」带关闭按钮；无真实 WebDAV 服务/账号，未验真实同步与云端快照下载。
- kirikiri 抽屉在升级后旧数据下同时出现「已提取」与「未提取/汉化覆盖」（103）；清除重建后新抽屉文案一致（仅 OCR/未提取），103 未复现，疑旧状态残留。

## 逐项判定（对照 12.24/12.25 文档）

| 项 | 判定 | 证据 |
|---|---|---|
| P0 #99 撤销导入 | 修好 | 真机：4 条测试词典导入→人工锁定→撤销，确认弹窗影响说明完整、Esc 取消、未锁定 3 条回滚、锁定保留、挂载词典同步刷新、按钮消失不可重复；VM API 层预览/过期 token 409/重复 rollback 400 一致 |
| P0 #52/#65 OCR | 修好 | 真机框选+Alt+Q+Esc+日志全链路 |
| P0 入口收口/空导出 | 修好 | VM API 400 拦截 + UI 禁用 + 真机抽屉文案 |
| P1 体检模板化 | 部分 | na 项正确，总分仍同为 90 |
| P1 计数口径 | 部分 | 词库包已拆命中/包外（17=2+15）；锁定计数实时刷新✅；QA 已检=命中条数；但导出 headline 与已汉化计数仍含未命中（108）；任务金额无真实 LLM 任务未验累计 |
| P1 状态刷新/文案 | 部分 | 提取后 STEP2 显示已提取句数；kirikiri 抽屉清除重建后文案一致（103 未复现）；前后端能力双份定义（API 不暴露能力字段） |
| P2 集合/热键/Esc | 部分 | 热键真机✅；集合 UI✅ API❌（102 深挖范围更宽）；Esc 真机逐项✅（恢复/移出/体检/撤销导入/命令面板）；删集合 API✅，UI 确认/撤销未找到入口 |
| #72 伴随窗跟随 | 修好 | kirikiri→蝴蝶汤切换实证 |
| #76 大库进度 | 修好 | Monmusu 地图级进度 |
| #77/#101 WebDAV | 部分 | 错地址/无地址/401 失败提示✅、无快照时同步按钮禁用✅；真实同步未验；无 scheme 英文错误（111） |
| 批量替换/排序/真退出 | 部分 | 批量替换❌（106 API 未注册）；名称排序真机✅；关窗到托盘✅、托盘退出桌面进程✅但后端孤儿间歇残留（105） |

## 新问题

- **102（中）空条件集合 API 仍可建**：`POST /api/library/collections {name, rules:{}}` 返回 200，集合计数=全库。UI 已拦截，但 API 层与 #79 验收不一致。复现：VM 干净库 15 款时建空 rules 集合，合集列表显示「空集合测试 15」。
  - 修复记录 [已修复 · 2026-12-26]：core/library/collections.py 仅接受实际生效的非空筛选项并校验数值条件；server/routes_library.py 不再把缺失规则转换为空规则。tests/test_c3_library_and_launch.py 覆盖空规则、未知条件、非法数值、显式 false 条件及 HTTP 拒绝，test_http_c3_endpoints 通过。
- **103（低）kirikiri 抽屉状态字样矛盾**：真机抽屉同时显示「仅 OCR / 已提取」与「未提取 / 汉化覆盖」。仅 OCR 引擎不应显示已提取。截图 v2012-pc-01。
  - 修复记录 [已修复 · 2026-12-26]：LibraryGameCard.vue、LibraryQuickDrawer.vue、DetailHeroBanner.vue 按引擎提取能力显示状态；仅 OCR 引擎不再受历史缓存句数影响而显示已提取或汉化覆盖。desktop/tests/unit/p2UxSemantics.test.ts 用 True Remembrance 旧库残留状态验证卡片、抽屉和详情，Vitest 通过。
- **104（低）体检总分模板化残留**：五种不支持挂载引擎体检同为 90 分（na 项已对，backup warn 统一扣分），分数区分度低。
  - 修复记录 [已修复 · 2026-12-26]：core/runtime/health_check.py 排除不适用检查后按适用项目计算分数，并对未检测到存档文件的项目标记 na；ProjectHealthModal.vue 展示适用项目数和评分口径。tests/test_c4_health_check.py 使用 True Remembrance 样本验证仅 OCR 适用项分数，体检模块 5 项通过。
- **105（中）托盘退出后后端孤儿进程（间歇）**：第一次托盘「退出 KotoDeck」后桌面退出、一个 server 消失，但 `kotodeck-server` PID 39164 残留并占用 logs，阻塞清数据；终止后 logs 才可移回收站。第二次托盘退出（设置持久化重启时）server 干净退出未复现。疑旧版/升级残留 server 与新桌面 sidecar 句柄不一致。复现：清数据场景下托盘退出后查进程与 logs 占用。
  - 修复记录 [部分修复 · 2026-12-26]：当前工作区包含 desktop/src-tauri/src/sidecar_lifecycle.rs，其中只有 Windows Job Object 进程树测试，尚无 Tauri Sidecar 启动/退出路径接入，也没有 core/runtime/updater.py 对旧版后端句柄的等待改动。该测试文件从独立工作树带入但尚未被模块引用，因此不能视为运行时修复。该测试在原工作树报告 cargo test --lib 4/4、cargo check --locked --offline 通过；当前工作区未复验安装包或托盘退出，PID 39164 的父进程/句柄归属仍不明，问题根因和实际修复均待完成。
- **106（高）批量替换 API 未注册**：校对页「批量替换」预览/执行均报英文 `unknown endpoint`（真机），VM `POST /api/projects/{id}/batch-replace` 404。前端 `workbench.ts` 有调用、core `dict_batch_replace.py` 有实现、server 无路由。#97 实际不可用。
  - 修复记录 [已修复 · 2026-12-26]：server/routes_memory.py 注册批量替换预览和执行路由，连接既有 core 实现，并保留锁定项保护、无效项跳过和历史撤销。tests/test_routes_projects.py API 测试通过；另以 Butterfly Soup 真实归档副本启动隔离后端和桌面端，校对页预览与执行均返回 HTTP 200，实际将 1 条译文从「测试确认词」改为「是的」。
- **107（中）封面搜索显式 query 带引擎前缀**：服务端仅 query 为空时剥前缀，显式传入原样使用；前端部分路径预填带引擎名 original_title。真机 kirikiri 搜索框样本已剥，未复现 UI 路径。
  - 修复记录 [已修复 · 2026-12-26]：server/routes_project_media.py 对显式 query 同样清理引擎前缀；新增 desktop/src/utils/metadataQuery.ts，供封面搜索和元数据搜索输入共用清理逻辑。tests/test_routes_projects.py 覆盖 kirikiri、Unity 前缀和无前缀显式查询，p2UxSemantics.test.ts 验证 kirikiri 输入框预填为 true remembrance。
- **108（中）已汉化/导出计数含未命中词条**：Witch House 导入 17 条未命中词条后 translated 0/967，但已汉化游戏数 2→3；Butterfly 导出 headline 报 17 而非命中 2。
  - 修复记录 [已修复 · 2026-12-26]：core/library/analytics.py 只把命中提取原文的词条计入已汉化统计；core/library/export_counts.py 和 core/library/packaging.py 为导出结果提供命中、额外和模板未译计数，前端导出提示使用这些字段。真实 Butterfly Soup 样本验证 2/64 命中及 15 条额外词条；Witch House 导入 17 条未命中后仍为 0/967 且已汉化游戏数不增加。子工作树报告 Python 定向测试 25 项、Vitest 20 项通过。
- **109（低）扫盘无权限静默返回 0**：代码捕获 OSError 跳过，API 无 skipped/warning，不可读与空目录同为 200 count=0（VM root 未实证权限）。
  - 修复记录 [已修复 · 2026-12-26]：core/library/identity.py 记录不可访问目录及原因，server/routes_projects.py 返回 skipped 和中文 warning，desktop/src/components/ScanModal.vue 展示警告且不再把跳过路径报告为空目录。tests/test_routes_projects.py::test_scan_permission_warning_keeps_readable_games 用 Butterfly Soup 样本目录加受控 PermissionError 覆盖全不可读和部分可读结果。当前验证通过异常注入模拟 Windows 权限拒绝，未在真实受限 ACL 目录复验。
- **110（中）停用词库包清掉原有非手动词库且无确认**：激活 workspace 包 cache=20，停用后 cache=1（仅手动锁定），原 Yes/No 与 15 条包外词条消失；前端停用无 confirm。
  - 修复记录 [已修复 · 2026-12-26]：core/library/pack_state.py 与 core/library/translation_packs.py 保存首次启用前完整词库基线并在停用时恢复，无法验证旧版基线时保留词库并提示；desktop/src/views/workbench/TranslationPacksManager.vue 停用前说明恢复范围并二次确认。tests/test_a3_translation_packs.py 使用 Butterfly Soup 真实样本覆盖 17 条基线恢复，desktop/tests/unit/translationPacks.test.ts 覆盖确认/取消及同步状态。合并后 Vitest 26 个文件 77/77 通过，Python 全量 336/336 通过。
- **111（低）WebDAV 无 scheme 英文原始错误**：`unknown url type: 'example.invalid/dav/...'` 未转中文可操作提示。
  - 修复记录 [已修复 · 2026-12-26]：core/library/cloud_storage.py 在创建 WebDAV 请求前验证 scheme、主机名和端口，缺 scheme、错误 scheme 或非法端口均返回带 http/https 示例的中文可操作提示。tests/test_routes_projects.py::test_webdav_address_error_is_actionable_before_connecting 覆盖 4 种无效地址，API 定向测试通过。


## 清除旧数据、空库与重扫（真机，01:2x-01:4x）

- 清除：`C:\software\KotoDeck` 下 `projects/cache/config/saves` 先移入回收站；`logs` 两次移动失败（被占用）。关窗到托盘后仍占用；托盘「退出 KotoDeck」后桌面进程退出，但 `kotodeck-server`（PID 39164）成孤儿继续占用 logs（105）。终止该孤儿进程后 logs 成功移入回收站。全部可恢复，未永久删除；游戏本体、Desktop 源码、测试文档未动。
- 空库：启动 v0.20.12，后端已连接，游戏库 **0 款**，空状态「游戏库还是空的，去扫描本地游戏目录吧」+「去扫盘入库」按钮，无报错（截图 v2012-pc-04-empty.jpg）。设置重置为默认（Alt+Q、Microsoft YaHei、自动挂载/字体注入开、AI 兜底关）；大模型配置重置（gpt-4o-mini、api.openai.com、Key 空、预设/模型下拉与拉取模型/测试连接按钮在）。
- 扫盘失败（#63 ✅）：填不存在目录 `D:\不存在的目录-测试63`，持久中文报错「扫盘失败：扫描目录不存在：…」。VM 侧不存在/空/文件路径均 400 中文；无权限目录 VM 为 root 未实证，代码静默跳过（109）。
- 重扫重建：`D:\Mygame` 发现 42 入库（库 40，2 条合并版本）；`D:\HSTutor-0.19.0-pc` +1（41）；`D:\Monmusu Quest! RPG(3.06)` +1（42，RGSS）；`D:\download\KotoDeck测试` 发现 15 入库（57）。**最终 57 款，与清除前一致**（截图 v2012-pc-05-rescan57.jpg）。抽查：ScarletLaw=Ren'Py、30 Days of Work=Godot、Fallen=Unity/BepInEx、HOME=Tyrano、Kirikiri True Remembrance=Kirikiri 仅 OCR、May Sky=NScripter 仅 OCR、Nothing WINDOWS=rpgmaker（#62 ✅）、Sky Above=Tyrano。封面后台刮削后多数正常（待补齐封面/译名由 39 降至 34）。
- #99 真机全流程（Butterfly，64 句）：测试词典 4 条（English/Save/Skip/Prefs）预览 4/4 命中、覆盖 2→6/64；应用并挂载，词典 17→21；Skip 人工锁定改「跳过-人工锁定99」；撤销确认弹窗写明快照 17 条、未锁定回滚、锁定保留、挂载同步、快照消耗不可重复（截图 v2012-pc-06-rollback-confirm.jpg），Esc 关闭未执行；确认撤销后 toast「已回滚至导入前快照（恢复 17 条），已保留 1 条人工锁定项，已同步刷新游戏挂载词典」，词典 21→18，English/Save/Prefs 回未翻、Skip 锁定保留，覆盖 5%（3/64），撤销按钮消失。**#99 修好。**

## 深挖多测（用户 01:32「继续多测点」；VM API + 真机）

### 计数口径（部分修好，108）
- Butterfly：total 64、已翻 2、缺 62、词库 17（含 15 条未命中内置/包外）、锁定 0。词库包导出已拆 `entries=17 / matched=2 / extra=15`；但补丁/.ntpack/TL 导出返回只报 17，MTool 报 2，口径不一致。
- 锁定实时刷新✅：锁定后立即 translated 3、locked 1、词条页 locked 同步（VM+真机 QA 锁定计数一致）。
- QA：已检=已提取且命中条数（真机 3/64、覆盖 4.69%、锁定 1 占已检 33.33%、100 分 S）；分数只代表已检质量，低覆盖也满分，易误读。
- 已汉化：官中 1+已挂载 0+有词库 1=2；导入 17 条完全未命中词条到 Witch House 后 translated 仍 0/967，但已汉化计数 2→3（108）。
- 任务金额：无真实 LLM 任务；estimate 预估 ¥0.005/实际 ¥0，字段在 queue/estimate，累计未验。

### 集合（102 未修且更宽）
- `rules:{}`/不传/null/未知键/`project_ids:[]` 均 200 且计数=全库 15；手动加入有效（不存在 ID 静默忽略）；engine=rpgmaker 含 RGSS 共 3；改 rules、删自定义集合 200、重复删 400 中文；内置集合删/改 400 中文；坏 action 落入 save 分支报「集合名称不能为空」误导。真机合集下拉计数正常（收藏 1、已挂载 1、多版本 1）；UI 未找到删集合确认/撤销入口。

### 体检（104 部分修好）
- 公式 100−error×25−warn×10，na 不扣分；不支持挂载引擎 ok2/warn1(backup)/na3=90。真机 kirikiri 体检 90 分、正常 2/需关注 1/异常 0/不适用 3，挂载项明确「不适用（暂不支持运行期挂载）」，不再写正常；Esc 关闭✅。VM 15 款 7 款 90 分，区分度仍低。

### 状态/文案/能力
- 0 句提取后字段完整，last_extract_reason 中文原因齐全（XP3/arc.nsa/PCK/.wolf/BepInEx）。
- API 不返回能力字段，卡片徽章前端按 engine 硬编码，与后端 adapter 能力双份定义；total>0 时「已提取」优先级高于仅 OCR（103 潜在成因）。
- 抽屉/列表同步✅（Butterfly 覆盖 5%、挂载状态、收藏计数重启后一致）。

### 失败路径
- WebDAV：错地址 400 中文、空地址「请先填写 WebDAV 服务器地址」、假 DAV 401 报 MKCOL/PROPFIND 失败未明说账号密码错、无快照 UI 同步禁用✅、备份后启用、同步无地址中文失败✅；无 scheme 英文原始错误（111）。真实同步未验。
- 空导出/0 句流水线复核：kirikiri/nscripter/godot/wolf/RGSS 均 400 中文。
- OCR 后端未连接重试、挂载失败推广其他引擎、Sky 启动失败报错条（#59）：本轮未构造（避免 disruptive 启动/断后端），标未验。

### 批量替换/词库包/导出/封面
- 批量替换❌（106）：真机预览与执行均 toast `unknown endpoint`，VM POST 404；前端调用、core 有实现、server 未注册路由。历史撤销本身可用、重复撤销 400。
- 词库包命名/识别✅：自定义名、.ntpack manifest 自动名、JSON source、包内 6 文件、再导入 merge 200、restore 未确认 400。
- 导出成功给路径✅：真机补丁 ZIP toast 全路径+18 条目；VM 各导出 result.out 路径字段齐全（CSV 仅 QA issues）。
- 封面搜索：API 默认 query 已剥引擎前缀；显式 query 不剥（107）。真机 kirikiri 封面搜索框预填已是 `true remembrance`（已剥），107 在该路径未复现，属代码/API 层残留。
- 两个「打开游戏目录」：已区分「打开项目数据目录（导出文件所在位置）」，但仍有「打开游戏安装目录」与「打开游戏目录」并存，文案部分改善未完全收口。

### 回归抽查
- #62 Nothing=rpgmaker✅；#64 Butterfly 卸载零残留✅（深挖清理时再次实证）；#56/#57 kirikiri/nscripter 识别+仅 OCR✅；#53 模型下拉/预设✅（无 Key 未拉取）；#54 Wolf mount skipped 中文原因✅（VM）；存档探测/备份✅（真机 Butterfly 4 文件备份、快照列表、还原确认弹窗+Esc✅，实际还原未执行；VM 备份/还原 API 全流程✅）；命令面板 Ctrl+K 搜索 Monmusu 命中、Esc 关闭✅；收藏持久化✅（重启后我的收藏 1，随后已取消收藏清理）；排序名称✅真机（列表重排），其余三种入口在未逐一真机；设置持久化✅（改 AI 兜底开→保存→托盘退出→重启仍开，随后恢复关）；热键 Ctrl+K 冲突真机拦截✅并恢复 Alt+Q；真退出：关窗到托盘✅、托盘退出桌面✅、后端孤儿间歇（105，第二次退出干净）。
- 大模型真实翻译：清数据后无已配置凭据，按纪律不用旧 Key、不索要，标未验；配置页/下拉/测试连接界面在。

## 未验项与原因

1. **真实 WebDAV 同步**：无真实服务/账号，只验失败路径与假 DAV。
2. **大模型真实翻译**：清数据后无已配置凭据；不用聊天旧 Key、不索要，只验配置界面。
3. 任务金额累计（无真实 LLM 任务）、删集合 UI 确认/撤销（未找到入口，API 已验）、排序其余三种真机逐一、存档实际还原执行（确认/Esc 已验）、OCR 后端未连接重试、挂载失败推广、#59 Sky 启动失败报错条：本轮未构造，原因见深挖章节。
4. 扫盘无权限实证：VM root 无法构造，真机未改目录权限（避免动用户数据）。

## 测试资产与清理

- 截图：`~/workspace/projects/kotodeck-test-shots/v2012-*.png`（VM 18 张）与 `v2012-pc-00/01/02/03`、`v2012-pc-04-empty.jpg`、`v2012-pc-05-rescan57.jpg`、`v2012-pc-06-rollback-confirm.jpg`（真机）。
- VM 干净数据目录 `/tmp/kd-data-v2012`（15 款样本库，含一个 API 建的空条件测试集合）；样本游戏文件未改。
- 真机清理：Butterfly 已卸载（零残留）、收藏已取消、设置恢复默认（Alt+Q、AI 兜底关）、测试词典文件已移回收站；残留：Butterfly 词库内 1 条人工锁定测试译文「跳过-人工锁定99」（未挂载无实际影响，撤销会 toggle 回导入值故保留并记录）、导出补丁 ZIP 与存档快照各一份（01:37 手动备份）。Monmusu 重新提取 107,006 句一致。旧数据五目录在回收站可恢复。
- 未改代码、未提交、未推送。

## 第二轮实施记录 · 2026-12-26

- **WebDAV [已完成 · 2026-12-26]**：新增 `scripts/verify_webdav.py`，固定依赖 WsgiDAV 4.4.1 / cheroot 11.1.2，在临时目录启动真实 HTTP WebDAV 服务与隔离 KotoDeck API。`python scripts/verify_webdav.py` 通过，使用 Butterfly Soup 真样本验证上传、下载、双向、重复同步、同名冲突保留两端原件、显式双向删除、单端删除后按方向恢复、中途 PUT 断连和重试、损坏下载拒绝与恢复、错误凭据/断网/无 scheme 中文报错、快照元数据与 SHA-256、样本不变和临时服务清理。此为本机隔离服务验收，坚果云等真实第三方服务仍待获得账号后补验。
- **首次成功向导 [已完成 · 2026-12-26]**：改动 `desktop/src/components/LibraryGuide.vue`、`WorkbenchGuide.vue`、`desktop/src/stores/firstGuide.ts`、`App.vue`、`LibraryView.vue`、`WorkbenchView.vue` 与相关工作台导出/提取组件。`desktop/tests/firstGuide.real.mjs` 用 Butterfly Soup、Witch House、Godot Pong、True Remembrance 真样本通过空库自动出现、跳过后重开、64 句提取/查看/挂载/卸载零残留/17 条 `.ntpack` 导出、RGSS 967 句离线提取、Godot 0 句和 Kirikiri 仅 OCR 能力分支、800px 窄窗无横向溢出；真实模型翻译和真实游戏窗口显示未覆盖。
- **质量与翻译记忆行动队列 [已完成 · 2026-12-26]**：新增 `core/library/quality_queue.py`、`core/library/tm_preview.py`、`desktop/src/api/qualityQueue.ts`、`desktop/src/views/workbench/QualityQueue.vue`，接入 `server/routes_memory.py` 和 `desktop/src/views/workbench/TabDict.vue`，复用 QA/记忆/词库，提供筛选、分页、定位、记忆复用、完成、忽略和重新打开。向导同一真实样本验收中在 Witch House 967 句队列实际处理完成与忽略各一条，状态计数刷新正确；数据标记随问题版本失效，避免旧判断套用到变化条目。
- **Playwright runner [已完成 · 2026-12-26]**：根因为 Playwright 在 Windows 下调用 `taskkill /T /F` 清理 webServer 被沙盒拒绝，导致 Vite 子进程和端口遗留。`desktop/playwright.config.ts`、`desktop/tests/browser/global-setup.ts` 改为 runner 进程持有预览服务并显式关闭。`npm run test:e2e` 2/2、自行退出 0；失败注入退出码 1 且端口可重绑、临时目录已清理。
- **#105/A2/A3 [部分完成]**：Windows Sidecar 通过 Job Object 接管进程树并在退出终止，`desktop/src-tauri/src/lib.rs`、`sidecar_lifecycle.rs`，`cargo test --locked --lib` 4/4，其中进程树测试确认子进程终止且无关进程存活。`core/runtime/mount_sync.py` 与 `WorkbenchView.vue` 保持失败/跳过状态显式反馈，Python 全量 338/338、Vitest 77/77；尚未用 Release 安装包反复真机验证托盘退出和真实挂载失败 UI。原生 OCR Rust 单测 4/4，含 WinRT 空图路径；未进行有真实日文/中文语言包的截图识别与桌面切换验收，语言包及安装版环境是残留条件。
- **本轮自动化汇总 [已完成 · 2026-12-26]**：Python unittest 338/338；Vitest 26 文件、77/77；Playwright 2/2；`vue-tsc + vite build` 通过；`cargo check --locked` 与 `cargo test --locked --lib` 通过（4/4 Rust 单测）。架构边界检查通过，文件规模检查通过（38 条既存/当前 >400 行提示，0 个超 500 行阻断）。
