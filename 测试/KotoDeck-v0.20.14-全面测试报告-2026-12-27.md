# KotoDeck v0.20.14 全面测试报告（2026-12-27）

> 对象：main `9801a03` v0.20.14（同步删除小尾巴核验：工作区 clean、无未提交改动、不升版理由成立，功能已在 v0.20.14 内）。
> 环境：Muse VM 隔离数据/假后端/本地 WsgiDAV，真实样本只读复制；破坏性操作只在隔离副本。真机升级与 #105 已补测（见「真机补测」），其余未验项单列。
> 子报告：hidden_files/v2014-test-A-webdav.md、v2014-test-B-reverify.md、v2014-test-C-guide-queue.md（证据细节以子报告为准）。

## 结论速览
- 自动化：Python unittest 338 OK（VM skipped=11；Windows 338/338）、Vitest 26 文件 77/77、vue-tsc+vite build 通过、Playwright E2E 2/2（25.6s 干净退出）。
- 第二轮新功能：首次成功向导真实流程 PASS、行动队列主流程 PASS、WebDAV 同步含同步删除/冲突停删各场景真停且幂等、官方 verify_webdav.py 全过。
- 上轮 102–111：102/103/104/106/107/108/109/110/111 修好；105 真机托盘退出两轮通过（desktop/server 均干净退出、无孤儿）；A2/A3 部分修好、真机未验。
- 新问题 112–131 共 20 条，最高【中】112，其余低/低-中。无高严重。

## VM UI/API 与真实样本
- 引擎识别真实样本 15/15（godot 样本目录名与测试期望不一致，识别本身正常）；干净库扫盘 15/15 入库；Butterfly 提取 64 句/已翻 2、Witch House 967 句；kirikiri/godot/wolf 0 句中文原因；坏扫盘路径 400 中文。
- GitHub v0.20.14 发布页存在（200）。

## 新问题（112 起）
- 112【中】行动队列标记/QA/失败文件格式异常整页 500 无自愈（C-1）：mark 缺 version/类型错/state 非法、failed_items/qa_report 非 dict 均未捕获异常，队列永久打不开只能手删文件。
  - 修复记录 [已修复 · 2026-12-27] `core/library/{quality_files,quality_queue,project}.py`、`server/{routes_translate,workbench_queries}.py` 和 `desktop/src/{api/qualityQueue.ts,views/workbench/QualityQueue.vue}` 逐条校验标记，跳过异常报告并显示中文文件名，保存前备份损坏标记，保护更高版本。`tests/test_quality_queue.py` 用 Witch House 副本提取 967 句，覆盖 27 种损坏和混合异常。`desktop/tests/firstGuide.real.mjs` 在实写标记上复现原 500，修后缺 version、字符串、非法 state 和失败、QA、Google 文件为数组共 6 次均返回 200，页面提示且保留有效忽略标记。
- 113【低-中】向导进度（已查看/已导出/曾挂载）只存内存，刷新/重启后步骤回退须重导出（C-2）。
  - 修复记录 [已修复 · 2026-12-27] `desktop/src/stores/firstGuide.ts` 按作品、安装、引擎和提取批次保存已查看、导出标签与路径、曾挂载，坏存储回退到当前会话。`desktop/tests/unit/firstGuide.test.ts` 覆盖重建 store 和换批次。`desktop/tests/firstGuide.real.mjs` 用 Butterfly Soup 副本复现旧版刷新回退，修后卸载、导出各刷新一次，已查看和曾挂载可回读，导出路径一致，包内 17 条与清单吻合。
- 114【低-中】远端一份坏快照卡住整个 WebDAV 同步且报错不指名文件，部分进度不报告（A-1）。
  - 修复记录 [已修复 · 2026-12-27] core/library/cloud_snapshots.py isolates remote snapshot failures and reports filenames and partial progress. tests/test_webdav.py covers malformed files and mixed sync (22/22).
- 115【低】本地坏快照被同步静默跳过，同步仍报成功（A-2）。
  - 修复记录 [已修复 · 2026-12-27] core/library/cloud_snapshots.py reports corrupt local snapshots per file and continues sync. tests/test_webdav.py covers local corruption (22/22).
- 116【低】时间线视图无同步删除入口，项目详情卡无删除入口（A-3）。
  - 修复记录 [已修复 · 2026-12-27] SaveTimelineList.vue, SaveSnapshotsPanel.vue, SavesView.vue and ProjectSavesCard.vue add snapshot deletion actions using shared confirmation and feedback components. saveCloud.test.ts covers cloud list/delete (11/11).
- 117【低】WebDAV 412/404 删除场景文案误导（覆盖/查地址语境）（A-4）。
  - 修复记录 [已修复 · 2026-12-27] core/library/cloud_snapshots.py distinguishes version conflict and missing remote file for 412/404; frontend feedback explains the delete result. tests/test_webdav.py covers path and version preconditions.
- 118【低】无云端快照列表/删除 UI，远端独有快照只能先下载再同步删除（A-5，后端 API 已有）。
  - 修复记录 [已修复 · 2026-12-27] SaveSnapshotsPanel.vue and SavesView.vue add cloud snapshot listing and direct deletion. saveCloud.test.ts covers list/delete (11/11).
- 119【低】远端文件名大小写不同导致同步删除假冲突（A-6）。
  - 修复记录 [已修复 · 2026-12-27] core/library/cloud_snapshots.py normalizes case when matching remote paths. tests/test_webdav.py covers case-only differences in both directions (22/22).
- 120【低】旧版 source_dir 反向假冲突（A-7）。
  - 修复记录 [已修复 · 2026-12-27] core/library/cloud_snapshots.py maps legacy source_dir paths to current snapshot paths; docs/DATA_MODEL.md documents compatibility. tests/test_webdav.py covers mixed legacy/current paths (22/22).
- 121【低】verify_webdav.py docstring 漏 Pillow 依赖，干净 venv 复现 500（A-8，开发向）。
  - 修复记录 [已修复 · 2026-12-27] scripts/verify_webdav.py documents the Pillow dependency and provides an actionable missing-dependency message. Dependency check and WebDAV tests (22/22) passed.
- 122【低】同步成功提示不报上传/下载数量；未配置 WebDAV 时同步删除按钮仍显示、点了才报错（A-9）。
  - 修复记录 [已修复 · 2026-12-27] SaveSyncFeedback.vue reports upload/download counts; cloud deletion controls are hidden when WebDAV is unconfigured. saveCloud.test.ts covers counts and configuration (11/11).
