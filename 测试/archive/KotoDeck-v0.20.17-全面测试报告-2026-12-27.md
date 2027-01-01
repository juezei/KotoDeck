# KotoDeck v0.20.17 全面测试报告（2026-12-27）

> 对象：main `227fe78` v0.20.17（Wolf 手动选语言/覆盖统计、吉里吉里抽样审计、第二款 XP3 Hxv4 跳过边界）。
> 环境：Muse VM 隔离 worktree `~/workspace/projects/KotoDeck-v2017-test`（detached 227fe78）+ /tmp 隔离数据/假后端；真实样本只读复制；破坏性操作只在隔离副本，未动用户真实数据，未改代码（worktree git 干净）。
> 子报告：hidden_files/v2017-test-A-wolf.md、v2017-test-B-kirikiri.md、v2017-test-C-regression.md（证据细节以子报告为准，附录全文）。
> 真机部分（升级 v0.20.17、实机 OCR 伴随窗、成品游戏局内）本轮未做：用户在电脑前，按流水线规矩待汇报批准后再操控真机，见「未验项」。

## 结论速览
- 自动化：Python unittest 全量 417 OK（VM skipped=14）；Vitest 31 文件 125/125；vue-tsc+vite build 通过（7.92s，--configLoader runner）。Playwright E2E 本轮 VM 缺 msedge 浏览器未能启动（2 条均 launch 失败，环境问题非产品失败，上轮为 2/2），列未验。
- 新功能主链路成立：Wolf 手动选语言（auto 实选/手选过滤/不存在语言降级明示/非法参数 400/切换统计随变/幂等/缓存不串语言）；吉里吉里真实样本与矩阵一致（695 项、25/25 KS、5,157 去重、人工抽样 20/20、审计 precision 100/100、10 窗口无漏抽）；Hxv4 整包跳过带中文提示（段/块/字节/OCR），混合包 partial 不崩不造假句。
- 广面回归无主流程回归：扫盘识别 15/15、入库 15/15，抽查提取与上轮一致（Butterfly 64 句/已翻 2、Witch House 967、kirikiri 现 5,157 句为新功能）；上轮 112–131 抽验 11 项均修好（124 代码层修好、GUI 弹窗未验）；GitHub v0.20.17 发布页 200。
- 新问题 132–144 共 13 条，最高【中】132，其余低-中/低。无高严重。

## 新问题（132 起）
- 132【中】吉里吉里审计脚本对空目录/非吉里吉里/编码写错/Hxv4-only 静默 exit 0 无输出，score 可 0/0 通过（B-1）：质量门假通过风险，跑错路径也报成功。
  - **修复记录 [已修复 · 2026-12-28]** `scripts/audit_kirikiri.py` 在无可审计文本时保留诊断并返回 2，拒绝精确率或召回率为 0/0 的评分。`tests/test_kirikiri_audit_cli.py` 实跑空目录、非游戏目录、错误编码、纯 Hxv4 与混合包，并用《True Remembrance》副本核对 25/25 KS、5,157 条去重原文。Hxv4 使用附录同构的第二段索引样本，未取得 K2 原包。
- 133【低-中】Wolf 通用进度分母含中文免送翻条目（A-1）：zh 时 missing=691 vs 待译 689（小样本 missing=1 vs 待译 0），进度永远到不了 100%。
  - **修复记录 [已修复 · 2026-12-28]** `core/library/project.py`、`wolf_extraction.py` 和桌面 `client.ts`、`usePipelineTask.ts`、卡片与流水线组件按可送翻原文计算进度。`test_wolf_extraction.py`、`wolfExtraction.test.ts` 复核 691 条中 689 条可送翻，W1 中文 534 条待译为 0，旧快照和无效缓存也纳入测试。
- 134【低-中】Wolf 备份/缩写语言目录漏入通用明文（A-2）：`English_backup`/`Chinese_old`/`Japanese.bak` 及 `chs/cht/jpn/eng` 等绕过手动选语言，所有选择下都入选。
  - **修复记录 [已修复 · 2026-12-28]** `adapters/wolf/report.py`、`adapter.py` 识别语种缩写、地区变体并排除备份目录。`tests/test_wolf_extraction.py` 回放 English_backup、Chinese_old、Japanese.bak、chs/cht/jpn/eng 等目录，多语言与仅通用选择均无混入。
- 135【低-中】Wolf 超大文件先占 400 文件额度（A-3）：400 个超大文件 + 1 个可读文件时，可读文件被上限跳过、整语 0 句。
  - **修复记录 [已修复 · 2026-12-28]** `adapters/wolf/adapter.py` 在成功读取后再占用文件额度。`tests/test_wolf_extraction.py` 放入 400 个超大文件和 1 个可读文件，实际读取 1、按大小跳过 400、因额度跳过 0，并验证坏 JSON 和真实上限。
- 136【低】Wolf 意图选「仅通用项/不存在语言」结果为 0 时旧快照 retained 锁死（A-4），只能重提有内容的语言清除。
  - **修复记录 [已修复 · 2026-12-28]** `core/library/wolf_extraction.py`、`server/routes_translate.py`、`WolfExtractionPanel.vue`、`TabPipeline.vue` 支持明确排除旧来源时发布空快照，缺失语言提供二次确认。`test_routes_translate.py`、`test_wolf_extraction.py`、`wolfExtraction.test.ts` 验证空结果、过期确认、失败与截断保护，词库保留。
- 137【低】Wolf 非对象 JSON 请求体、游戏目录被删后提取返回 500（A-5；`source_language` 非法类型本身正确 400）。
  - **修复记录 [已修复 · 2026-12-28]** `server/app.py` 拒绝非对象 JSON，`server/routes_translate.py`、`adapters/wolf/adapter.py` 检查游戏目录。`test_routes_validation.py` 和 `test_routes_translate.py` 通过 HTTP 发送数组、布尔、数字、字符串和 null，入库后移除目录再做前后台提取，均返回中文 400 并保留原快照。
- 138【低】审计窗口区域名不校验（B-2）：`openning`/`foo` 照收；重名/不可读/越界三合一报错难定位。
  - **修复记录 [已修复 · 2026-12-28]** `scripts/audit_kirikiri.py` 将区域限制为 opening、middle、branch 和兼容的 ui，分开提示重名、不可读及行号越界。`test_kirikiri_audit_cli.py` 实跑非法区域、重复窗口、越界和错误编码，核对退出码与诊断。
- 139【低】审计部分报错英文透传（B-3）：Errno/JSON/缺键/argparse 英文原文，文件当目录误报「不存在」。
  - **修复记录 [已修复 · 2026-12-28]** `scripts/audit_kirikiri.py` 为路径类型、文件读写、JSON、缺键及命令参数增加中文诊断。`test_kirikiri_audit_cli.py` 对文件冒充目录、坏审计材料、未知子命令和参数逐项核对 stderr，无英文堆栈。
- 140【低】纯空白 .ks 误报编码问题；名为 data.xp3 的目录静默忽略无 issue（B-4）。
  - **修复记录 [已修复 · 2026-12-28]** `adapters/kirikiri/decoding.py` 和 `resources.py` 将纯空白 KS 归为内容为空，并报告同名 XP3 目录。`test_kirikiri_resources.py`、`test_kirikiri_extraction.py` 验证两种异常及正常同级脚本继续提取。
- 141【低】吉里吉里 reason 中 OCR 提示重复；审计 precision 不分层（B-5）：ui 仅 1/100、choice 0/100 分母过小，指标易误读。
  - **修复记录 [已修复 · 2026-12-28]** `adapters/kirikiri/extraction.py` 去重摘要 OCR 引导。`scripts/audit_kirikiri.py` 按附录 B-5 建议保留可复验的等概率抽样，逐类列出抽中数、总数与小样本提示。`test_kirikiri_audit_cli.py`、`test_kirikiri_extraction.py` 核对 K1 四类分母和 Hxv4 单次提示。
- 142【低】scan/identify 路径参数非字符串（123/数组/true）返回 500（C-1；open 同类为 400，口径不一致）。
  - **修复记录 [已修复 · 2026-12-28]** `server/routes_projects.py` 统一校验 scan 与 identify 的路径及 path 别名。`tests/test_routes_validation.py` 通过真实 HTTP 发送 123、路径数组、布尔值、对象和空数组，均返回中文 400，合法路径可扫描。
- 143【低】scan max_depth='abc' 返回 400 英文原始 `invalid literal for int()...`（C-2）。
  - **修复记录 [已修复 · 2026-12-28]** `server/routes_projects.py` 限定 max_depth 的输入类型并提供中文整数提示。`tests/test_routes_validation.py` 验证 abc、小数、布尔、null 和数组均为 400，整数 0 与字符串 5 均为 200。
- 144【低】坏 JSON 请求体返回 400 英文原始解析错误（C-3）；附注 task/未知路由 404 英文，与项目不存在中文口径不一。
  - **修复记录 [已修复 · 2026-12-28]** `server/app.py` 给出 JSON 语法错误行列和 UTF-8 编码提示，`server/routes_system.py` 及网关统一任务、未知接口的中文 404。`tests/test_routes_validation.py` 实发 `{bad`、非法字节，核对任务详情、SSE 和 GET/POST 未知接口。

## 未验项
- 真机（待用户批准操控后补）：真机升级 v0.20.17、桌面界面实点（Wolf 语言选择/覆盖统计、Hxv4 提示呈现）、实机 OCR 伴随窗与原生 OCR 语言包（A3）、A2 真实挂载失败 UI、124 占 8765 安装版弹窗、成品游戏局内验证、Tauri 壳内 localStorage 跨重启、W1 真机多语言实样 538/549/534 复验。
- 样本缺口：真实 K2 12 包 Hxv4（本机无样本，仅 fixture 模拟）、第二款可读吉里吉里正例/patch 真实链/SCN、100 目标 recall 全量独立标注。
- 环境：Playwright E2E（VM 缺 msedge）、WebDAV 真服务商/大快照/双客户端竞态、真实付费翻译队列跳过中文、Windows 大小写路径与符号链接语言目录。

## 测试资产与清理
- 子报告与日志：hidden_files/v2017-test-{A-wolf,B-kirikiri,C-regression}.md、v2017-pipeline-watch-log.md；隔离数据在 /tmp，未动用户真实数据，样本哈希未变，隔离后端均已停。

---

## 附录 A：Wolf 子报告全文

# KotoDeck v0.20.17 子报告 A：Wolf 手动选语言与覆盖统计

- 基线：worktree `~/workspace/projects/KotoDeck-v2017-test`，detached `227fe78`，握手版本 `0.20.17`。只测不改代码，结束时 `git status` 干净。
- 隔离：真实样本只读复制到 `/tmp/kd-v2017-a/games/`；后端 `run_server.py --port 18771/18772 --data-dir /tmp/kd-v2017-a/data(3)`，`KOTODECK_DISABLE_AUTO_SCRAPE=1`，测完已停（`server_stopped=True`）。
- 样本边界：VM 内无 W1 多语言实样（在真机库），未碰真机。真实样本为 Mad Father（纯 `Data.wolf` 封包、无语言目录）与官方示例 WOLF_RPG_Editor3 散件（改名含中文/空格路径）；多语言切换用官方示例隔离副本 + 构造的 Japanese/English/Korean/Chinese 目录（每目录 2 条独有 + 1 条与通用同文），下称 multi，属构造验证、非 W1 复验。W1 的 538/549/534 未在本子任务复验。

## 结论摘要

手动选语言主链路成立：auto 按 ja>en>ko>zh 实选、手选只扫所选语言+通用项、选不存在语言降级 `unlocalized` 并在 reason 明说、非法参数 400、切换后统计随之变、重复提取幂等、词库缓存不串语言。候选问题 5 个，最高【低-中】，无高/中：通用进度分母含中文免送翻与待译口径不一致；带后缀/非常规别名的语言目录漏入通用明文绕过选择；超大文件先占 400 文件额度可挤掉可读文件；意图选空结果时旧快照 retained 锁死；非对象请求体/目录被删时 500。

## 实跑结果（通过项带数字证据）

### 定向单测
- `python3 -m unittest tests.test_adapter_wolf tests.test_adapter_wolf_language -v`：Ran 16，OK，skipped=1（官方 SampleMapA fixture 缺失）。
- 前端 `npx vitest run tests/unit/wolfExtraction.test.ts --configLoader runner`：1 文件 7/7 通过。