- 123【低】项目级 cloud-sync 网络失败返回 500 而非 400，与 cloud/test 不一致（B 候选）。
  - 修复记录 [已修复 · 2026-12-27] server/routes_projects.py maps project cloud transport failures to Chinese HTTP 400, matching cloud/test. tests/test_webdav.py covers the HTTP route (22/22).
- 124【低】#105 旧孤儿 server 无启动清理/端口占用检测（B 候选）。
  - 修复记录 [已修复 · 2026-12-27] sidecar_startup.rs, sidecar_lifecycle.rs and lib.rs verify listener ownership before creating the main window. Conflicts show a Chinese prompt without touching the occupying process. Real isolated listener tests passed 30/30 across five runs. Installer GUI conflict dialog remains unverified.
- 125【低】仅 OCR/提取 0 句/官中未启动时向导永远无法「完成」，只能「跳过」（C-3）。
  - 修复记录 [已修复 · 2026-12-27] `desktop/src/components/WorkbenchGuide.vue` 为仅 OCR、提取 0 句、官中未启动提供「完成向导」，运行与交付结果仍按实际状态展示。`desktop/tests/unit/guideSteps.test.ts` 覆盖三个出口、关闭向导和仍需处理的普通提取流程。
- 126【低】未知/空引擎前端默认「可挂载」与后端能力不一致，空引擎标签矛盾（C-4）。
  - 修复记录 [已修复 · 2026-12-27] `desktop/src/api/projectMetadata.ts`、`desktop/src/components/{LibraryGuide,WorkbenchGuide}.vue` 按支持列表判定挂载，空或未知引擎仅 OCR，显式 generic 显示明文扫描 / OCR。`server/route_registry.py` 在解析适配器前分发队列，`core/library/quality_queue.py` 同步降级。`guideSteps.test.ts` 与 `tests/test_quality_queue.py` 验证未知、缺失、空值和已知引擎行为。
- 127【低】队列状态下拉计数随 kind/搜索筛选变化，与类型计数口径不一致易误读（C-5）。
  - 修复记录 [已修复 · 2026-12-27] `desktop/src/views/workbench/QualityQueue.vue` 在筛选旁注明类型统计全部原文，状态统计当前类型和搜索范围。`tests/test_quality_queue.py` 和 `desktop/tests/unit/qualityQueue.test.ts` 验证切换类型、搜索和重置时的计数与提示。
- 128【低】队列记忆行不展示候选译文；QA note 缺字段显示字面 "None"（C-6）。
  - 修复记录 [已修复 · 2026-12-27] `core/library/quality_queue.py` 复用场景与说话人排序，独立返回记忆候选，跳过空 QA 说明。`desktop/src/api/qualityQueue.ts`、`desktop/src/views/workbench/QualityQueue.vue` 展示候选。`tests/test_quality_queue.py` 和 `qualityQueue.test.ts` 验证记忆命中、缺字段、定位及复用原文。
- 129【低/观察】标记完成后再编辑条目静默回到待处理无说明；旧安装 namespace 标记永不清理（C-7）。
  - 修复记录 [已修复 · 2026-12-27] `desktop/src/views/workbench/QualityQueue.vue` 说明译文、QA 或候选变化会回到待处理。`core/library/quality_queue.py` 在安装清单完整时，下一次写入前备份并清理已删除安装的标记。`tests/test_quality_queue.py` 验证版本变化、切换安装与清理，`qualityQueue.test.ts` 验证界面说明。
- 130【低】队列 HTTP page/size 类型错误返回 Python 英文原文；change 文案对「不存在」不准确（C-8）。
  - 修复记录 [已修复 · 2026-12-27] `server/routes_memory.py` 对 page/size 做整数校验并返回中文 400，`core/library/quality_queue.py` 分别提示原文不存在、当前页或筛选不匹配及版本变化。`tests/test_quality_queue.py` 实跑 HTTP 非法字符串、null、数组和 409 冲突分支。
- 131【低】队列与向导 store 无单测，真实向导脚本 Windows-only 且不在 CI（C-9）。
  - 修复记录 [已修复 · 2026-12-27] .github/workflows/ci.yml adds a portable entry for the real guide script and desktop/package.json exposes it. firstGuide.test.ts and qualityQueue.test.ts add store coverage. Full Python 353/353 and Vitest 109/109 passed. Windows-only live guide steps remain limited to Windows.

## 真机补测（2026-12-27 01:09-01:18 CST，用户授权防息屏，电脑空闲时进行）
- 应用内升级：真机 v0.20.12（57 款）设置→通用与更新，手动「检查更新」发现 v0.20.14（KotoDeck_0.20.14_x64-setup.exe），一键下载静默升级确认后自动重启，版本显示 v0.20.14、当前已是最新，游戏库 57 款完好。注：升级前页面曾显示「当前已是最新版本（v0.20.12）」（该实例启动早于发版，手动检查即发现新版，未单列问题）。
- #105 托盘退出：升级后进程仅一对 kotodeck-desktop/kotodeck-server；托盘右键「退出 KotoDeck」后两进程均消失（process.list 核对），重新启动正常、57 款完好；再托盘退出+重启一轮，仍仅一对新进程、无孤儿。#105 判定修好。预置旧 server 占 8765 场景未做（见 124）。
- 未动用户真实数据：未改设置、未挂载/卸载、未启动游戏、未填 WebDAV。

## 未验项
- A2 真实挂载失败 UI（需在真实库制造挂载失败，破坏性，未做）、A3 原生 OCR 语言包识别与桌面切换。
- 真机实机验证：启动成品游戏局内验证、WebDAV 同步删除桌面实点（真机未配置 WebDAV）、真实第三方服务商、大快照中断/超时、双客户端竞态。
- 109 真实受限 ACL 目录、103 真机抽屉视觉、Tauri 壳内 localStorage 跨重启专项、向导启动游戏/局内 OCR 框选、官中/Unity/generic 向导样本、大队列性能、预置旧 server 占 8765（124）。

## 测试资产与清理
- 子报告与日志路径见页首；隔离数据均在 /tmp，未动用户真实数据，样本哈希未变。

---

## 附录 A：WebDAV 子报告全文

# KotoDeck v0.20.14 全面测试 · 子任务 A：WebDAV 同步重点测