### 真实样本 API 实跑
- Mad Father 六种选择（auto/ja/en/ko/zh/unlocalized）均 200：`effective=unlocalized, scenes=0, ui=0, unique=0, untranslated=0, wolf_archives=1, failed_count=1`；手选语言 reason 含「未发现日/英/韩/中文目录的明文，仅扫描通用项；未读取 1 个 .wolf 封包（Data.wolf）；可使用局内 OCR 伴随窗」。
- 官方示例（路径含中文/空格）auto 两次完全一致（幂等）：`scenes=5, ui=415, unique=687, dialogue=244, choice=41, duplicate_positions=13`，来源 map 222 / common_event 63 / database 415，`untranslated=687`，项目 `total_unique=687` 对账一致；reason 为空串（见观察项）。
- 后台提取（`background:true, source_language=en`）任务 done，结果 `effective=en, localized=1`，与前台一致。

### multi 手动选语言与覆盖统计对账
基线（官方散件 687）+ 通用明文 2 + 所选语言 2 = 691。
- auto→ja、ja/en/ko 各：`unique=691, localized=2, text=2, untranslated=691`，`languages` 所选 `1/1 文件、2 条`、其余三语 `0/1、0 条`，明文 coverage `scanned 2/5、skipped_language 3`。与通用同文的语言条目不重复计数（localized 2 而非 3）。
- zh：`unique=691, skipped_localized=2, untranslated=689`；unlocalized：`unique=689, localized=0, skipped_language 4`。切回 ja 与首次 ja 数字完全一致（不串语言、幂等）。
- 恒等式全程成立：`existing+needs_review+skipped_localized+untranslated=unique_sources`；明文 `scanned+skipped_language+skipped_file_limit+skipped_size+skipped_item_limit+failed=total`；`languages.*.ui_items` 之和 = `source_counts.localized`；项目 `total_unique` = `unique_sources`（retained 时除外，见 A-4）。
- 缓存不串语言：给英文句写缓存后 en 重提 `existing=1, untranslated=690`；切 ja `existing=0, untranslated=691`（缓存仍在库 `cache_size=1`）；切 zh `existing=0, skipped=2, untranslated=689`，`GET estimate` 的 `missing_lines=689` 与 untranslated 一致。
- 文件额度按语言过滤后再算（core 实跑）：450 英文 + 10 日文，auto→ja 只扫 10、`skipped_language=450, truncated=false`；手选 en 扫 400、`skipped_file_limit=50, truncated=true`。条目上限：单文件 20005 行→`ui=20000, truncated=true, coverage.truncated=1`。
- 中文同文归属：通用浅层同文 + 深层 Chinese 同文→`text=1, localized=1, skipped=1, untranslated=1`；Chinese 同文 + 数据库同文→数据库条目胜出 `database=1, zh ui_items=0, skipped=0, untranslated=1`，不误免送翻。

### 参数与边界
- `source_language` 为 `fr`/`JA`/空串/`" auto"`/null/数字/布尔/数组/对象，前台与后台均 400 `不支持的 Wolf 源语言`；缺省→auto 200。大小写不做归一（前端只发枚举，可接受）。
- 语言目录大小写/别名：`ENGLISH`、`EN_US`、`Ja_Jp`、`zh-Hans` 均正确识别；嵌套 `English/Japanese` 按最内层判 ja、`Japanese/English` 判 en。
- 损坏 JSON 语言文件：`failed=1`，同目录好文件仍入选（en `1/2 文件、1 条`），reason 明示读取失败。超大（>2MB）语言文件：`skipped_size=1, truncated=true`，auto 仍实选 en 但 `localized=0`，reason 明示。语言目录只有图片：不入盘点，手选 en 降级 unlocalized 且 reason「未发现英文目录的明文」。
- 冒充/空：空目录 open 400「未识别出支持的游戏引擎…」；0 字节 `Data.wolf`、垃圾 `Data/BasicData/Game.dat` 均被识别为 wolf 并给出 0 句+OCR 降级 reason（见观察项）。截断 `.mps`/`CommonEvent.dat`：计 scanned、0 场景，reason「已扫描 1 个地图文件，其中 1 个未解析出对白或选项」。
- 部分失败切语言：ja 成功（2 条）后切 en（1 坏 JSON+1 好文件）→不 retained，新快照 `unique=1, failed=1`，重复提取数字不变。
- retained 保护：ja 成功后删文件再提 en（空）→`retained=true`，旧原文保留，`POST translate` 400「上次提取保留了旧快照，请重新选择来源并提取后再翻译」。

### 前端呈现（读代码判定）
- `WolfExtractionPanel.vue`：6 选项（自动/日文/英文/韩文/中文/仅通用项）恒显，说明 auto 顺序与「仅通用项」语义；展示上次请求/实际选择、去重原文/已有译文/未过校验/中文免送翻/待译、来源计数、目录扫描（scanned/total、入选条数）、文件扫描缺口（按语言跳过/超限/过大/截断/失败）、截断与封包警告、retained/已改语言提示、中文目录另存提示、reason 全文。与后端字段一一对应，无字段错位。
- `useWolfExtraction.ts`/`wolf.ts`：改语言未重提时阻断翻译并提示；中文/仅 MTool 来源需勾选确认费用；retained/待译 0 阻断；切换安装/重提后选择器回到上次请求值。0 句/无语言目录时靠 reason +「没有待译原文」降级（见观察项）。

## 候选问题

### A-1【低-中】通用进度分母含中文免送翻，与 Wolf 待译口径不一致
- 复现：multi 选 zh 提取；或仅中文目录小样本选 zh。
- 证据：multi zh `unique=691, skipped_localized=2, untranslated=689`，但项目 `total_unique=691, translated=0, missing=691`；小样本 zh `total=1, missing=1, untranslated=0, skipped=1`。`core/library/project.py:stats()` 的 `missing=total-covered` 与前端 `progressPct=translated/total`（TabPipeline/LibraryQuickDrawer）分母含中文免送翻，estimate 却为 689。
- 影响：选中文（或含中文条目）时进度永远到不了 100%、缺失数比待译多，用户以为还有活没干完，与面板「待译」打架。