- 日期：2026-12-27
- 对象：`~/workspace/projects/KotoDeck` main `9801a03`（v0.20.14）
- 环境：Muse VM；只测不改代码；破坏性操作全部在 `/tmp` 隔离目录/假后端/本地 WsgiDAV，未碰用户真机与真实数据。
- 先读代码：`scripts/verify_webdav.py`、`core/library/cloud_snapshots.py`、`server/routes_saves.py`、`desktop/src/components/SaveSnapshotsPanel.vue`、`desktop/src/views/SavesView.vue`，另及 `core/library/cloud_storage.py`、`core/library/saves.py`（delete_backup/sync_cloud）、`desktop/src/api/system.ts`、`SaveTimelineList.vue`、`ProjectSavesCard.vue`、`SettingsView.vue`。

## 结论摘要

同步与同步删除主链路扎实：官方验收脚本全过；冲突停删在多种变体下都真停且两端保留；重复同步幂等；401/离线/无 scheme（#111）错误文案已是中文可操作提示。未发现高/中严重问题；候选问题均为低（个别低-中）严重程度的 UX/文案/边缘假冲突，见下「候选问题」（未定号，待主报告从 112 起编）。

## 1. 官方验收脚本实跑

样本：`~/workspace/projects` 下 Butterfly Soup（`kotodeck-test-games-download/renpy-butterfly-soup/ButterflySoup-2.20-pc`）无 `game/saves` 目录（从未在该副本存档），改用真实样本 TheQuestion 的 saves（`kotodeck-real-library/TheQuestion/game/saves`，1 个 `persistent` 文件，只读复制、脚本校验源未变）。隔离 venv `/tmp/kd-webdav-venv` 装 `WsgiDAV==4.4.1 cheroot==11.1.2`（脚本 docstring 指定版本）。

第一次运行失败：venv 缺 Pillow，`server/routes_live_ocr.py` 导入 `PIL` 失败，`/api/projects/open` 返回 500。补装 Pillow 后重跑全过（见候选 A-8）。

完整输出（EXIT=0）：

```
401: WebDAV MKCOL (401) 认证失败，请检查账号和应用密码
PASS offline, wrong credentials, missing scheme: WebDAV 网络连接失败或传输中断，请检查地址和网络后重试
SHA-256 TheQuestion 1 1d2e68ffa971397b34892cf709d2747f3c9871499c18867047ac660fe06a1836
PASS list, repeat, local deletion, download and restore
PASS interrupted PUT, retry and simultaneous upload/download
PASS conflict and explicit two-sided deletion
PASS remote deletion, corrupt download rejection and recovery
PASS source unchanged, temporary data and servers cleaned
```

脚本覆盖并通过的点：密码掩码回显不泄露、掩码密码可测连接、无 scheme 报错含 https 提示、错密码 401 中文、离线中文、上传字节一致、云端 zip 元数据无 source_dir、重复同步无动作、仅删本地后远端保留且可再下载、还原哈希一致、PUT 中断不留半成品且本地保留、双向同时上传+下载、同名冲突同步报错、冲突时同步删除停删且两端保留、正常同步删除两端都删且再同步不复活、云端单独删除后可再上传、远端截断损坏下载被拒且本地不产生坏文件、恢复后可再下载。

## 2. 额外边界深挖（隔离实测）

自写脚本 `/tmp/kd_webdav_extra.py`（core 层假后端，22 项检查 20 过、2 项为假冲突探针见候选 A-6/A-7）与 `/tmp/kd_webdav_real_extra.py`（真 WsgiDAV）。

### 2.1 同步删除冲突停删——真停

| 场景 | 结果 |
|---|---|
| 远端被改成垃圾字节（非 zip） | 冲突停删，两端保留，文案「同名快照冲突…已保留本地和云端原件。请另存副本后移除冲突项再重试。」 |
| 远端被换成另一份有效快照（官方脚本） | 停删，两端保留 |
| 同名文件在其他项目目录 | 停删 |
| 同名文件根目录+项目目录各一份 | 停删 |
| 远端已不存在 | 成功（幂等重试），本地随后删除 |
| 远端在旧版根目录布局且内容一致 | 成功删除根目录那份（带 If-Match etag） |
| 本地含 source_dir、远端为上传时清理过的副本 | 成功（`cloud_bytes` 比对，cloud_snapshots.py:63-84） |
| DELETE 时 etag 已过期（真 WsgiDAV stale etag / 假后端 412） | 报错停删，远端保留；经 `delete_backup` 时本地也保留（cloud 先删、成功才删本地，saves.py:194-202） |
| 同步删除中途下载比对时网络中断 | 报错，本地与远端都保留 |
| 未配置 WebDAV 就同步删除 | 「请先填写 WebDAV 服务器地址」，本地保留 |
| 错密码同步/同步删除（真 WsgiDAV） | `WebDAV MKCOL (401) 认证失败，请检查账号和应用密码`，本地保留 |

### 2.2 同步语义

- 本地删后远端多文件：按项目过滤同步只下载同项目多出的快照，不下载其他项目；不过滤同步则其他项目也下载（单端删除不传播、补齐缺失，符合设计且 UI 仅删本地确认文案已明示会重新下载）。
- 重复同步幂等：连续 3 次双向同步 uploaded/downloaded 均为空，总数稳定；真 WsgiDAV 重复同步同样无动作。
- 空本地+空远端：总数 0/0 正常；非法 direction 中文报错「请选择双向同步、上传或下载」。
- 云端单独删除 API：同名多项目且不给路径时停删报错，给完整路径可精确删（cloud_snapshots.py:37-44）。
- 真 WsgiDAV 上同名重复 publish：MOVE Overwrite:F 返回 412，远端原件完好、无 `.part` 残留。
- 非 WebDAV 的普通 HTTP 服务器（200 HTML）：`test()` 报「请检查服务器地址，未收到 WebDAV 目录列表」，中文可操作。

### 2.3 错误文案（#111 复验：已修复）

URL 校验（cloud_storage.py:43-56）实测全部中文同一提示「请填写含 https:// 或 http:// 的完整 WebDAV 地址，例如 https://example.com/dav/，并检查主机名和端口」：无 scheme、ftp scheme、无主机、带 userinfo、带 query、端口 0、端口 99999、主机含空格。空地址「请先填写 WebDAV 服务器地址」。云端目录 `../escape`、`a\b`、`a/../b` 均拒「请检查 WebDAV 云端目录」，中文目录名可用。
DAV 状态文案：401 认证失败查账号应用密码、403 查权限、404 查地址、412 已停止覆盖、507 空间不足，均为中文（412/404 在删除场景措辞问题见候选 A-4）。上一轮 #111（无 scheme 英文原始错误）确认已修复。

### 2.4 删除确认 UI 文案（读代码判定）