### A-2【低-中】带后缀/非常规别名的语言目录漏入通用明文，绕过手动选语言
- 复现：`Data/English/a.txt` + `Data/English_backup/`、`Data/Chinese_old/`、`Data/Japanese.bak/` 各一文本，分别选 ja/zh/unlocalized。
- 证据：三目录被判通用明文（`text=3, languages` 只有 en），选 ja/zh（均不存在→unlocalized）与 unlocalized 时 3 条备份文本全部入选 `untranslated=3`；选 en 时 4 条全入。`directory_language` 对 `chs/cht/jpn/eng/kor/English (US)/English-US` 均返回 null（core 实测），同类目录也会整包按通用扫描、多语言混提。
- 影响：手动选语言的承诺被备份/旧版/别名目录绕过，可能重复付费翻译旧文本或混入错误语言；面板只显示「通用明文 N 条」，用户无从分辨。

### A-3【低-中】超大文件先占 400 文件额度，可挤掉后面的可读文件
- 复现（core）：`Data/English/` 放 400 个 >2MB 文件（字母序在前）+ 1 个正常 `zzz_good.txt`，手选 en。
- 证据：`unique=0, languages.en={total:401, scanned:0, ui_items:0}`，coverage `skipped_size=400, skipped_file_limit=1`，唯一可读文件被文件数上限跳过。根因 `adapter.py` 先 `eligible+=1` 再查大小（读取失败同理占额度）。
- 影响：大文件多的语言目录可能整语 0 句且只提示截断；W1 类 400 上限场景下覆盖被无谓浪费。先查大小/可读性再计额度即可避开。

### A-4【低】意图选「仅通用项/不存在语言」且结果为 0 时，旧快照 retained 锁死
- 复现：仅语言目录样本先提 zh（1 条），再选 unlocalized；或 ja 成功删文件后选 en。
- 证据：`retained=true`，result `unique_sources=0` 但项目 `total_unique=1`，翻译被 400 阻断，面板隐藏计数只显示 retained 警告；只能重提一个有内容的语言才能清除，用户无法主动把快照清成 0/仅通用项。
- 影响：保护误操作与尊重明确选择无法区分；纯语言目录游戏选「仅通用项」必然撞墙。属设计取舍，建议至少文案区分或给确认出口。

### A-5【低】非对象 JSON 请求体、游戏目录被删后提取返回 500
- 复现：`POST extract` body 为 `["ja"]`/`"ja"`/`null`；或 open 后删掉游戏目录再 extract。
- 证据：前者 500「服务内部处理异常…」，后者 500「找不到指定的文件或目录，请确认路径是否有效」（文案友好、状态码不对）；坏 JSON 为 400 但错误是英文解析器原文。`source_language` 本身的非法类型均正确 400。
- 影响：前端不发非对象 body，实际影响小；目录被移动/删除是真实场景，应为 400 并引导重新定位。

## 观察项（非候选问题）
- 面板来源行恒列全部六类含 0（如纯封包显示「地图 0 · 公共事件 0 · …」）：`sources` 过滤条件是 `!= null` 而后端恒给全键，信息噪音。
- `mixed_language_items` 恒为 false（只扫所选一种语言，其余 ui_items 必为 0），前端未用，属死字段；`mixed_languages` 是目录盘点口径。
- 官方示例成功提取 reason 为空串，面板无来源说明行（数字行仍在）；纯封包 0 句时翻译阻断文案「没有待译原文」与「提取到 0 句」语义略混，靠 reason 补足。
- 截断/垃圾 `.mps`、`.dat` 计 scanned 不计 failed，覆盖统计看不出文件损坏，只知未解析出对白。
- auto 优先级不看体量：1 个日文文件压过 450 个英文文件（实测），面板已明示顺序，属既定策略。
- 0 字节 `.wolf`/垃圾 `Game.dat` 即判 wolf（特征过宽），但降级文案完整，未误提文本。
- estimate 的 `missing_lines` 不含 `needs_review`（缓存已存在但未过校验），与 untranslated 一致，但重译这部分成本不在预估内（代码确证，未实跑付费路径）。

## 未验项
- W1 真机多语言实样（538/549/534、中文待付费 0）未复验：样本不在 VM，按任务不碰真机。
- 桌面真机界面实机点击/截图未验（前端为读代码 + Vitest 7/7）；OCR 伴随窗未验。
- Windows 大小写不敏感路径（如 `data/english`）在 Linux 隔离环境未验；符号链接语言目录未验。
- 真实付费翻译/重译队列对中文免送翻的实际跳过未跑（只验统计与 estimate 口径）。

## 清理
- 隔离后端（18771/18772）已停；脚本与数据在 `/tmp/kd-v2017-a/`（`probe.py`、`probe2.py`、`probe3.py`、`results.json`、`results2.json`、`games/`、`data/`、`data3/`、`core/`），可整目录删除。
- worktree 未改任何文件，`git status` 干净；未动真机与真实数据。

---

## 附录 B：吉里吉里子报告全文

# KotoDeck v0.20.17 全面测试子报告 B：吉里吉里提取与抽样审计、XP3 Hxv4 跳过边界

- 日期：2026-12-27
- 对象：隔离 worktree `~/workspace/projects/KotoDeck-v2017-test`，detached `227fe78`（v0.20.17），只测不改代码，结束时 `git status` 干净。
- 真实样本：`kirikiri-true-remembrance` 只读复制到 `/tmp/kd-v2017-b/real` 后操作；未碰真机与用户真实数据。`true.exe` SHA-256 前后均为 `d25f9083d29461e7…`（全值 `d25f9083d29461e7288e65abc2d3a05713f0605a2c31d372245bf86cef84bb9f`）。
- 第二款 K2《Sickly Days and Summer Traces》本机样本目录中不存在（只有兼容矩阵/评估文档记载），Hxv4 用与单测同构造的隔离 fixture 实跑（含 12 包模拟），真实 K2 未验，见未验项。

## 结论摘要

吉里吉里主线通过：真实样本数字与 v0.20.17 兼容矩阵完全一致，重复提取幂等，人工抽样 20/20、审计抽样 100/100 均为真剧情/UI 文本，10 处原文窗口未见漏抽；Hxv4 整包跳过、中文提示带索引段/块号/字节数/OCR 降级，混合包其余包照常提取且状态为 partial，不崩溃、不产生假句数。候选问题 5 条，最高「中」（审计脚本对空/非吉里吉里/编码写错等情况静默 exit 0，score 可 0/0 通过，质量门有假通过风险），其余为低严重度文案/校验问题。无高严重度问题。

## 实跑结果（数字证据）

### 1. 定向单测

`python3 -m unittest tests.test_kirikiri_extraction tests.test_kirikiri_kag tests.test_kirikiri_resources tests.test_kirikiri_audit tests.test_adapter_kirikiri_and_nscripter -v`

- 结果：Ran 41 tests，OK（skipped=1）。跳过的是真实样本用例（默认路径 `D:/download/KotoDeck测试` 在 VM 不存在）。
- 补跑：`KOTODECK_REAL_SAMPLES=/tmp/kd-v2017-b`（隔离副本）单跑 `test_true_remembrance_embedded_real_sample`，ok（3.09s）。即 41 项含真实样本全部通过。

### 2. 真实样本提取（core + 适配器 publish 两遍）

| 指标 | 实测 | 基线对照 |
|---|---|---|
| XP3 索引项 | 695 | v0.20.16/17 均为 695 ✓ |
| .ks 脚本 | 25，25/25 严格 utf-16-le 解码，issues=[] | 25/25 ✓ |
| 脚本分类 | story 11 / system 9 / macro 5；tjs 22，scn 0 | 矩阵一致 ✓ |
| 场景 | 3,128 | v0.20.17 矩阵 3,128 ✓ |
| 剧情位置 | 5,381（dialogue 2,537 + narration 2,844，choice 0） | v0.20.17 5,381 ✓；v0.20.16 为 5,262，差 +119 |
| 按钮提示 | 37 处 / 11 条去重（extra 4、first 4、gallery 1、setting 28） | v0.20.17 37 ✓ |
| 总位置 | 5,418 | v0.20.17 5,418 ✓ |
| 去重原文 | 剧情 5,146 + 提示 11 = 合并 5,157 | v0.20.17 5,157 ✓；v0.20.16 5,138 |
| 提取后覆盖 | total_unique 5,157，translated 0，missing 5,157（0%） | 新提取未翻译，符合预期 |
| 幂等 | 两遍 contexts/ui SHA 前缀一致（`df0daf9c…`/`fa26dd4a…`），rows/hints 哈希一致，EXE 哈希不变 | ✓ |

差异有据：+119 恰为 `#extra-` 省略号反应条目数（`“...”`43、`“...`40、`...`19 等 8 种写法），是 v0.20.17 新增补抽，非误抽膨胀；37 条按钮提示逐条核对源脚本：extra/first/setting/gallery 中全部字面 `hint=` 均捕获，gallery 其余 18 个 button 无 hint 属性、正确不出条。choice 0 与源脚本无 `[link]` 一致。对白说话人分布正常（Blackiris 931、La 540、Rook 342…），未知标签仅 snow/rain/light 等特效宏（各 ≤7 次）。

summary：`state=script, scripts=25, dialogues=5381（UI 文案为「对白及旁白」）, choices=0, dictionary=0, ui=37, reason=''`。

### 3. 抽样审计 scripts/audit_kirikiri.py

- 真实样本 sample（opening:pro.ks:1-90 / middle:ichi.ks:100-190 / branch:last.ks:1-90）：exit 0，产出 summary/source/precision/review/manifest 五件；summary 与提取一致（positions 5,418、unique 5,157、story 5,381/5,146、button_hints 37、duplicates 261、types narration 2,844/dialogue 2,537/ui 37，source/positions SHA-256 齐全）；precision 固定抽 100 个位置（按 `digest([seed,id])` 稳定排序，同句异处保留，与去重/召回窗口无关），本次构成 narration 53/dialogue 46/ui 1/choice 0。
- 口径：精确率=抽中位置逐项判定 correct 占比（分 dialogue/narration/choice/ui）；召回=人工从 source.json 原文窗口独立标注 targets 后同文件同行同类型同文本逐次消耗匹配；另有 coverage_notes（dynamic/image_text/unreadable）必填、reviewer 须标 AI/human、replay 校验 manifest 证据哈希防材料漂移。设计上分母独立、口径合理。
- score 未填 review：exit 2，中文「请标明核验者 AI 或 human」；填完（precision 100 项判 correct、1 条 opening target、coverage 三项）后 exit 0，precision 100/100=1.0，recall 1/1（`recall_below_100` 等标志位在输出中，见 B-1）。
- 参数边界（退出码）：不存在路径 exit 2「游戏目录不存在」；游戏目录内建审计目录 exit 2「请在游戏目录外新建审计目录」；OUT 已存在 exit 2（英文 Errno，见 B-3）；窗口格式错/行号 0/越界/脚本不存在 exit 2 中文（但三种错误共用一句，见 B-2）；窗口路径大小写敏感（`Scenario/Pro.ks` 报错）；无抽样数参数（固定 100，`--sample-size 0` exit 2 英文 unrecognized arguments），0/负数/超大/非数字抽样数不适用；`--seed ""` 可用 exit 0；未知子命令 exit 2 英文 argparse；score 的 OUT 不存在 exit 2 英文 Errno；review.json 坏 JSON/缺键 exit 2 英文（见 B-3）。
- 空目录、非吉里吉里目录（仅 readme.txt）、`--encoding bogus`、强制 cp932、Hxv4-only 目录：sample 全部 exit 0 且无任何 stdout 提示（见 B-1）。

### 4. Hxv4 跳过边界（隔离 fixture，构造同单测：空首段后第二段索引首块 Hxv4/14 字节）

| 场景 | 结果 |
|---|---|
| 单包 Hxv4 | scripts=[]、entries=0、0 句；issue「XP3 第 2 段索引的第 1 个顶层块为 Hxv4（14 字节），非标准索引，可能受保护，已跳过整包，可使用局内 OCR」；summary state=ocr，reason 含该提示+Alt+Q |
| 12 包全 Hxv4（模拟 K2） | 12 条同式 issue，0 脚本 0 句，reason 只展开前 2 条+「共 12 项提示，详见提取审计」 |
| 混合：data.xp3 正常 + extra.xp3 Hxv4 | 正常包提取 1 句，state=partial，reason 明示 extra.xp3 跳过 |
| 混合：patch.xp3 Hxv4 + data.xp3 正常 | patch 整包跳过、data 照常提取，state=partial 并明示（注意：patch 本应覆盖的脚本会回退旧版，靠 partial+reason 披露） |
| Hxv4 在同一索引 File 之后（第 2 块） | 整包跳过、entries=0，先前 File 也不读（与「未知顶层块可能影响整包」设计一致），提示「第 1 段索引的第 2 个顶层块」 |
| 适配器级 publish | scenes=0/ui=0/total_unique=0，state=ocr，reason 完整中文，不产生假句数 |