- 列表视图每行两个删除按钮：CloudOff 图标 title/aria「同步删除本地与 WebDAV 快照」、Trash2 title「仅删除本地快照」（SaveSnapshotsPanel.vue:130-146），可区分但同步删除仅图标、无文字标签，靠 hover title 发现。
- 确认框（SavesView.vue:224-245）：同步删除标题「同步删除存档快照」，正文「永久删除「{备注或id}」的本地快照及 WebDAV 上的同一份快照？两端内容冲突时会停止删除。」，确认钮「同步删除」，danger 样式——文案准确，含冲突停删说明。仅删本地正文「删除本地快照「…」？如果 WebDAV 有副本，下次双向同步会重新下载。」——准确。缺点：只显示备注/id，不显示备份时间，备注相同/为空时不易确认删的是哪一份（低）。
- 前端 API `deleteSaveBackup(snapId, syncDelete)` 正确传 `sync_delete`（system.ts:192-197）；后端仅 `sync_delete is True` 才走云端（routes_saves.py:111-117），类型严格。
- 同步中防重入：handleDelete/handleCloudSync 共用 `syncing` 标志；面板 loading 含 restoring/syncing，操作期间列表被 spinner 替代。

## 3. 候选问题（未定号；上一轮到 111，主报告从 112 起编）

### 候选 A-1（低-中，新）远端有一份坏快照会卡住整个同步，且报错不指名文件
- 复现：远端同项目目录放一份损坏 zip（如截断/垃圾字节），本地另有一份待上传新快照，执行双向同步。
- 实测：报错 `ValueError: 存档快照缺少有效元数据，请检查备份`（check_snapshot，cloud_snapshots.py:87-97，文案不含文件名）；排在它之前的上传已实际落到远端（部分进度已发生但错误响应不报告已上传/已下载了什么）；排在坏文件之后待下载的好快照本轮下不来。删掉坏文件后重试恢复幂等。
- 影响：用户只看到一句无文件名的报错，无从知道该去云端删哪个文件；每次同步都卡在同一处。

### 候选 A-2（低，新）本地坏快照被同步静默跳过
- 复现：本地备份库放一份无有效元数据的 zip，执行同步。
- 实测：不上传、不计入 local_total、无任何提示（synchronize 对 read_meta 失败直接 continue，cloud_snapshots.py:164-171），同步仍报成功。用户会以为全部已上云。

### 候选 A-3（低，新）时间线视图没有同步删除入口
- 证据：SaveSnapshotsPanel.vue:87-92 时间线 `@delete="(s) => emit('delete', s)"` 不带 syncDelete；SaveTimelineList.vue 只有单一删除按钮。时间线里删只能仅删本地（下次同步又下载回来），想永久删除必须切回列表视图。项目详情 ProjectSavesCard 则完全没有删除入口（只有同步按钮）。

### 候选 A-4（低，新）412/404 在删除场景文案误导
- 实测真 WsgiDAV：stale etag DELETE 返回 `WebDAV DELETE (412) 云端存在同名文件，已停止覆盖，请重新同步`——实际是「云端内容在比对后被改」，文案说的是覆盖语境；DELETE 不存在文件返回 `WebDAV DELETE (404) 找不到文件或目录，请检查服务器地址`——竞态下远端已被别人删时，用户会被引导去查地址（此时本地保留、重试同步删除即可成功，但文案没说）。DAVError 文案按状态码一刀切（cloud_storage.py:25-34），不分方法/场景。

### 候选 A-5（低，新）无云端快照列表/删除 UI，远端独有快照只能先下载再同步删除
- 证据：后端有 `/api/saves/cloud/list` 与 `/api/saves/cloud/delete`（routes_saves.py:148-170），前端 desktop/src 无任何调用（仅 cloud/test、cloud/sync 被用）。本地已删、只剩云端副本想清理时，界面上无路可走，只能先双向同步下载回来再同步删除，或去 WebDAV 服务商那边手动删。

### 候选 A-6（低，新）远端文件名大小写不同导致同步删除假冲突
- 复现：远端文件被改名为大写（如 SNAP1.ZIP，内容不变），本地 snap1.zip 同步删除。
- 实测：casefold 匹配到但路径比对大小写敏感（cloud_snapshots.py:52-57），报同名冲突停删。安全方向没问题（不误删），但 Windows/WebDAV 场景下用户手动改过大小写就删不掉且文案不提大小写。快照文件名由程序生成（时间戳_slug_uuid6.zip，saves.py:74-78），正常流程不会触发，故低。

### 候选 A-7（低，新）旧版 source_dir 反向假冲突
- 复现：本地是清理过 source_dir 的副本、远端是含 source_dir 的原始字节（旧版直传），同步删除。
- 实测：冲突停删。比对只认 `remote == local or remote == cloud_bytes(local)`（cloud_snapshots.py:62），反向不认。正常上传路径远端永远是清理版、下载回来的本地与远端字节一致，故仅旧版数据混用时触发，低。

### 候选 A-8（低，新，开发向）verify_webdav.py docstring 漏 Pillow 依赖
- 复现：干净 venv 只装 docstring 写的 WsgiDAV/cheroot 跑脚本，`/api/projects/open` 500（routes_live_ocr 导入 PIL 失败），脚本断言失败。补装 Pillow 后全过。真机打包环境自带 Pillow 不受影响，仅影响按文档复现验收的人。

### 候选 A-9（低，新）同步成功提示不报数量、同步删除按钮未配置时也显示
- SavesView.vue:250-260 与 ProjectSavesCard.vue:154-155 丢弃 sync 结果，toast 只说「同步完成」，上传/下载各几份无从得知（与候选 A-1 的部分进度不报告同源）。
- SaveSnapshotsPanel 同步删除按钮无条件显示，未配置 WebDAV 时点了、确认了才报错「请先填写…」（本地保留，安全）。可考虑未配置时禁用并提示去设置。

### 观察（不单列问题）
- `make_cloud_backend` 默认 remote_dir 为 `NextTrans`（cloud_storage.py:199），而设置层/前端默认 `NextTrans_Saves`（settings_store.py:122、SettingsView.vue:54）；经 API 走 load_settings 永远有值，实际不可达，仅直调 core 且不传 webdav_dir 时目录不一致。
- 删除确认框不显示备份时间（见 2.4）。

## 4. 未验项