UI/API 呈现（读前端代码判定）：`extraction_summary.reason` 经 `projectMetadata.ts` 的 extractionReason 呈现于 TabPipeline 提取区全文（break-all 可选）、WorkbenchGuide（line-clamp-2+title）、LibraryQuickDrawer（line-clamp-3+title）、LibraryGameCard title；state=ocr 显示「本次仅 OCR」，partial 显示「已提取部分内容」。呈现层通畅，12 包时长 reason 在卡片/引导处会被截断显示但 title 与流水线页有全文。

### 5. 人工抽样

- 随机抽 20 条（seed 20261227，跨 9 个 story 文件，dialogue/narration 混合）：20/20 为真剧情文本，无代码/标签/资源路径/乱码；其中片假名串（如 `な`、`ハッツノ`）为原作记忆抹消设定原文，非解码错误。误抽样例：无。抽样精确率粗估 20/20=100%（小样本，仅粗估）。
- 审计 precision 100 条逐条目视：100/100 为真剧情/UI（ui 1 条为 setting.ks「Return to Extras Menu.」）；全量可疑扫描（含 `[`/`]`/资源后缀/纯数字）0 命中。
- 漏抽核查：10 处 .ks 原文窗口（pro/ichi/ni/san/yon/go/nana1/nana2/roku/last 各 15 行）逐行对照：可见剧情行全部提取且说话人正确，标签/注释/资源行正确排除，未见漏抽。已知不覆盖：ending/thanks/about 等 system 脚本的图片文字与 `Ver.1.04E`、title name 不提取（system 仅出按钮提示，属设计口径，审计 coverage_notes 需声明 image_text）。

### 6. 损坏输入边界（隔离副本构造，均不崩溃、中文 issue、state=ocr/partial）

| 输入 | 结果 |
|---|---|
| 截断 XP3（30 字节） | 「XP3 索引偏移越界」，0 句 |
| 假 XP3（文本改扩展名） | 「非标准 XP3 标识或版本，暂不支持」 |
| 空 XP3 | 「XP3 数据截断」 |
| 名为 data.xp3 的目录 | 静默忽略，无 issue（见 B-4） |
| 空 .ks | 「脚本内容为空」；与正常 .ks 并存时 partial、正常句保留 |
| 纯空白 .ks | 误报编码问题（见 B-4） |
| 二进制 .ks（0-255 循环） | 「无法识别脚本编码，可能是二进制数据或脚本损坏」 |
| 坏 UTF-16（BOM+孤代理） | 「脚本无法按 utf-16-le 严格解码（字节位置 0）」 |
| `\xfe\xfe` 变换流 .ks | 「引擎变换或压缩文本流暂不支持，可使用局内 OCR」 |
| 未闭合 `[link` .ks | 「跳过 1 处不完整的 KAG 结构」，0 句不崩 |
| 20 万字单行 .ks | 正常提取 1 句，不崩 |
| 不存在目录/文件当目录/空目录（read_scripts） | 「无法枚举资源目录」或空结果，summary 均给 OCR 引导 |

## 候选问题（B 编号）

### B-1【中】审计脚本空转静默 exit 0，score 可 0/0「通过」
- 复现：`sample` 对空目录、非吉里吉里目录、`--encoding bogus`、强制错误编码、Hxv4-only 目录均 exit 0 且 stdout 无一字，产出 positions=0 的审计包；随后填 review（targets=[]、precision={}）`score` exit 0，precision/recall 均为 0/0、rate=null。另 score 仅 1 条 target 也 exit 0 输出 recall 1.0（仅靠 `recall_below_100` 标志位提示）。
- 证据：本报告 §3 实测；`scripts/audit_kirikiri.py` sample/score 成功路径不校验 positions/decoded/issues，main 不打印摘要。
- 影响：审计是质量门工具，路径写错/编码写错/样本不可读时与正常完成外观无区别，易把空审计误读为已抽验；自动化调用方只看退出码会假通过。summary.json 内有 issues/零值可查，故为中而非高。
- 建议：sample 结束打印一行摘要（positions/decoded/issues 数），positions=0 或 decoded=0 时非零退出或至少 stderr 警告；score 在 precision/recall 分母为 0 时非零退出。

### B-2【低】审计窗口区域名不校验、错误原因三合一
- 复现：`--window openning:scenario/pro.ks:1-10 --window foo:...` exit 0 照单全收（区域名拼写错不报错，score 的 regions_without_targets 仍报 opening/middle/branch 全缺，易误判）；窗口重名/脚本不可读/行号越界共用一句「窗口重名、脚本不可读或行号越界」，路径大小写写错也归此句。
- 证据：§3 实测；`source_windows` 只校验 `\w+` 与行号范围，未与 REGIONS 对照。
- 影响：人工标注流程易 silently 错位，排障需猜。建议区域名限 opening/middle/branch（或明确允许自定义并在 score 报告中区分），错误分开写。

### B-3【低】审计脚本部分报错英文原文透传
- 复现：OUT 已存在 `[Errno 17] File exists`、score OUT 不存在 `[Errno 2] No such file or directory`、review.json 坏 JSON 为英文 JSONDecodeError、缺键为 `'coverage_notes'`、未知参数/子命令为英文 argparse；GAME 传文件路径报「游戏目录不存在」（文件明明存在，应为「不是目录」）。
- 证据：§3 实测；main 捕获 OSError/ValueError/TypeError/KeyError 后 `parser.error(str(exc))` 直出。
- 影响：中文用户可操作性差，与产品其余中文提示不一致。建议 OSError/JSON/KeyError 映射中文说明。

### B-4【低】两处损坏输入提示不准/静默
- 复现：纯空白 .ks（`  \n\n`）报「无法识别脚本编码，可能是二进制数据或脚本损坏」而非「脚本内容为空」（空文件则正确报空）；名为 `data.xp3` 的目录被静默忽略，issues 为空、reason 无任何线索。
- 证据：§6 实测；`decoding._decode` 空检查在 auto 双候选失败后被吞；`resources.read_scripts` 只收文件型 .xp3。
- 影响：排障误导，程度低。建议 auto 解码前先判 strip 为空；.xp3 为目录时记一条 issue。

### B-5【低】提示文案重复与抽样分层弱（观察项）
- Hxv4 等 reason 中「可使用局内 OCR」与结尾「可用 Alt+Q 打开局内 OCR 伴随窗」同句重复出现（§4 原文）；precision 抽样不分层，ui 仅 1/100、choice 0/100，分类型精确率分母过小（本次 ui 37/5,418，期望 <1），按钮提示质量实际靠 37/37 全查而非抽样。
- 影响：文案冗长；分类型指标易被误读。建议 reason 去重；审计报告注明 ui/choice 分母小或对 ui 全查。

## 未验项

- 真实 K2《Sickly Days and Summer Traces》12 包 Hxv4：本机无样本，仅 fixture 模拟（含 12 包），真实包索引形态未复验。
- 实机/桌面 UI 真机呈现：仅读前端代码判定 reason 呈现路径，未在真机点开验证（按任务不碰真机）。
- 局内 OCR 伴随窗实际显示与逐帧配对：未验（矩阵亦标待验）。
- 审计 recall 全量人工标注（100 目标）：本次只做 20 条人工抽样+10 窗口漏抽+precision 100 目视，未独立标注 100 个 recall target；矩阵 100/100 为既有 AI 核验结论，本次未复刻。
- 第二款独立可读吉里吉里正例、patch.xp3 真实覆盖链、SCN 场景：无样本未验。
- 隔离后端 HTTP API 提取路径：本次走 core/适配器直调，未起 187xx 后端（适配器 publish 已覆盖落盘与覆盖统计）。

## 清理

- 未改 worktree 代码（`git status` 干净）；探针脚本与隔离副本均在 `/tmp/kd-v2017-b/`，报告完成后删除该目录。
- 本子报告为唯一产出：`~/workspace/goals/kotodeck/hidden_files/v2017-test-B-kirikiri.md`。

---

## 附录 C：残留复验+广面回归子报告全文

# KotoDeck v0.20.17 全面测试 · 子任务 C：残留复验 + 广面 UI/API 回归

- 日期：2026-12-27；对象：隔离 worktree `~/workspace/projects/KotoDeck-v2017-test` detached `227fe78`（v0.20.17），只测不改代码，结束时 `git status` 干净（node_modules/dist 为忽略产物）。
- 环境：VM 隔离后端 `run_server.py --port 18771 --data-dir /tmp/kd-v2017-c`（`KOTODECK_DISABLE_AUTO_SCRAPE=1`），样本 `~/workspace/projects/kotodeck-test-games-download/` 只读引用，未碰真机与真实数据，破坏性坏文件只写隔离库。脚本在 `/tmp/kd_c_*.py`。
- GitHub 发布页：`curl -I https://github.com/juezei/KotoDeck/releases/tag/v0.20.17` → 200，发布页存在。

## 结论摘要

- 扫盘识别 15/15、入库 15/15，与上轮一致；抽查提取数字无回归（Butterfly 64 句/已翻 2、Witch House 967，与上轮逐字一致）。
- 112–131 抽验 11 项（112/113/114/115/123/124/125/126/127–129/130/131）：均判定修好（124 为代码层修好、安装版 GUI 弹窗未验）。
- 广面冒烟约 55 个端点调用：无主流程 500；候选新问题 3 条，均为低严重（非字符串路径参数 500、英文原始 400 两类）。
- 自动化：定向 Python `tests.test_quality_queue + tests.test_webdav` 15 项 OK（skipped=1，Witch House 样本路径用例）；Vitest 31 文件 125/125；`npm run build`（vue-tsc + vite build --configLoader runner）通过，7.92s。

## 扫盘 / 提取对照表

干净库扫盘样本根目录：`count=15, skipped=[], warning=""`；逐款 open 全部 200，列表 15 款。

| 样本 | 引擎 | 提取 total_unique/已翻 | 对照 |
|---|---|---|---|
| godot-godotpong | godot | 0/0（中文 reason：PCK v1 35 资源、二进制资源不支持反编译、建议 OCR） | 上轮 0 句中文原因，一致 |
| godot4-survivor-wuxia | godot | 0/0（PCK v4 2865 资源中文 reason） | — |
| kirikiri-true-remembrance | kirikiri | 5157/0 | 上轮 0 句仅 OCR；v0.20.16/17 新提取，专测子任务范围，此处只记录 |
| nscripter-maysky | nscripter | 0/0（中文 reason：不支持静态提取、建议 OCR 伴随窗） | 一致 |
| ButterflySoup-2.20-pc | renpy | 64/2 | 上轮 64/2，一致 |
| renpy-old-digital | renpy | 301/8 | — |
| TheCharliesTrial | renpy | 344/2 | — |
| rpgmv-3dcube | rpgmaker | 176/0 | — |
| NothingWINDOWS | rpgmaker | 201/0 | — |
| rpgvx-witchhouse | rpgmaker_rgss | 967/0 | 上轮 967，一致 |
| WordlessChristmasEve | tyrano | 0/0（中文 reason：15 个 .ks 无明文对白） | — |
| The_Sky_Above_portuguese | tyrano | 192/0 | — |
| unity-il2cpp-untrust-us | unity | 0/0（中文 reason：IL2CPP 未装 BepInEx+XUnity） | 一致 |
| unity-mono-karlson | unity | 0/0（Mono x64、未检测 BepInEx） | 一致 |
| wolf-madfather | wolf | 0/0（中文 reason：仅 .wolf 封包未读、建议 OCR） | 上轮 0 句；Wolf 语言专测子任务范围 |

## 112–131 抽验判定表