- 真实第三方 WebDAV 服务商（坚果云等）：MOVE Overwrite:F、If-Match etag、PROPFIND etag 格式、MKCOL 已存在返回码各家有别，本轮只有本地 WsgiDAV 4.4.1 实证；服务商重定向（http→https、尾斜杠 301）时 Authorization 为 unredirected header 不随重定向转发，可能表现为 401，未实测。
- 大快照（数百 MB）上传/下载中断、超时（timeout=25s 对大文件是否够）、断点续传（无此机制，靠 .part+重试）未测；样本仅 1 文件 959B，官方脚本中断 PUT 用的是小文件。
- Windows 真机 UI 实机点击同步删除/确认框（本轮 UI 为读代码判定，未在桌面端实点）；时间线删除、未配置时按钮状态同理。
- 并发：两台机器同时同步/一台同步一台同步删除的真实竞态（本机 _cloud_lock 只串行本进程，saves.py:39,195,207）；etag 防线已用 stale etag 单点验证，未做双客户端时序实测。
- 云端目录配额满（507）、服务器 423 Locked、慢速/抖动网络下的重试体验未实测（507/423 仅文案表核对）。
- 翻译资产 WebDAV 同步（sync_project_translation）不在本子任务范围，未测。

---

## 附录 B：102-111/A2/A3 复验子报告全文

# KotoDeck v0.20.14 复验 B：#102–#111 + A2/A3（2026-12-27）

> 环境：Muse VM，仓 `~/workspace/projects/KotoDeck` main `9801a03`（v0.20.14），只测不改代码。
> 隔离数据 `/tmp/kd-v2014-b`，后端 `run_server.py --port 18765 --data-dir /tmp/kd-v2014-b`（`KOTODECK_DISABLE_AUTO_SCRAPE=1`），合成游戏目录 `/tmp/kd-v2014-b-games`（Ren'Py 3 句 + kirikiri/godot/wolf/nscripter/rgss 空目录项目）。未碰用户真机、未用真实样本库。
> 依据：上轮报告 `KotoDeck-v0.20.12-全面测试报告-2026-12-26.md` 新问题 102–111 及仓内 `测试/` 同名报告的修复记录（v0.20.13 修复轮 + 第二轮 #105/A2/A3 部分完成记录）。
> 定向单测：Python 37 项 OK（skipped=2，含 scan 权限、WebDAV 地址、显式 query、batch-replace、c3 集合、c4 体检、a3 译文包、native OCR bridge、d2 live OCR）；Vitest 3 文件 16/16（p2UxSemantics 5、translationPacks 2、liveOcrOverlay 9）。

## 逐项判定