| 项 | 判定 | 证据（类型） |
|---|---|---|
| 112 队列坏标记不 500 | 修好 | API 实跑（Witch House 隔离库，先真标记 done 再逐个损坏）：mark 缺 version / mark 为字符串 / state 非法，均 200 + warnings「quality_queue.json 格式异常，已跳过损坏的标记…」，states 回 pending 967；failed_items.json / qa_report.json / google_fallback.json 为数组，均 200 + 指名文件 warning。恢复后 done=1。定向单测 test_http_damage_matrix 通过（Witch House 样本路径用例 skipped=1，本轮 API 实跑补齐）。 |
| 113 向导进度持久化 | 修好 | 代码+单测：`firstGuide.ts:16,63` progressKey 读写 localStorage；Vitest firstGuide.test.ts 7 项在全量 125/125 内通过。Tauri 壳内跨重启未验（见未验）。 |
| 114 远端坏快照隔离 | 修好 | 定向单测：test_webdav `test_skip_corrupt_files_and_report_partial_progress`、`test_same_name_corruption_or_content_change_stops_before_upload_and_delete` 通过（假后端层；真 WsgiDAV 本轮未重跑）。 |
| 115 本地坏快照报告 | 修好 | 同上 test_skip_corrupt_files_and_report_partial_progress 通过。 |
| 123 cloud-sync 400 | 修好 | API 实跑：不可达 `http://127.0.0.1:9/dav` 与无 scheme 地址，项目级 cloud-sync 与 saves/cloud/test 均 400 中文（不再 500）；单测 test_project_cloud_sync_maps_transport_failures_to_400 通过。 |
| 124 端口占用检测 | 修好（代码层） | 代码：`sidecar_startup.rs` check_available 先查 Windows 监听者（GetExtendedTcpTable listeners）再试绑，冲突中文文案指明托盘退出/资源监视器查 8765、不动占用进程，lib.rs 启动主窗口前调用。安装版 GUI 冲突弹窗、预置旧 server 占 8765 真机场景未验。 |
| 125 向导完成出口 | 修好 | 代码+单测：WorkbenchGuide.vue canFinish 时按钮「完成向导」；guideSteps.test.ts 12 项全量通过（覆盖仅 OCR/0 句/官中出口）。 |
| 126 未知引擎仅 OCR | 修好 | API 实跑：隔离库 meta engine 改 unknown_xyz / 空 / null，quality-queue 均 200、summary ocr_only=true、can_mount=false（上轮 400）；generic 为 ocr_only=false、can_mount=false。改后已恢复原 meta。单测 test_http_unknown_engine 通过。 |
| 127–129 队列计数/候选/说明 | 修好 | 单测层：qualityQueue.test.ts 3 项 + test_quality_queue 计数/记忆/安装隔离清理用例在定向 15 项内通过；本轮未做 UI 实点。 |
| 130 队列参数中文 400 | 修好 | API 实跑：page='abc'/null/true、size=[]/'x' 均 400「页码/每页条数必须为整数」；change 不存在 src 409「条目不存在或原文已移除，请刷新队列」。 |
| 131 队列/向导单测与 CI | 修好 | firstGuide/qualityQueue/guideSteps 单测存在且全量通过；`.github/workflows/ci.yml` 含 test_quality_queue 入口。 |

## 广面 API 冒烟

覆盖 projects/library/translate/queue/saves/settings/tasks/llm/ocr/update 等约 55 次调用（含非法参数、不存在 id、空体、坏 JSON、无/错 token）：

- 健康/版本：handshake 200，version=0.20.17；ping/projects/analytics/collections/settings/tasks/queue/saves/games-running/update-info/llm-presets 均 200。
- 项目子资源 entries/estimate/glossary/health/save-dirs 200；不存在项目 404 中文「项目不存在」；不存在 task 404（英文 task not found，低，见候选注）；未知路由 404 not found。
- 非法参数多数中文 400：扫盘空/不存在路径、open 空/不存在、队列 kind/state 非法、batch-replace 缺参、queue remove 缺 queue_id、saves cloud 未配置、backup/delete/restore 缺参、collections 空名、test-llm 无 Key、ocr/image 缺图、translate 无 Key、export-ntpack 空词库。
- settings 传未知键 200 且不持久化（回读无该键，过滤正常）；batch-organize 空体 200 updated=0；queue/remove 不存在 id 200 ok=false、resume 不存在 404 中文。
- 无 token / 错 token 均 401。

## 候选问题

### C-1【低】scan/identify 路径参数非字符串时 500
- 复现：`POST /api/projects/scan {"root_dir":123}` / `["/tmp"]` / `true`，`POST /api/projects/identify {"game_dir":123}` / `["/tmp"]`，均 500「服务内部处理异常…」。
- 证据：routes_projects.py scan/identify 对 body 值直接 `.strip()`，非字符串抛 AttributeError 未捕获；对照 open 同类输入 400「目录不存在：123」，scan root_dir=null 400。前端正常传字符串不触发，属 API 健壮性。

### C-2【低】scan max_depth 非整数返回英文原始错误
- 复现：`POST /api/projects/scan {"root_dir":"/tmp","max_depth":"abc"}` → 400 `invalid literal for int() with base 10: 'abc'`。
- 证据：与 130 同类（队列已修为中文），扫盘处 int() 异常原文直出。

### C-3【低】坏 JSON 请求体返回英文原始错误
- 复现：POST scan 发 `{bad` → 400 `Expecting property name enclosed in double quotes: line 1 column 2 (char 1)`。
- 证据：app.py _read_json 的 json.loads ValueError 原文直出。前端正常序列化不触发。

注（不单列）：不存在 task / 未知路由 404 英文 `task not found` / `not found`，与项目不存在中文 404 口径不一，同属低文案问题，可与 C-2/C-3 一并收口。

## 未验项

- 真机残留：A2 真实挂载失败 UI、A3 原生 OCR 语言包识别与桌面切换、实机 OCR 伴随窗框选、124 预置旧 server 占 8765 的安装版冲突弹窗、人工抽样（译文质量人工抽查）、成品游戏局内启动验证、Tauri 壳内 localStorage 跨重启、真机升级到 v0.20.17——均需真机/用户批准，本轮未做。
- WebDAV 真 WsgiDAV/真实服务商本轮未重跑（114/115 以定向单测假后端层判定）；大快照中断、双客户端竞态未验。
- 吉里吉里提取与 Wolf 手动选语言/覆盖统计为另子任务专测，本轮仅记录扫盘/提取数字。
- 前端 UI 实点（向导/队列页面操作）本轮未做，以 Vitest+build+代码判定；Playwright E2E 未跑。

## 清理

隔离后端已停（18771 无响应）；隔离数据在 /tmp/kd-v2017-c，探针脚本 /tmp/kd_c_*.py；worktree git status 干净，未改代码、未动真机与真实数据。