| 项 | 判定 | 证据（实跑） |
|---|---|---|
| 102 空条件集合 API | **修好** | API 实跑：`rules:{}`/不传/`null`/未知键/`project_ids:[]`/`min_coverage:"abc"` 均 400（「请至少选择一个有效的筛选条件…空条件会匹配全部游戏」/「集合规则格式无效」）；坏 action 400「集合操作仅支持保存（save）或删除（delete）」（上轮误导文案已改）；有效 `engine:kirikiri` 200 且计数=1；显式 `favorite:false` 200（计数=全库 6，属真实条件语义）。 |
| 103 kirikiri 抽屉状态字样 | **修好**（代码+单测；真机抽屉未验） | 前端三处均先按引擎能力短路：`LibraryGameCard.vue:31-35` 不可静态提取直接「仅 OCR」（在已提取/翻译中判断之前）；`LibraryQuickDrawer.vue:72` coverageDisplay 不可提取返回 tierLabel、模板 371 行标题切「翻译方式」而非「汉化覆盖」；`DetailHeroBanner.vue:81` 同理。Vitest p2UxSemantics「True Remembrance 旧库残留句数时卡片、抽屉与详情统一仅 OCR」通过。本轮 API 侧 kirikiri 项目带旧 cache 1 条时 total_unique=0/translated=0，不再冒充已提取。 |
| 104 体检总分区分度 | **修好**（口径已改；同画像仍同分属合理） | 公式改为适用项加权 `round((100*ok+50*warn)/applicable)`，na 不扣分（`core/runtime/health_check.py:253-255`），无存档时 backup=na（不再统一 warn 扣分）。API 实跑：Ren'Py 70 分（applicable=5，executable error/font warn）；kirikiri/godot/wolf/nscripter/rgss 均 50 分（applicable=2，executable error+versions ok，其余 na）——五者同分是因为检查画像完全相同，不再是模板扣分。变体验证：kirikiri 目录放入 game.exe 后 executable 变 warn、总分 50→75，与 godot 50 拉开，区分度成立。 |
| 105 托盘退出后端孤儿 | **真机待验**（代码层已接入） | 代码层：`sidecar_lifecycle.rs` 私有 Job Object（`KILL_ON_JOB_CLOSE|BREAKAWAY_OK`），CREATE_SUSPENDED 启动→AssignProcessToJobObject→ResumeThread，assign 失败 kill 子进程；`kill()` TerminateJobObject 并等 ActiveProcesses=0（2 秒超时报错）。`lib.rs:289` Release Windows 路径 `Sidecar::spawn` 接入，`lib.rs:406-413` RunEvent::Exit 调 `child.kill()`；托盘退出走 `app.exit(0)`（329 行）会触发该路径。游戏/升级脚本经 `KOTODECK_SIDECAR_JOB=1`+CREATE_BREAKAWAY_FROM_JOB 显式脱离（process_manager.py:63），worker 留在 job 内。残留风险：①旧版/升级前已存在的孤儿 server 不在本 job 内，代码未见启动时清理旧孤儿/端口占用处理（updater.py 仅 taskkill desktop）；②BREAKAWAY_OK 下任何子进程显式请求 breakaway 即可逃逸（当前仅游戏/升级脚本）。VM 无法验 Windows 托盘退出与安装版，需真机反复托盘退出查进程/logs 占用。 |
| 106 批量替换 API | **修好** | 路由已注册（`server/routes_memory.py:71` batch-replace）。API 实跑：预览 200 matched=2/replaced=1/skipped_locked=1，预览不改 cache；执行 200，Yes「是Test」→「是替换」，锁定 No 不变；非法参数（find 空/replace null/include_locked 字符串）均 400 中文。定向单测 test_batch_replace_protects_locked_and_invalid_entries 通过（含历史撤销）。 |
| 107 封面搜索显式 query 前缀 | **修好** | 服务端 `routes_project_media.py:20` 显式 query 先过 `strip_engine_query_prefix`；core 实跑：`kirikiri true remembrance`→`true remembrance`、`unity-mono-karlson`→`karlson`、`renpy-butterfly soup`→`butterfly soup`、`godot pong`→`pong`、`wolf rpg game`→`rpg game`、`nscripter something`→`something`；单独 `Kirikiri` 保留（锚点保护）。前端 `metadataQuery.ts` cleanQueryTitle 共用清理，p2UxSemantics 检索框预填用例通过。注：`Kirikiri2 game` 不剥（前缀表无 kirikiri2），属边缘，未列新问题。 |
| 108 已汉化/导出计数含未命中 | **修好** | API 实跑：Ren'Py 项目 3 句全命中+30 条额外（17 内置+15 未命中等）时，export-patch/ntpack/renpy-tl 均返回 `entries=33, matched_extracted_count=3, extra_entries_count=30`，MTool `entries=3/matched=3/extra=0`；前端 TabExport.vue:68-72 headline 用 matched 并附「额外 N 条」。已汉化计数：另建提取 2 句、translated=0 的项目并加 17 条未命中词条，analytics `translated_games/dict_translated_games` 前后均=1 不增加（上轮 2→3 不再复现）。 |
| 109 扫盘无权限 warning | **修好**（注入式单测+API 对照；真 ACL 未验） | API：空目录 200 `count=0, skipped=[], warning=""`；不存在目录 400 中文。VM 为 root，chmod 000 目录仍可读（实跑 count=0/skipped=[]），且 nobody 用户读不到 home 下仓，无法构造真权限拒绝；改跑定向单测 `test_scan_permission_warning_keeps_readable_games`（PermissionError 注入）通过：全不可读与部分可读均返回 `skipped=[{path, reason:"没有读取权限"}]` + 含「检查读取权限」的 warning。core `identity.py:305-308` 记录 skip 原因。真机受限 ACL 目录仍未验（与修复记录自述一致）。 |
| 110 停用词库包恢复+确认 | **修好** | API 实跑：基线 cache=33 条→packs-add workspace 包激活→加包外词条 PackOnly（34 条）→packs-deactivate 200 `baseline_restored=true, preserved_manual=2, cache_size=33`，停用后 cache 与基线逐条相等、PackOnly 消失（上轮 cache 20→1 清空不再复现）。前端 TranslationPacksManager.vue:193-198 停用前 toast.confirm 说明恢复范围（无基线旧项目文案为保留词库），取消不执行；translationPacks.test.ts 确认/取消用例通过。 |
| 111 WebDAV 无 scheme 文案 | **修好**（附候选新问题，见下） | API 实跑 saves/cloud/test：`example.invalid/dav`、`https:///dav`、`ftp://…`、`https://host:bad/` 均 400「请填写含 https:// 或 http:// 的完整 WebDAV 地址，例如 https://example.com/dav/，并检查主机名和端口」；空地址 400「请先填写 WebDAV 服务器地址」；不可达 `http://127.0.0.1:9/dav` 400 中文网络失败提示。无英文原始错误。 |
| A2 挂载同步失败呈现 | **部分修好**（API/core+前端呈现已通；真机挂载失败 UI 未验） | core 注入实跑：已挂载 Ren'Py + adapter install_hook 抛 PermissionError → `sync_mounted_hook` 返回 `{action:"failed", synced:false, operation:"remount", error:"模拟挂载目录只读"}` 不抛异常、不假报成功；游戏目录缺失 → `{action:"skipped", reason:"game_dir_missing"}`。前端 TranslationPacksManager 对 activate/deactivate/delete 三路均 `notifyMountSyncFailure`：failed/skipped 时 toast.error「词库已更新，但刷新/卸载挂载状态异常：<detail>」，成功 toast 带挂载后缀（remounted/unmounted/skipped 原因/up_to_date）。本轮 110 实跑未挂载时 mount_sync=`not_mounted` 如实返回。残留：真实挂载目录只读/被占用时的安装版 UI 呈现未在真机验（与第二轮记录自述一致）。 |
| A3 原生 OCR 切换/连续 OCR 代次保护 | **部分修好**（代次保护代码+单测齐；原生 OCR 真机未验） | 连续 OCR：`useLiveOcrLoop.ts` generation 代次 + project/region 双校验 `isCurrent()`，切项目 watch 同步 stopLoop+clearResult+historyRequest++，旧请求结果/异常/finally 均被代次挡下；LiveOcrOverlayPanel 回写校对同样 generation 守卫。Vitest liveOcrOverlay 9/9，含「跨项目切换丢弃旧译文/警告/历史」「同项目暂停再启动旧异常不干扰」「项目往返旧区域列表不替换」。原生 OCR：win_ocr.rs WinRT OcrEngine 按语言包选引擎、不可用返回中文错误；core screen_ocr auto/winocr/vision 路由在，test_native_ocr_bridge+test_d2_live_ocr 定向通过。残留：真实日/中文语言包截图识别、桌面端引擎切换呈现需真机（第二轮记录自述残留）。 |

## 候选新问题（编号待主 agent 定，112 起）

- **候选（低）项目级 cloud-sync 网络失败返回 500 而非 400**：同一不可达地址 `http://127.0.0.1:9/dav`，`POST /api/saves/cloud/test` 返回 400 中文提示，`POST /api/projects/{id}/cloud-sync` 返回 **500**（文案同为中文「WebDAV 网络连接失败或传输中断…」）。无 scheme 等地址错误两路均为 400。状态码不一致可能让前端/监控把用户配置问题误判为服务端故障。复现见上 111 实跑。
- **候选（低）105 旧孤儿无启动清理**：Job Object 只管本实例 sidecar；升级前遗留的孤儿 kotodeck-server（上轮 PID 39164 场景）不在 job 内，启动路径未见旧进程/端口占用检测清理。真机验收 105 时建议连同「预置一个旧 server 占用 8765 再启动」一起测。

## 未验项

1. 105 托盘退出、A2 真实挂载失败 UI、A3 原生 OCR 语言包识别与桌面切换：均需 Windows 安装版真机，VM 只到代码+单测层。
2. 109 真实受限 ACL 目录：VM root 无法构造，以注入式单测替代。
3. 103 真机抽屉视觉：前端逻辑+Vitest 已覆盖，未开桌面 UI 截图。

## 清理

隔离后端已停（端口 18765 无响应）；数据在 `/tmp/kd-v2014-b`、`/tmp/kd-v2014-b-games`、`/tmp/kd-v2014-b-scan`，脚本 `/tmp/kd-b-test.py`、`/tmp/kd-b-test2.py`。仓内未改代码（git status 仅见他人未跟踪文件 `desktop/tests/firstGuide.linux.tmp.mjs`，非本任务产生，未动）。

---

## 附录 C：向导+行动队列子报告全文

# KotoDeck v0.20.14 全面测试 · 子任务 C：首次成功向导 + QA/翻译记忆行动队列

- 日期：2026-12-27；仓库 `~/workspace/projects/KotoDeck` main `9801a03`（v0.20.14），只测不改，`git status` 干净。
- 环境：Muse VM，隔离临时数据目录；真实样本 `~/workspace/projects/kotodeck-test-games-download/`（Butterfly Soup / Witch's House / True Remembrance / Godot Pong），未碰用户真机与真实数据。
- 新问题均为候选不定号（上一轮至 111），下文以 C-1…C-9 标识。

## 一、实跑结果（通过项）

### 1. 首次成功向导真实流程：PASS

`desktop/tests/firstGuide.real.mjs` 在 VM 等价适配后实跑通过（适配仅三处：样本目录用符号链接映射为脚本期望布局 `godot-pong/godot-godotpong` 等、Playwright `channel:'msedge'` 改内置 Chromium、`python` 改 `python3`；适配副本跑完已删，仓库无改动）。输出末行：

```
PASS: empty / skip / reopen / scan / view / mount / restore / export / offline / zero / OCR / nonempty
```

覆盖并断言通过：

- 空库自动出现向导 →「跳过向导」→ 刷新后仍关闭（localStorage `kotodeck_first_guide_v1=closed` 持久化）→「更多操作 → 首次成功向导」重开 → 扫盘入库 4 款。
- Ren'Py（ButterflySoup，可挂载）：继续向导 → 提取 64 句/本作已译 2 句 → 查看原文与译文（已查看）→ 挂载译文（loader + `nexttrans_dict.zlib` 实文件校验、条目数 >0）→ 卸载还原（文件零残留、步骤变「曾成功挂载」）→ 导出 .ntpack（路径在隔离数据目录、entries 17 与 manifest 一致）。
- RPG VX（witchhouse，离线提取）：提取 967 句；向导无「挂载译文/去导出」按钮（未译不可导出，未误导）；行动队列 UI 实操：点「完成」后状态下拉显示「已完成 1」，重置筛选后点「忽略」显示「已忽略 1」；「导入现成词典」无「应用词典并挂载」按钮（离线引擎不误导挂载）。
- Godot Pong（离线提取）：提取 0 句 → 向导无「完成向导」，不误报成功。
- Kirikiri（true-remembrance，仅 OCR）：向导明示「无法静态提取或挂载」，无挂载/提取/导出按钮；图片 OCR / 局内 OCR 伴随窗入口在；800×600 下向导条无横向溢出；无「完成向导」。
- 新开页面（库非空 + 已跳过）：向导不出现；全程无 pageerror；样本文件哈希跑前跑后一致（未污染样本）。

代码核对：步骤逻辑在 `WorkbenchGuide.vue:24-88`（入库→提取→查看/翻译→挂载/导出，`delivered=reviewed && (exported||mountedTranslation)`）；`guideExtractionKey`（`firstGuide.ts:15-17`）含 `last_extract_at+fingerprint`，重新提取后旧查看/导出记录失效，符合注释意图；`LibraryGuide.vue:15-19` 继续向导按能力分流（官中/不可静态提取→overview，其余→pipeline）；跳过/重开入口文案互相指引。

### 2. 行动队列 API/core 隔离实跑：主流程 PASS

自写探针（`/tmp/kd_queue_probe.py`，真实 `Project`+`quality_queue`+`record_to_translation_memory`，隔离 `PROJECTS_DIR`）构造 9 句去重原文（QA+已译、失败未译、记忆未译、锁定已译、机翻已译、纯已译、纯未译、失败文件残留但已译、锁定未译+有记忆），结果：

- 标签与计数正确：`counts={failed:1, qa:2, memory:1, untranslated:4, locked:2, google:1, translated:5}`，覆盖 5/9=55.56%；纯已译句在 `kind=all` 时排除（total 7），`kind=translated` 时含全部 5 句；已译句的残留失败记录不再打 `failed` 标签；锁定句不打 `google`/`memory` 标签；QA 报告中不在提取结果里的孤儿 issue 不计数；重复原文去重。
- 各 kind 筛选、原文/译文搜索（大小写不敏感）、分页钳制（page 999→末页、-3→1，size 0/-5→1、9999→200）均正确。
- 完成→回读 `states={pending:6,done:1}`；重复提交旧 previous → `StalePreview 条目已变化`（409）；完成→忽略（API 允许，UI 不提供）、忽略→重新打开、已 pending 再 reopen 均 ok 且回读一致；标记落盘 `quality_queue.json`（namespace=项目+安装+引擎的 digest）。
- 不存在 src / 行不在当前页 → `StalePreview 条目已移出当前页，请刷新队列`（409）；非法 target/kind/state 筛选 → ValueError（400）。
- 版本失效：标记完成后改译文或改 QA detail，该句自动回到 pending（防旧标记掩盖新问题，设计如此，见 C-7 观察）；切换 `active_installation_id` 后标记隔离（新 namespace 全 pending），切回恢复。
- 空项目 + kirikiri：total 0、coverage 0、`ocr_only=True, can_mount=False` 正确。
- HTTP 层（`routes_memory.py:51-65` 假 handler 实测）：正常 200；`change` 非 dict、kind 非法 → 400 中文提示；change src 类型错误 → 409。

## 二、候选问题（不定号）

### C-1 【中】队列标记/QA/失败文件格式异常时整页队列崩溃（未捕获异常 500），无自愈

- 复现（探针实测）：`quality_queue.json` 中某条 mark 缺 `version` 键 → `KeyError 'version'`；mark 为字符串 → `TypeError`；mark.state 为非法值且 version 匹配 → `KeyError 'bogus'`；`failed_items.json` 为 list → `AttributeError: 'list' object has no attribute 'get'`；`qa_report.json` 为 list → 同样 AttributeError。经 HTTP handler 实测 KeyError 直接未捕获上抛（500），队列整页不可用。
- 证据：`core/library/quality_queue.py:18-24`（`_read_marks` 只校验顶层 version/marks 类型，不校验每条 mark 结构）、`:98-102`（`mark["version"]`/`mark["state"]` 裸索引、`states[current]+=1`）、`:56-57,75`（failed/google/report 默认 dict 未校验）。对照：顶层格式异常有友好中文报错，坏 JSON 是 ValueError 子类走 400 但报英文原文 `Expecting property name...`。
- 影响：文件被手改、旧版本残留或写入中断后，行动队列永久打不开且无修复入口，只能手动删文件。建议逐条校验 mark 并跳过/隔离坏条目，failed/google/report 非 dict 时按空处理或明确报错。

### C-2 【低-中】向导进度（已查看/已导出/曾挂载）只存内存，刷新或重启应用后步骤回退

- 证据：`desktop/src/stores/firstGuide.ts:20-22` `viewed/exportsByExtraction/mountedByExtraction` 为内存 Set/Map，只有 active/closed 写 localStorage（:29,39，全仓 grep 确认无其他持久化）。
- 复现路径：离线引擎已译若干句 → 向导里导出 .ntpack（delivered）→ 刷新页面/重启桌面端 → 导出记录与路径丢失，向导回到「第 4 步 · 导出译文包」，必须重新导出才能点「完成向导」；挂载后卸载的「曾成功挂载」同样丢失（仍挂载状态靠 `hook_installed` 不受影响）；未译仅查看过原文的「已查看」丢失（已译 >0 时 reviewed 不受影响）。
- 影响：首次用户中途关应用再回来，向导像没做过最后一步。建议把三类记录按 extractionKey 持久化到 localStorage。

### C-3 【低】仅 OCR / 提取 0 句 / 自带官中未启动时向导永远无法「完成」，只能「跳过」

- 证据：`WorkbenchGuide.vue:35` `finished = official ? running : !ocrOnly && delivered`；OCR 游戏按向导用完伴随窗、官中游戏看完提示，按钮仍是「跳过向导」（真实测试亦断言 OCR 无「完成向导」）。语义上用户是完成了向导却只能点跳过，且下次重开仍从头。建议 OCR/官中路径给「完成向导」出口。

### C-4 【低】未知/空引擎时前端默认「可挂载」，与后端能力不一致；空引擎标签自相矛盾

- 证据：`desktop/src/api/projectMetadata.ts:121-124` 非黑名单的任意非空 engine 一律 `canMount/canStaticExtract=true, tierLabel=可挂载`；后端 `get_adapter('unknown_xyz')` 抛 ValueError，队列 summary 直接 400（探针 HTTP 实测）。engine 为空时前端走 generic：`canStaticExtract=true` 但 `tierLabel=仅 OCR`，`WorkbenchGuide` 的 `ocrOnly=false` 却显示明文扫描步骤，LibraryGuide 显示「明文扫描 / OCR」。
- 影响：meta 引擎字段异常/旧数据导入时，向导误导用户去提取/挂载，队列页直接报错。正常识别入库的引擎都在已知集合内，故低。

### C-5 【低】状态下拉计数随 kind/搜索筛选变化，与类型计数口径不一致，易误读

- 证据：`quality_queue.py:82-101` `states` 在 kind/query 过滤之后、state 过滤之前统计；`summary.counts` 为全量。探针实测：`kind=qa` 时 states={pending:1,done:1}，`kind=all` 时 {pending:6,done:1}。UI（`QualityQueue.vue:72-75`）把 states 直接标在「待处理/已完成/已忽略」选项上，用户切类型后「已完成」数字变化，像标记丢了。建议 states 改全量统计或在 UI 注明为当前筛选内计数。

### C-6 【低】记忆行不展示候选译文；QA note 在 detail/category 缺失时显示字面 "None"

- 证据：探针中 memory 行 `dst=''`、`note=''`，队列里看不到可复用的译文内容，必须点「复用记忆」跳走才知道值不值得复用（`quality_queue.py` 未把 memory_hits 的 dst 带进 items）。QA issue 无 detail 且无 category 时 note=`'None'`（`:113` `str(i.get("detail") or i.get("category"))`）；现行 QA 生成器每条都带 detail（`core/translation/qa.py:67-117`），仅旧/手改报告触发。

### C-7 【低/观察】标记完成后再编辑译文或 QA 变化，条目静默回到待处理；旧安装 namespace 标记永不清理

- 探针实测：done 后改 dst 或 QA detail → pending（version 设计，防旧标记掩盖新问题，本身合理），但 UI 无任何说明，用户修完一句回来发现「已完成」数变少、条目重现，易以为标记丢失。`quality_queue.json` 按安装 namespace 累积，切换/删除安装后旧 namespace 标记成孤儿永不回收（文件只增不减，量级小）。

### C-8 【低】HTTP 层 page/size 类型错误返回 Python 英文原文；change 只能作用于当前页/当前筛选内的行

- 探针实测：`page:'abc'` → 400 `invalid literal for int() with base 10: 'abc'`；`page:null/size:[]` 类似英文。前端正常传参不触发，仅 API 健壮性/文案问题。`quality_queue.py:116-128` change 仅在当前分页 batch 内匹配，不存在/被筛选排除/不在本页统一报「已移出当前页」409，文案对「不存在」不准确；UI 正常路径（当前页点击）不受影响，真实测试已验证。

### C-9 【低】测试覆盖缺口：队列与向导 store 无单测，真实向导脚本 Windows-only 且不在 CI

- `desktop/tests/unit/`、`tests/` 均无 quality_queue/firstGuide 用例（grep 无命中）；`firstGuide.real.mjs` 默认样本路径 `D:/download/KotoDeck测试`、强制 Edge channel 与 `python` 命令，`desktop/package.json` scripts 与 `.github/` 均未引用，靠手动在 Windows 跑。本轮在 VM 适配后可跑通，建议把适配（chromium/python3/样本路径参数已有）固化并纳入可选 CI，队列 core 补单测（本探针场景可直接转）。

## 三、未验项

- Tauri 桌面壳内 localStorage 跨应用重启持久化（本轮为 Web preview + Chromium；C-2 的内存丢失在壳内同样成立，active/closed 持久化未在壳内验）。
- 向导「启动游戏/启动原版」实际拉起游戏、局内 OCR 伴随窗实际框选识别（VM 无 Windows 游戏运行环境；真实脚本只断言按钮存在）。
- 自带官中（official_zh）向导路径、Unity 挂载提示（BepInEx/XUnity）、generic 明文扫描向导：无对应样本，未实跑，仅代码核对。
- 行动队列 UI 的分页翻页、搜索框、重新打开按钮、定位校对/复用记忆跳转：API/core 已实跑，UI 仅真实脚本覆盖完成/忽略两步。
- 大队列（万级原文）下队列加载性能与 `memory_hits` 全量扫描耗时；并发双击/多窗口同时 decide 的竞态（UI 有 busy 守卫，未实测）。
- 标记文件写入中断（save_json 原子性）与 C-1 的实际触发概率，未做断电模拟。
