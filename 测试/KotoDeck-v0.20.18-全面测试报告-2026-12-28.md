# KotoDeck v0.20.18 全面测试报告（2026-12-28）

> 对象：main `d5f9610` v0.20.18（入库封面与中文译名专项，上一版 v0.20.17 `227fe78` 问题 132–144 未修）。
> 环境：Muse VM 隔离 worktree `~/workspace/projects/KotoDeck-v2018-test`（detached d5f9610）+ /tmp 隔离数据；真实样本只读；破坏性操作只在隔离副本，未改代码（worktree git 干净）。真机 niliu 安装版由 v0.20.15 一键静默升级到 v0.20.18 实机验证（见下）。
> 子报告：hidden_files/v2018-test-A-identity.md、B-cover-title.md、C-reverify.md（证据细节以子报告为准，附录全文）。
> 专项对照：桌面 KotoDeck\测试\KotoDeck-入库封面与中文译名专项研究.md 逐项修复记录（多为部分修复）与自报数字独立复跑核验，不照单全收。

## 结论速览
- 自动化独立复跑：Python unittest 全量 451 tests OK（VM skipped=13，即 438 通过 + 13 跳过；自报 451/451 为 Windows 口径，VM 跳过项不算失败）；Vitest 31 文件 125/125、vue-tsc+vite build 通过 1762 模块，与自报一致；`bump_version.py --check` 六处版本均为 0.20.18。Playwright E2E VM 缺 msedge 2 条 launch 失败（环境问题，自报 2/2 未在 VM 复现），列未验。cargo check VM 无 Rust 工具链未复跑。
- 专项修复记录主体属实：冲突候选挡自动写入（同 RJ 异 AppID、本篇 vs FD/续作、互斥双 RJ、精确同名无旁证降 needs_confirm、DLsite 后台冲突 upgraded=0、封面回退只遍历已核验候选）；名称库同名不同 RJ/社团分离、8 线程并发分离、污染行双向无法自动填图/译名；封面选源/回退/Bing 编号+CDN+主图路径核对（12 例拒绝）、完整解码拒坏图保旧图、手选保护、批量候选自报 manual 无法绕过、批量撤销逐字节恢复（SHA256 一致）；官译来源、社区名只入别名、机翻不回灌、手工清空不被自动填充。
- 专项残留逐项确认仍在：旧库冲突清单未实现、编号逐字段出处与跨商店发行版关联缺失、卡片方向与标题可见性排序未做、图片用途/发行版/来源条目 ID 无独立字段、社区惯用名实际用法证据与地区偏好/转载去重未做、标注集召回/精确率/覆盖率未测、桌面证据交互未扩展。多属「只是没做」不直接误写，但使错图/错名难发现；真正会误写/覆盖的是新问题 145、150 等竞态与归并侧缺口。
- 问题 132–144 逐条实跑复验：13 条全部仍复现，无一修复（v0.20.18 未触 Wolf/吉里吉里审计/scan 路由，判定为实测非 diff 推断，证据见附录 C）。本轮 Codex 修复须含 132–144。
- 广面回归无主流程回归：扫盘 15/15、入库 15/15、15 款提取与上轮一致（Butterfly 64/2、Witch House 967、kirikiri 5157）；API 冒烟均 200、无 token 401；GitHub v0.20.18 发布页 200。
- 真机：安装版 v0.20.15 设置页发现 v0.20.18，一键下载静默升级成功、自动重启，设置页确认「KotoDeck v0.20.18，当前已是最新版本」，设置保留。真机 `C:\software\KotoDeck\projects` 为空、游戏库为空属实，故封面/译名卡片实际显示无样本可抽查，列未验；OCR 伴随窗与局内验证同样无游戏样本未做。
- 新问题 145–156 共 12 条，最高【中】145 与 150，无高严重。

## 新问题（145 起）
- 145【中】批量入库精确同名+同引擎无社团/编号旁证静默 auto_merge 归并（A-1）：同名不同社团作品被吞为已有作品新版本，封面/译名/编号套到新安装；刮削侧已修、安装归并侧未修，单开有 need_confirm 兜底、批量路径没有。
  - **修复记录 [已修复 · 2026-12-28]** `core/library/identity.py`、`merge_guard.py`、`server/routes_library.py`、`ScanModal.vue` 收紧标题及标题型指纹的归并条件，检查社团、内部原名与版本，证据不足转待确认。`test_installation_identity.py` 用同名不同社团 Moon、Prey 两发行版和 Karlson、Untrust Us 真实副本走 HTTP 批量入库，确认前未吞并或继承资料。
- 146【低-中】编号多义（多项目同 RJ、RJ 与 AppID 分指两项目）静默无匹配且不进待确认，批量静默新建重复项目（A-2）。
  - **修复记录 [已修复 · 2026-12-28]** `merge_guard.py`、`identity.py`、`routes_projects.py`、`routes_library.py`、`InstallationCandidates.vue`、`VersionMatchModal.vue`、`ScanModal.vue` 列出所有编号归属并要求选择。`test_installation_identity.py`、`installationIdentity.test.ts` 核对重复 RJ、重复 AppID、双号分指、选中项目已删除，确认前零新建、零归并。
- 147【低-中】自动补全 patch 只写 rj_code，不回写 steam_app_id/external_ids（A-3）：项目 AppID 长期为空、直查不触发、名称库学不到，编号沉淀断裂。
  - **修复记录 [已修复 · 2026-12-28]** `metadata_selection.py`、`scrape_matcher.py`、`batch_scrape_helpers.py`、`metadata_scraper.py`、`title_translator.py`、`routes_project_media.py` 汇总已核验编号，写入 steam_app_id 与 external_ids，识别旧映射并拦截冲突。`test_metadata_recorded_samples.py`、`test_catalog_candidates.py` 回放《洗脳学園》RJ318008 / 3773380，验证无图无译名时重开项目、名称库反查、Steam 直查、人工清空与迟到冲突。
- 148【低】手动搜索排序仍把精确同名无旁证标 same/90（A-4），与 evaluate 待确认口径矛盾，易误导手选（不自动写）。
  - **修复记录 [已修复 · 2026-12-28]** `scrape_matcher.py`、`batch_scrape_helpers.py` 让手选和自动补全共用核验结果，`ProjectMetadataLookup.vue`、`CoverScrapeGallery.vue` 展示原因。`test_installation_identity.py`、`installationIdentity.test.ts` 验证 Moon、HOME 无旁证为 uncertain/79，并覆盖第六条之后的冲突。
- 149【低】旧库污染行无冲突清单、lookup 隐藏第二 RJ（A-5），人工预览仍可见污染候选（自动路径已挡）。
  - **修复记录 [已修复 · 2026-12-28]** `catalog.py`、`catalog_identity.py`、`catalog_candidates.py`、`routes_library.py`、`routes_project_media.py`、`CatalogConflicts.vue` 增加冲突清单并隔离多义记录，采用前复查。`test_metadata_recorded_samples.py`、`test_catalog_candidates.py` 回放《ヒプノワーカー》RJ01362137 混入 RJ01738056，清单列出两号，双向查询和人工候选排除污染行，预览后污染也拒绝采用。原行留存供核对。
- 150【中】旧入口 analytics.batch_scrape_projects 批量撤销抹掉手工清空标记（B-1）：撤销后 title_zh_kind manual→None，下轮自动填充可重写译名；新 batch_scrape 路径保护成立、旧入口不一致，路由仍在。
  - **修复记录 [已修复 · 2026-12-28]** `analytics.py`、`batch_scrape.py`、`batch_scrape_history.py` 共用实际写入补丁生成撤销快照，兼容旧快照夹带的手工清空。`test_batch_cover_recovery.py` 通过旧 HTTP 后台入口暂停封面下载、手工清空译名、恢复下载并撤销，再次补全后仍为空且 kind/source 均为 manual。
- 151【低】迟到 manual 封面下载无 expected_cover 校验，覆盖等待期间更新的手选图（B-2）。
  - **修复记录 [已修复 · 2026-12-28]** `metadata_scraper.py`、`cover_storage.py` 在提交前核对下载起点的封面和最后一次手选请求。`test_batch_cover_recovery.py`、`test_cover_submission.py` 交错两次手选下载、粘贴和缩略图请求，迟到结果无法覆盖新图。
- 152【低】本地根目录 sample/preview 图自动作封面（B-3），与「样片只供画廊选择」不一致。
  - **修复记录 [已修复 · 2026-12-28]** `cover_storage.py`、`cover_extractor.py`、`asar_probe.py` 在自动选图时排除样片和截图。`test_batch_cover_recovery.py` 验证根目录 sample、preview、img_smp、混合关键词、仅样片时图标回退和手动选择，并回放 TheCharliesTrial 标题图副本。
- 153【低】乱序撤销部分恢复（别名残留）且批次被消费不可重试；restored=0 也标记 undone（B-4）。
  - **修复记录 [已修复 · 2026-12-28]** `batch_scrape_history.py` 按写入时间和字段依赖阻止乱序撤销，按记录保存重试状态；`BatchScrapeModal.vue`、`batchScrape.ts` 显示失败原因。`test_batch_cover_recovery.py`、`batchScrapeQueue.test.ts` 验证同秒 A/B 逆序恢复、写入中拦截、零恢复后补回旧图、部分失败仅重试剩余项及双编号保护。
- 154【低】隐藏检索词手工编辑无保护：生成竞态覆盖手工值、主动清空下轮回填（B-5）。
  - **修复记录 [已修复 · 2026-12-28]** `search_title_helper.py` 在项目锁内复查检索词，`routes_project_media.py` 保存 manual 清空标记，`ProjectInfoModal.vue`、`DetailOverviewTab.vue` 仅提交改动过的译名和检索词。`test_routes_validation.py`、`searchAndCoverEnhancements.test.ts` 覆盖单条、批量和 LLM 等待中通过 HTTP 编辑、清空后重开及仅保存其他字段。
- 155【低】名称库不保存译名 kind/source（B-6），用户选本地候选时以 manual 写入无出处。
  - **修复记录 [已修复 · 2026-12-28]** `storage_migration.py`、`catalog.py`、`catalog_candidates.py`、`batch_scrape.py`、`scrape_matcher.py`、`routes_project_media.py`、`TitleProvenance.vue` 将译名性质、来源和证据贯通学习、预览、采用和展示。`test_catalog_candidates.py`、`catalogProvenance.test.ts` 回放 Bangumi 146598、Steam 3773380，核对 v1→v2 备份、失败回滚与并发重开。缺乏历史证据的译名显示未知。
- 156【低】DLsite 官译保留【日文版】发行版前缀；manual 封面文件丢失后自动修复被保护堵死、每轮重复刮削（B-7）。
  - **修复记录 [已修复 · 2026-12-28]** `metadata_scraper.py` 在同号核验后去掉官译发行版前缀。`cover_storage.py`、`cover_extractor.py`、`dlsite_cover_upgrader.py`、`routes_library.py` 仅在手选文件存在时保护封面。`test_scraper_title_provenance.py` 回放 RJ01055128 简繁响应，`test_batch_cover_recovery.py` 验证缺图本地及在线修复、下载期间原图重现时保留原图。

## 未验项
- 真机：封面/译名卡片实际显示抽查（真机游戏库为空无样本）、桌面待确认预览呈现与手选、实机 OCR 伴随窗与原生 OCR 语言包、成品游戏局内、124 占 8765 安装版弹窗、Tauri 壳内 localStorage 跨重启。
- 在线与样本：Steam/DLsite/Bangumi/VNDB/月幕/Bing 实时响应（本轮全 mock/记录回放）、真实库覆盖率、标注集召回/精确率/覆盖率、旧库真实污染规模、社区惯用名实际用法证据。
- 环境：Playwright E2E（VM 缺 msedge）、cargo check（VM 无 Rust）、WebDAV 真服务商/大快照/双客户端竞态、多进程并发写锁、动图封面桌面渲染。

## 测试资产与清理
- 子报告与日志：hidden_files/v2018-test-{A-identity,B-cover-title,C-reverify}.md、v2018-pipeline-watch-log.md；隔离数据在 /tmp，未动用户真实游戏数据（真机仅升级应用本体、只读查 projects 目录），隔离后端均已停，worktree git 干净。

---

## 附录 A：身份核验与名称库子报告全文

# KotoDeck v0.20.18 子任务 A：入库身份核验与名称库专项核验

- 基线：隔离 worktree `~/workspace/projects/KotoDeck-v2018-test`，detached `d5f9610`（v0.20.18）。只测不改代码；实跑均在该目录与 `/tmp` 隔离数据，未动用户真实数据。
- 对照文档：`~/workspace/goals/kotodeck/files/KotoDeck-入库封面与中文译名专项研究.md` 第 2、5 节修复记录。
- 环境注记：VM 无 pytest（`python3 -m pytest` → No module named pytest），测试为 unittest 风格，改用 `python3 -m unittest` 实跑；Pillow 10.2.0（仓库 requirements-dev 锁定 Windows Python 3.13 / pillow 13.0.0，本轮身份逻辑不依赖版本差异）。

## 结论摘要

自动写入侧的身份门槛基本成立：精确同名无旁证的 90 分老问题在 `evaluate_scrape_candidates` 层已被降为待确认，冲突候选（同 RJ 异 AppID、本篇 vs FD/续作、互斥双 RJ）一律挡在自动写入外，名称库同名不同 RJ/社团可分离且并发成立，旧库污染行无法自动填图/译名。

仍有两处与专项口径不一致的自动路径：(1) 批量入库时「精确同名 + 同引擎」无社团/编号旁证即 `auto_merge=True` 静默归并（A-1【中】）；(2) 编号命中多个项目或 RJ/AppID 分别命中不同项目时返回 `matched=False` 且不进待确认，批量入库会静默新建（A-2【低-中】）。另有编号回灌不完整：自动补全 patch 只写 `rj_code`，不写 `steam_app_id`/`external_ids`（A-3【低-中】）。文档自认残留（编号逐字段出处、跨商店发行版关联、旧库冲突清单）确认仍缺失，影响以留空/人工为主，不直接误写。

## 实跑结果（数字证据）

### 定向单测：54/54 通过

命令：`python3 -m unittest tests.test_catalog_identity tests.test_metadata_recorded_samples tests.test_work_versions tests.test_import_hygiene tests.test_c1_batch_scrape_matching tests.test_import_pipeline_fixes -v` → `Ran 54 tests in 4.923s OK`。

| 文件 | 用例数 | 结果 |
|---|---|---|
| test_catalog_identity.py | 7 | 全过（含并发、同名分离、冲突回滚、旧库小写映射） |
| test_metadata_recorded_samples.py | 7 | 全过（洗脳学園双编号、冲突互斥、あまえんぼ本篇/冬、HOME 精确同名、時姦勇者、ヒプノワーカー污染行、Bing 主图锚定） |
| test_work_versions.py | 3 | 全过 |
| test_import_hygiene.py | 11 | 全过 |
| test_c1_batch_scrape_matching.py | 7 | 全过 |
| test_import_pipeline_fixes.py | 19 | 全过 |

### 独立探针（隔离 SQLite / 临时目录 / 假项目对象，不信单测自报）

名称库（`GameCatalog` 临时 DB）：

- 同名分离：`Moon`/Circle A/RJ100001/AppID 111 与 `Moon`/Circle B/RJ100002/AppID 222 入库得 2 条不同 id（work_77cc056c3826 / work_555bc7d78784），`lookup_by_external_id` 两 RJ（大小写不敏感）、两 AppID 各指各的，`lookup_by_alias("Moon")` 返回两条。
- 并发：8 线程同名 `Star` 不同 RJ（RJ200000–RJ200007）各用独立 `GameCatalog` 实例写同一 DB → 8 个唯一 id、count=8、RJ→社团映射全对；8 线程同 RJ300001 → 唯一 id、count=1。
- 编号回传：`record_from_project`（RJ100001+AppID 111+external_ids vndb/bangumi）回灌后 hydrate 含 `steam_app_id="111"`、`external_ids={dlsite,steam,vndb,bangumi}`；`search_metadata(sources=["local"], target_meta 带 AppID)` 本地候选含 `external_ids` 全量并把 AppID 直查行排首位，但候选字典**无顶层 `steam_app_id` 字段**（身份提取靠 `external_ids.steam` 兜底）；本地候选即使 RJ+AppID+原名+社团全对，evaluate 仍降为 `needs_confirm`（local 来源强制人工复核，保守但符合文档口径）。
- Patch 缺口：`compute_safe_meta_patch` 对带 `steam_app_id="111"`/`external_ids` 的已核验 Steam 候选，`meta_updates` 只有 title_zh 三件套，**不写 steam_app_id、不写 external_ids**（只写 rj_code 的逻辑在 batch_scrape_helpers.py:97-98）。

冲突挡写（`evaluate_scrape_candidates` / `pick_best_zh_title` / DLsite 后台）：

- 同 RJ318008 但 AppID 2973120≠3773380 → conflict「Steam AppID 不同」，best=None、accepted=0、选名 ("","")；同 AppID 但 RJ01043101 → conflict「作品编号不同」，同样挡写。
- 精确同名无旁证：`classify_work_relation` 仍给 same/90 分，但 evaluate 降为 uncertain「缺少一致的作品编号或原名与开发商证据」，status=needs_confirm、best=None——90 分不再自动写入。精确同名+不同社团 → conflict；精确同名+同社团 → matched（社区译名只进 aliases 不作展示名，best.title_zh 为空、aliases 含该名，符合第 4 节口径）。
- 本篇 vs FD（Moon vs Moon FD，同社团无编号）→ conflict「版本类型不一致」；本篇 vs 续作（Moon vs Moon 2）→ conflict「续作标识不一致」；あまえんぼ RJ258362 vs あまえんぼ冬 RJ01043101 → conflict。
- 互斥候选：同原名同社团两条候选 RJ100001/RJ100002、目标无编号 → 交叉冲突使两者皆 conflict、best=None，不会任选其一。
- 已锚定+冲突并存：正确 DLsite 候选（RJ318008）+冲突 Steam 候选（AppID 2973120）→ matched，accepted 仅 DLsite 一条，best 译名/封面取正确条，冲突条只进 conflicts——封面回退源（title_translator `_download_best_cover` 只遍历 `ev["accepted"]`）不会碰冲突图。
- DLsite 后台升级：monkeypatch `scrape_dlsite` 返回同 RJ 异 AppID 冲突候选，`upgrade_jp_covers_from_dlsite(force=True)` → checked=1、upgraded=0，仅写 `dlsite_upgrade_checked_at` 冷却时间戳，不写封面/译名/编号。旧「从 needs_confirm 取首项写入」路径已不存在（dlsite_cover_upgrader.py:102-104 只用 ev["best"]）。
- 别名唯一命中+同社团、主原名不同（Moonlight 别名 Moon vs 候选 Moon）→ needs_confirm（保守留空，不误写）。

旧库污染回放（《ヒプノワーカー》RJ01362137 行混入音声素材 RJ01738056，两 RJ 同指一行）：

- 音声素材为目标（RJ01738056）：本地候选 rj_code=RJ01362137、external_ids={}（双 RJ 被 hydrate 隔离隐藏）→ conflict，best=None，无法自动填图/译名。
- 本篇为目标（RJ01362137）：本地候选降为 uncertain 待确认，best=None——污染行连本篇也不自动供图/供名，只能人工。
- 向污染行 `upsert_work(音声素材, RJ01738056)` → ValueError「已登记的作品编号冲突：dlsite」，原行未被触碰、count 不变（事务回滚成立）。
- 但 `lookup_by_external_id("dlsite","RJ01738056")` 仍返回污染行（rj_code 显示 RJ01362137、external_ids 为空，看不出第二个 RJ）；生产调用方仅 metadata_scraper 的 Steam 直查用此 API，DLsite 方向无自动调用方，故不构成自动误写，属人工核查可见性问题（A-5）。

安装归并身份（`match_existing_project` + 假项目 + 临时目录，默认名称库 monkeypatch 到隔离 DB）：

- 目录名带冲突 RJ（[RJ100002] Moon vs 已有 RJ100001 项目）→ matched=False，不归并（L0.5 编号冲突排除成立）。
- 名称库别名桥接（SharedAlias→MainTitle 项目）→ catalog_alias、confidence 0.90、**auto_merge=False、needs_confirm=True**（旧名称库别名命中交人工成立）；别名桥接+目录 RJ 冲突 → matched=False。
- **精确同名+同引擎、无目标编号、已有项目社团/RJ 已知但目标社团未知 → title_alias、0.88、auto_merge=True、needs_confirm=False**（A-1）；同名不同引擎 → 0.78、needs_confirm=True。
- 两项目同 RJ100001、目标目录带该 RJ → matched=False、needs_confirm=False、reason 为空；目标 RJ 命中项目 A、steam_appid.txt 的 AppID 222 命中项目 B → 同样 matched=False 静默无匹配（A-2）。

代码核对要点：identity.py:114-140 L0.5 先比编号、唯一相同编号归并、冲突排除；merge_guard.py:138-145 catalog_alias 不自动归并、title_alias 以 conf≥0.85 且标题相似≥0.55 自动归并；scrape_matcher.py:255-282 编号冲突先于编号一致判定、:360-394 accepted 仅锚定或原名+社团直证、交叉冲突清零、local/bing 降级；metadata_selection.py 只从核验集选图/选官译；batch_scrape.py / analytics.py / title_translator.py / dlsite_cover_upgrader.py 自动路径均只用 ev["best"]/ev["accepted"]；catalog.py:189-215 BEGIN IMMEDIATE 串行化编号归属核对、冲突抛错回滚；project.py:408-427 入库前读 anchors 写 rj/steam/internal_title（internal_title 同时进 aliases）；batch_scrape_helpers.py:35-46 查询词优先 internal_title、只从 meta/目录名取 RJ（不读 steam anchor，与修复记录措辞有出入，见判定表）。

## 专项修复记录逐项判定表

| # | 修复记录（第 2/5 节） | 判定 | 证据 |
|---|---|---|---|
| 1 | §2 首条[部分修复]：identity/merge_guard/project/batch_scrape_helpers 归并前读 AppID 与 RJ，编号冲突排除、唯一相同编号归并、旧名称库别名交人工，保留引擎内标题 | 部分属实 | identity L0.5、project anchors、catalog_alias needs_confirm 均实测成立；但 batch_scrape_helpers 只取 RJ 不读 Steam anchor（措辞夸大）；且 title_alias 精确同名同引擎无社团旁证仍 auto_merge（A-1），与「缺编号时原名+社团+版本共同决定」口径不一致；多项目同号/双号分指两项目时静默无匹配而非待确认（A-2） |
| 2 | §2-1[已修复]：选图选名共用核验候选集，batch/analytics/title_translator/dlsite 后台/metadata_scraper 用核验集自动补全与回退，疑似候选留预览 | 属实 | 冲突/互斥/FD/续作/精确同名无旁证探针全挡写；DLsite 后台冲突候选 upgraded=0；封面回退只遍历 accepted；四处自动路径代码均只用 best/accepted。例外仅手动搜索排序 rank 仍标 same/90（A-4，不自动写） |
| 3 | §2-2[部分修复]：catalog 同事务核对编号、同名不同编号并存、回灌回传 AppID、隔离互斥旧映射；metadata_scraper 回传外部编号+Steam 直查、旧本地结果人工复核；旧库冲突清单未实现 | 部分属实 | 同名分离/并发/冲突回滚/污染行隔离/本地降级全实测成立；但自动 patch 不回写 steam_app_id/external_ids 到项目（A-3），「完整保存及回传」在项目侧断一截；旧库冲突清单确认未实现（与自认一致） |
| 4 | §5-1[部分修复]：统一自动写入门槛，反例回放 | 属实 | 同名不同 RJ、同 RJ 异 AppID、本篇/FD、纯汉字日文标题（单测）均挡写；桌面证据交互未扩展与自认一致（本子任务未验桌面） |
| 5 | §5-2/5-3/5-4[部分修复]：记录样本回放、召回/精确率/覆盖率未测 | 属实（就身份部分） | 记录样本 7 例全过且独立探针复现同结论；标注集指标仍缺（自认残留，本子任务不测） |

## 残留确认与影响评估

- **编号逐字段出处：仍缺失。** catalog schema 仅 catalog_games/catalog_aliases/catalog_external_ids 三表，无出处列；project meta 的 rj_code/steam_app_id 无来源字段（anchors 读到后不记来自目录标签/配置/商店/人工）。影响：无法区分可信编号与目录名猜测编号，冲突时只能整条挡写/留空待人工，不会因此误写；但 A-2 类多义情形无证据可自动裁决。
- **跨商店发行版关联：仍缺失。** 无 VNDB 发行记录/官方链接关联逻辑，各商店编号独立核验；且 A-3 使已核验候选带回的 AppID 不落项目，关联更难自发形成。影响：覆盖率损失（留空、重复查），不误写。
- **旧库冲突清单：仍缺失。** catalog.py 无冲突清单生成/导出，污染行只能逐条撞上时被挡（evaluate 挡写、upsert 抛错）。影响：污染行长期潜伏，自动路径安全，但人工预览仍会看到污染候选（A-5），且本篇正常供图/供名也被连带降级为人工。
- **同 RJ 编号优先于标题/社团差异**（探针：同 RJ318008 但标题「洗脳学園 2 FD」+异社团仍 matched 自动写）：按「编号相符即同一发行条目」设计，站点条目本身即该 RJ 时无误；仅当刮削器把别的作品字段错挂到该 RJ 上才会误写，属数据源错误而非匹配逻辑错误，记为低风险残留不单列问题。

## 候选问题（不定最终编号）

### A-1【中】批量入库精确同名+同引擎无旁证静默自动归并
- 复现：已有项目 Moon（Circle A、RJ100001、renpy）；新目录名为 Moon（无 RJ/AppID，实为 Circle B 同名作）走 batch-open（auto_group_versions 默认开）→ match_existing_project 返回 title_alias/0.88/auto_merge=True，routes_library.py:110-111 直接 add_or_update_installation 归并，不进 pending_confirmations。
- 证据：探针 id_same_title_same_engine_diff_circle_no_target_id；identity.py:186-201 L3 不查社团，merge_guard.py:143-144 仅以 conf+标题相似放行。单开 /api/projects/open 有 need_confirm 兜底，批量路径没有。
- 影响：同名不同社团作品被吞为已有作品的「新版本」，原作品封面/译名/编号套到新安装上，且不易察觉。与专项「缺编号时精确原名+可辨识社团+版本共同决定」及「精确同名无旁证不自动写入」口径冲突——刮削侧已修，安装归并侧未修。

### A-2【低-中】编号多义（多项目同号 / RJ 与 AppID 分指两项目）静默无匹配、批量静默新建
- 复现：两项目同 RJ100001，目标目录 [RJ100001] Moon → matched=False/needs_confirm=False/reason 空；或目标 RJ 命中 A、steam_appid.txt=222 命中 B → 同样结果。batch-open 据此走 open_or_create_project 新建第三个项目。
- 证据：探针 id_duplicate_rj_two_projects、id_rj_matches_A_appid_matches_B；identity.py:136-140 exact_ids 非唯一时把命中项目全部剔除后继续指纹/标题匹配，无冲突上报分支。
- 影响：不覆盖旧数据，但产生重复项目且用户无感知，冲突编号长期不被发现；与「互斥编号先留下待确认项」口径不一致。

### A-3【低-中】自动补全不回写 steam_app_id / external_ids，编号回传在项目侧断裂
- 复现：已核验 Steam 候选（steam_app_id=111、external_ids 含 vndb）经 compute_safe_meta_patch → meta_updates 无 steam_app_id/external_ids；手动 metadata-apply 只写 external_ids[source] 不写顶层 steam_app_id。
- 证据：探针 b_compute_patch_steam_candidate；batch_scrape_helpers.py:97-98 只写 rj_code；routes_project_media.py:75-84。后果：项目 steam_app_id 长期为空，search_metadata 的 AppID 直查/按 AppID 刮 Steam 不触发，catalog.record_from_project 也学不到该 AppID（除非 external_ids 里有），下次仍靠原名+社团核验。
- 影响：不误写，属覆盖率/身份沉淀损失；与 §2-2「完整保存及回传 Steam AppID 等编号」记录不完全相符。

### A-4【低】手动搜索排序仍把精确同名无旁证标为 same/90 分
- 复现：rank_metadata_results_for_project 对 Moon/Circle B 候选（目标无社团无编号）返回 relation="same"、match_score=90，而 evaluate 对同一候选判 uncertain/needs_confirm。
- 证据：探针 c_exact_title_no_corroboration_90；batch_scrape_helpers.py:127-149 直接用 classify 结果不做 accepted 门槛降级。仅影响手动挑选界面标签（用户点选才写），不自动误写，但「same」标签与待确认口径矛盾，易误导手选。

### A-5【低】旧库污染行无冲突清单且 lookup 隐藏第二 RJ，人工预览仍可见污染候选
- 复现：污染行 lookup_by_external_id(RJ01738056) 返回本篇行且 external_ids={}，看不出双 RJ；search_metadata 本地候选带本篇封面/译名进入 needs_confirm 预览。
- 证据：探针 d_legacy_*；catalog.py:72-88 hydrate 仅保留唯一编号、:311-319 lookup 不报多义。自动路径已挡（见上），风险限于人工误选与长期潜伏，与文档自认残留一致，列此供主报告决定是否单列。

## 未验项

- 真机/桌面端：待确认候选在桌面预览中的实际呈现与手选体验未验（VM 无桌面）；batch-open 端到端 HTTP 未跑，A-1/A-2 以 match_existing_project 返回值 + routes_library 代码路径判定。
- 在线站点实时响应未验：候选均为构造/记录回放，未打真实 Steam/DLsite/Bangumi 接口。
- 全量 451 例未复跑（本子任务只跑指定 6 文件 54 例）；Vitest/Playwright/build 不在本子任务范围。
- 指纹/内容相似度归并（L1/L2）与同名问题的交叉未深挖；generic_exe_title 自动归并未构造实测。
- 旧库真实存量污染规模未知（无用户真实 catalog 副本可查，按任务要求未动真实数据）。

## 清理

- 探针脚本与临时 DB/目录均在 /tmp（v2018_probe_A.py、v2018A_* 临时目录），报告写完后删除。
- worktree 未改任何代码，结束时 `git status --porcelain` 应为空（写报告后复核）。

## 附录 B：封面与译名子报告全文

# KotoDeck v0.20.18 子任务 B：封面选源/提交/撤销与中文译名来源保护

基线：隔离 worktree `~/workspace/projects/KotoDeck-v2018-test`，detached `d5f9610`（v0.20.18）。只测不改；实跑均在该 worktree + `/tmp` 临时目录，网络全部 mock（记录回放字段/本地生成图片），未动用户真实数据。结束 `git status --porcelain` 为空。

## 结论摘要

- 专项第 3、4 节修复记录主体属实：日文 DLsite 主图优先、Steam 同 AppID 横幅回退、Bing 编号/CDN/主图路径核对、完整解码后提交、手选保护（自动路径）、批量撤销逐字节恢复旧图标、官译来源对照、社区名只入别名、机翻标记不回灌、手工译名/主动清空保护，均独立探针复现通过。
- 最高候选【中】1 条：旧批量入口 `analytics.batch_scrape_projects` 的撤销快照在下载后取当前 meta，下载期间手工清空译名会被撤销抹掉 `manual` 标记（B-1），与新 `batch_scrape.apply_batch_scrape_plan` 的保护不一致，专项「批量撤销保护后写状态」只在新路径成立。
- 其余候选均为【低】：manual 下载竞态覆盖更新的手选图、本地根目录 sample 图自动作封面、乱序撤销部分恢复且批次被消费、隐藏检索词手工编辑竞态/清空回填、手选封面文件丢失后自动修复被堵死、名称库译名 kind 丢失、DLsite 官译保留【日文版】前缀。
- 残留逐项确认仍在，多数属「只是没做」；会造成误写/覆盖的主要是 B-1 与 B-2/B-5 的竞态类，残留本身（旧库清单、卡片排序、用途/发行版字段、社区证据、标注集指标、桌面证据交互）不直接误写，但使错图/错名更难发现与纠正。

## 实跑结果（数字证据）

### 定向单测

`python3 -m unittest tests.test_cover_submission tests.test_scraper_title_provenance tests.test_scrape_cover_and_search_title tests.test_scrape_enhancements tests.test_routes_projects tests.test_metadata_recorded_samples -v`

- 合计 **56 tests，OK（skipped=1）**，10.5s。跳过项为 `test_batch_replace_real_butterfly_archive`（需 Butterfly Soup 样本）。
- 分文件用例数：test_cover_submission 10、test_scraper_title_provenance 10、test_scrape_cover_and_search_title 6、test_scrape_enhancements 7、test_routes_projects 16、test_metadata_recorded_samples 7（合计 56，与实跑一致）。

### 独立探针（自写，/tmp 隔离，37 项断言 + 补充探针）

选源/回退：
- 日文 meta（RJ318008 + Steam 3773380）`verified_cover_rows` 顺序 `['dlsite','steam']`；`merge_verified_metadata` 封面取 DLsite、官译取 Steam 且 evidence external_id=3773380。
- 仅社区名候选：`title_zh=""`，社区名进入 aliases。
- Bing `is_anchored_store_image` 12 例全对：DLsite 主图/Steam header/Steam capsule_616x353 通过；冬篇异 RJ（RJ01043101）、样片路径 `img_smp1`、仿冒后缀域 `img.dlsite.jp.evil.com`、仿冒前缀域、http、userinfo、异 AppID、Steam 截图 `ss_`、Steam 仿冒域全部拒绝。
- 首图（DLsite）下载模拟失败后回退 Steam 成功，尝试列表恰为已核验两行，冲突候选不在 accepted 故未被尝试；最终 `cover_source=steam`。
- 官译优先级探针：Steam 官译 > DLsite 官译作展示名，DLsite 主图作封面，社区名与两官译名均入 aliases。

完整解码/提交：
- 截断图（100 字节）、垃圾字节、纯色图以 `reject_low_quality=True` 下载均被拒（decode_error / solid_color），旧封面 meta 与字节不变。
- 本地 titles1 首张坏图（截断 6000 字节）被跳过，选中下一张好图。
- 仅 icon.png（256×256）时自动提取标记 `cover_is_icon=True, cover_source=icon`。
- 单测另覆盖：落盘 os.replace/save_meta 故障保留旧图、详情重提失败保留旧图、本地路径按实际解码格式定扩展名。

手选保护：
- 自动下载等待期间手工换图（source=manual）：发布被拒「当前使用手动封面」，手选字节不变。
- 批量候选自报 `cover_source=" MANUAL "` 无法绕过（单测通过，`batch_scrape.py` 将 manual 降为 online 后被项目锁拦截）。
- **例外见 B-2**：manual 来源下载本身无 expected_cover，迟到 manual 下载覆盖更新的手选图。

批量撤销逐字节：
- 构造旧图标（SHA256 前 16 位 `d12a8a1e2eb498b2`）→ 批量应用 DLsite 主图+官译 → 撤销：restored=1，恢复后封面 SHA256 同为 `d12a8a1e2eb498b2`（逐字节一致），`cover_source=icon`、`cover_is_icon=True`、title_zh 还原为空、批次新增封面文件被删。
- 批量后手工改译名再撤销：手工名保留，封面仍恢复旧图标。
- 旧批次缺 after 快照：当前仍引用批次新图时可恢复旧图标（字节一致）；旧图字节已不存在时保留新图、restored=0（且批次被标记已撤销、不可重试，见 B-4）。
- **例外见 B-1**（analytics 旧路径）、**B-4**（乱序撤销）。

译名来源：
- 手工主动清空（title_zh="" + kind=manual）：`apply_safe_meta_patch` 不填、`save_missing_display_title` 返回 False。
- 机翻 kind=machine：名称库 `record_from_project` 后 title_zh 为空、机翻名不在 aliases（不回灌）。
- 隐藏检索词生成不触碰 title_zh；**例外见 B-5**（手工检索词竞态/清空回填）。
- VNDB zh-Hans 标题与日文原名同形（東方紅輝心）被标 community——自动路径只入别名不展示，风险被社区名规则挡住，但字段本身仍把纯汉字原名记为中文候选。
- Steam/DLsite/Bangumi 纯汉字原名不冒充中文名由定向单测回放覆盖（845880、RJ01055128、Bangumi name_cn 同形）并通过。

## 修复记录逐项判定表

| 专项条目 | 判定 | 依据 |
|---|---|---|
| 3.1 同发行版正式主图优先、日文 DLsite 优先、Steam 同 AppID 横幅回退 | 属实（部分修复口径准确） | 探针选源顺序/合并结果；单测 Steam capsule 404 回退 header。卡片方向/标题可见性排序未做（残留） |
| 3.2 只回退已核验候选、Bing 核对编号/CDN/主图路径 | 属实 | Bing 12 例、首图失败回退、冲突候选未尝试。用途/发行版标注未做（残留） |
| 3.3 本地标题图兜底、坏图跳过、图标单独标记 | 基本属实 | 坏图跳过、icon 标记探针通过；但根目录 sample/preview 图自动入选（B-3），标题字识别未做 |
| 3.4 完整解码后锁内切换、失败保留旧图、手选保护、批量保留旧图标与快照 | 属实（新批量路径）；旧 analytics 路径有缺口 | 截断/故障/竞态探针与单测；逐字节哈希一致。B-1、B-2 为例外 |
| 3.4 独立复核：批量候选自报 manual 无法绕过 | 属实 | 单测 + 代码 `batch_scrape.py` 降级处理 |
| 3.4 旧批次缺快照只恢复可安全定位封面 | 属实 | 探针两种旧批次情形；但 restored=0 仍消费批次（B-4） |
| 4 官译来源（Steam 同 AppID 简中对照、DLsite 同号本地化） | 属实（部分修复口径准确） | 单测回放 845880/2358720/RJ01055128；同形官译保守留空。DLsite 标题保留【日文版】前缀（B-7） |
| 4 社区惯用名只入检索别名、不自动作展示名 | 属实 | 探针 community-only 合并；实际用法证据/地区/去重未做（残留） |
| 4 机翻标记来源、不回灌、隐藏检索词独立 | 属实 | 机翻入名称库探针；隐藏词不写 title_zh。手工检索词保护缺口 B-5 |
| 4 手工译名/主动清空不被自动填充与批量撤销覆盖 | 新路径属实，旧路径不属实 | 主动清空探针 + 新批量撤销探针通过；analytics 旧路径 B-1 |

## 残留确认与影响

| 残留 | 仍在？ | 影响分类 |
|---|---|---|
| 旧库冲突清单及历史项目批量补证 | 是。代码无冲突清单生成/导出（仅 scrape_matcher 候选冲突标记与单测回放污染行隔离） | 只是没做：污染旧行已被隔离不自动填图/译名，但用户无清单可逐条清理，错名/错图可能长期留在旧项目里 |
| 卡片方向与标题可见性排序 | 是。`metadata_selection` 只按来源优先级排序，无方向/分辨率/标题可见性评分；桌面 `CoverImage.vue` 仅在比例失配 >1.42 时 contain，否则 object-cover 裁切（DLsite 560×420 进 16/10 卡片仍裁两侧） | 只是没做（显示质量）：不误写数据，但标题可能被裁、横竖图选择非最优 |
| 图片用途/发行版/来源条目 ID 独立字段 | 是。项目只存 cover/cover_source/cover_url_remote/cover_is_icon，无 purpose/edition/source_external_id 字段（grep 无） | 只是没做：疑似错图时只能靠 URL 人工核对，无法按发行版筛选/回滚 |
| 社区惯用名实际用法证据、地区偏好、转载去重 | 是。社区名一律只入别名，无证据记录结构 | 只是没做：保守策略避免误写，代价是玩家惯用名永远不自动展示 |
| 标注集召回/精确率/覆盖率测量 | 是。仅有 6 款记录回放，无 30–50 款标注集与三项指标计算 | 只是没做：无法量化选源改动的收益/误写率，回归靠反例断言 |
| 桌面证据交互 | 是。桌面端无 title_zh_kind/source/evidence 展示（grep 仅 cover_source 用于逻辑判断），批量预览不显示译名出处 | 只是没做：用户确认候选时看不到官译/社区/机翻区分，易误选（与 B-6 叠加） |
| 名称库译名 kind 不保存 | 是（B-6） | 轻微误写风险：自动路径被 source=local 排除挡住，但用户在预览里选本地候选时社区/旧名以 manual 身份写入且无出处 |

## 候选问题（不定最终编号）

### B-1【中】analytics 旧批量撤销抹掉手工清空标记
- 复现：`analytics.batch_scrape_projects` 应用官译+封面，封面下载期间用户手工清空 title_zh（kind=manual）；撤销该批次后 title_zh_kind/source 变为 None，下一次自动填充可重新写入译名。探针实测：撤销前 `('', 'manual')` → 撤销后 `('', None)`，封面正常恢复旧图标。
- 根因：`core/library/analytics.py:292` after 快照取下载后当前 meta（捕获手工清空），与 `batch_scrape.py:225` 用 before+upd 构造 after 的保护做法不一致；`batch_scrape_history._undo_record` 因 current==after 而恢复标题组字段。
- 影响：违反专项「手工译名和主动清空不被批量撤销覆盖」；旧入口 `/api/library/batch-scrape` 仍在路由中。

### B-2【低】迟到 manual 封面下载覆盖更新的手选图
- 复现：画廊选图下载（cover_source=manual）等待期间用户粘贴/另选新封面，迟到下载完成后覆盖新封面。探针实测最终 cover 为迟到下载文件而非 intervening 手选图。
- 根因：`metadata_scraper.download_cover_to_project` 仅非 manual 时捕获 expected_cover，manual 发布不做版本校验。
- 影响：用户最后一次手选被更早发起的慢下载覆盖，无提示。

### B-3【低】本地根目录 sample/preview 图自动作封面
- 复现：游戏根目录仅有 sample.jpg + icon.png 时，`find_plain_cover_image(include_icons=False)` 返回 sample.jpg，自动提取将其作 local 封面。
- 根因：`cover_extractor.py` 根目录候选关键词含 sample/preview/img_smp 且优先级 2（高于图标）。
- 影响：与专项「商店样片/随机截图只在画廊供选择」不一致，样片截图可能自动成为封面且因非图标不再被在线图轻易升级（需冷却/强制）。

### B-4【低】乱序撤销部分恢复且批次被消费
- 复现：批次 A 写译名+别名甲，批次 B 加别名乙；先撤销 A 再撤销 B，最终 title_zh 还原为空但 aliases 残留 ['甲']，无法再撤销 A 补救。另：旧批次旧图缺失时 restored=0 仍标记 undone，补回旧图后不可重试。
- 根因：`undo_batch_scrape` 无条件标记 undone，不区分全部/部分/零恢复；字段级 current==after 校验使乱序撤销只能部分生效。
- 影响：撤销结果与用户预期不符且不可逆（数据本身未被误写为错值，是残留批次写入）。

### B-5【低】隐藏检索词手工编辑无保护
- 复现：`fill_hidden_search_title_zh` 翻译期间用户手工改 search_title_zh，生成结果覆盖手工值；用户主动清空 search_title_zh 后下一次填充重新生成（无 manual 标记字段，update-meta 也不记来源）。
- 根因：`search_title_helper.py` 保存前不复查当前值、无锁、无清空标记；桌面端该字段可手工编辑（ProjectInfoModal/DetailOverviewTab）。
- 影响：仅检索词，不影响展示名；手工检索词可能被覆盖/回填。

### B-6【低】名称库不保存译名 kind/source
- 复现：社区译名项目 `record_from_project` 后名称库行 title_zh=社区名但无 title_zh_kind；本地候选回传 source=local 且无 kind。
- 影响：自动合并因 source 不在标题顺序内而安全（只入别名）；但批量预览中用户选中本地候选时以 manual 身份写入、无出处记录，桌面又不显示证据（残留叠加）。

### B-7【低】DLsite 官译保留发行版前缀、manual 封面文件丢失后自动修复堵死
- DLsite zh_CN 字段「【日文版】退货兔子4…」原样作 title_zh（单测即如此预期），展示名带发行版标签，与专项「官译名」口径有出入，属显示质量。
- cover_source=manual 但封面文件已丢失时 `cover_upgrade_flags` 返回 need_auth=True/Bing=True，但自动下载被 manual 保护拒绝，项目长期无封面且每轮重复刮削尝试；须用户手动删除/重选才能恢复。探针实测 flags=(True,False,True) 且下载被拒、meta 仍指向丢失文件。

## 未验项

- 真机桌面卡片实际显示抽查（封面裁切、译名卡片）与真机升级——属阶段一真机部分，本子任务未做。
- 在线站点实时响应（Steam/DLsite/Bangumi/VNDB/月幕/Bing 现行字段与可用性）——全部 mock/记录回放，未联网。
- 真实游戏库覆盖率与标注集召回/精确率/覆盖率——无标注集（残留确认）。
- 并发多进程/多实例同时写同一项目封面的锁行为——仅单进程竞态注入。
- 大图/动图（GIF/WebP 多帧）封面在桌面端的实际渲染——仅解码层验证。

## 清理

- 探针脚本在 /tmp 临时目录运行，报告完成后已删除；临时项目/SQLite 随 TemporaryDirectory 自动清理。
- worktree 未改代码，结束 `git status --porcelain` 为空（pycache 为 gitignore 范围）。

## 附录 C：132–144 复验与广面回归子报告全文

# KotoDeck v0.20.18 子任务 C：问题 132–144 复验 + 广面回归 + 前端自动化

- 日期：2026-12-28；基线隔离 worktree `~/workspace/projects/KotoDeck-v2018-test`，detached `d5f9610`（v0.20.18），只测不改代码，结束时 `git status` 干净（node_modules/dist 为忽略产物；node_modules 由 v2017 worktree 本地复制复用，未改该目录，其 git 亦干净）。
- 环境：VM 隔离后端 `run_server.py --port 18783/18784/18785/18786/18788 --data-dir /tmp/kd-v2018-c*`，`KOTODECK_DISABLE_AUTO_SCRAPE=1`，测完均已停；真实样本 `~/workspace/projects/kotodeck-test-games-download/` 只读引用，构造样本全在 /tmp，未动真实数据。
- 探针：`/tmp/kd-v2018-c/probe.py`（133/135/136/137/142/143/144/扫盘入库/抽查/冒烟）、`probe134.py`、`probe2.py`（132/138/139 审计 CLI）、`probe3.py`（140/141/Hxv4）、`probe_all.py`（15 款逐款提取）、`probe_renpy.py`/`probe_batch.py`（renpy-old-digital 核查）。结果 JSON 在各 /tmp 目录。

## 结论摘要

- **132–144 共 13 条全部仍复现，无一修复、无部分修复**（逐条实跑证据见下表；与「v0.20.18 diff 未触这些区域」一致，但判定均来自实测而非 diff 推断）。
- 广面回归无主流程回归：扫盘识别 15/15、入库 15/15（open 均 200）；15 款逐款提取与上轮对照一致（Butterfly 64/已翻 2、Witch House 967、kirikiri 5,157 等，见对照表；renpy-old-digital 需按 UI 口径带 engine 入库才得 301/8，见观察项）。
- 前端自动化独立复跑与自报一致：Vitest 31 文件 125/125；vue-tsc+vite build 通过，1762 模块；Playwright E2E 2 条均因 VM 缺 msedge 在 launch 阶段失败（环境问题，非产品失败），自报 2/2 本轮未能复现验证，列未验。
- 版本六处一致：`scripts/bump_version.py --check` exit 0，7 行（6 文件、package-lock 两处）全为 0.20.18。GitHub v0.20.18 发布页 `curl -I` 200。
- 候选新问题：无（C 编号未启用）。一处观察项（renpy-old-digital 扫盘/identify/open 口径不一致）经核为 v0.20.17 同样存在的既有行为、且 UI 扫盘入库路径不受影响，不单列。

## 132–144 逐条判定表

| # | 判定 | 实跑证据（v0.20.18） |
|---|---|---|
| 132【中】审计空转静默 exit 0、score 0/0 | **仍复现** | `audit_kirikiri.py sample` 对空目录、非吉里吉里目录（仅 readme.txt）、真实样本 `--encoding bogus`（summary：entries=695、decoded=0、positions=0、25 条「不支持的脚本编码：bogus」issue）、强制 `--encoding cp932`（25 条 BOM 不符 issue、decoded=0）、Hxv4-only 目录（positions=0、decoded=0、1 条 Hxv4 issue）：五种全部 exit 0 且 stdout/stderr 均为空。随后对空目录审计包填 review（reviewer=AI、targets=[]、precision={}）跑 `score`：exit 0，precision/recall overall 均为 hits=0/total=0/rate=null。质量门假通过风险原样存在。 |
| 133【低-中】Wolf 进度分母含中文免送翻 | **仍复现** | 仅中文目录小样本（Data.wolf + Chinese/a.txt 1 条）选 zh 提取 200：result `unique=1, skipped_localized=1, untranslated=0`，项目 `total_unique=1, translated=0, missing=1`，而 `GET estimate` 的 `missing_lines=0`。missing 比待译多 1、进度到不了 100% 的口径不一致原样。 |
| 134【低-中】Wolf 备份/缩写语言目录漏入 | **仍复现** | English 1 条 + English_backup/Chinese_old/Japanese.bak/chs/cht/jpn/eng/kor 各 1 条（句子样本）：选 ja、zh（均不存在→unlocalized）、unlocalized 三种，均为 `unique=8, untranslated=8, source_counts.text=8, languages` 只有 en（0/1、0 条），entries 实列 8 条备份/别名文本全部入选；选 en 时 9 条全入（localized=1 + text=8）。手动选语言仍被备份/别名目录绕过，且本轮样本下漏入面为 8/8。 |
| 135【低-中】Wolf 超大文件占 400 额度 | **仍复现** | English 下 400 个 >2MB 文件（稀疏文件，字母序在前）+ 1 个正常 zzz_good.txt，手选 en：200，`unique=0, languages.en={total:401, scanned:0, ui_items:0}`，coverage text `skipped_size=400, skipped_file_limit=1, scanned=0`，truncated=true。唯一可读文件仍被文件数上限挤掉、整语 0 句。 |
| 136【低】Wolf 0 结果旧快照 retained 锁死 | **仍复现** | 仅中文目录样本先提 zh（unique=1）再选 unlocalized：200，`retained=true`，result `unique_sources=0` 但项目 `total_unique=1, missing=1`，reason 含「已保留上次成功的原文，请重新选择来源并提取后再翻译」。明确选「仅通用项」仍无法把快照清成 0。 |
| 137【低】Wolf 非对象 JSON/目录被删 500 | **仍复现** | extract body 为 `["ja"]`/`"ja"`/`null`/`123` 四种：全部 500「服务内部处理异常，详细信息已记录到日志，请稍后重试」。open 后删掉游戏目录再 extract：500「找不到指定的文件或目录，请确认路径是否有效」（文案友好、状态码仍不对）。 |
| 138【低】审计窗口区域名不校验 | **仍复现** | 真实样本 `--window openning:scenario/pro.ks:1-10 --window foo:scenario/ichi.ks:1-10`：exit 0 照单全收并产出五件审计包。重名、行号越界（99999-100000）、脚本不存在三种错误仍共用同一句 exit 2「窗口重名、脚本不可读或行号越界：…」，难定位。 |
| 139【低】审计英文报错透传 | **仍复现** | OUT 已存在 exit 2 `[Errno 17] File exists: …`；score OUT 不存在 `[Errno 2] No such file or directory: …/manifest.json`；review.json 坏 JSON 英文 `Expecting property name enclosed in double quotes…`；缺键 `'coverage_notes'`；未知参数 `unrecognized arguments: --sample-size 0`；未知子命令 `invalid choice: 'bogus' (choose from 'sample', 'score')`；GAME 传文件路径仍误报中文「游戏目录不存在」。 |
| 140【低】纯空白 .ks 误报/data.xp3 目录静默 | **仍复现** | core 实跑：`data/scenario/a.ks` 纯空白（`  \n\n`）经 read_scripts+collect_scenes 得 issue「无法识别脚本编码，可能是二进制数据或脚本损坏」（对照空文件正确报「脚本内容为空」）；名为 `data.xp3` 的目录：scripts=0、issues=[]、stats xp3_files=[]，静默忽略无任何线索。 |
| 141【低】OCR 提示重复/precision 不分层 | **仍复现** | Hxv4 fixture（同单测构造）summary reason 原文：「XP3 / KAG 未提取到可见剧情；data.xp3 · XP3 第 2 段索引的第 1 个顶层块为 Hxv4（14 字节），非标准索引，可能受保护，已跳过整包，可使用局内 OCR；可用 Alt+Q 打开局内 OCR 伴随窗」——OCR 提示同句重复。真实样本审计 precision 固定抽 100：narration 53/dialogue 46/ui 1/choice 0，与上轮构成完全一致，ui/choice 分母过小问题原样。 |
| 142【低】scan/identify 非字符串路径 500 | **仍复现** | `POST /api/projects/scan {"root_dir":123}`/`["/tmp"]`/`true` 与 `POST /api/projects/identify {"game_dir":123}`/`["/tmp"]`/`true`：六种全部 500「服务内部处理异常…」。对照 open 同类 400「目录不存在：123」、scan root_dir=null 400，口径不一致原样。 |
| 143【低】scan max_depth 英文错误 | **仍复现** | `POST /api/projects/scan {"root_dir":"/tmp","max_depth":"abc"}` → 400 `invalid literal for int() with base 10: 'abc'`，英文原始错误直出。 |
| 144【低】坏 JSON 英文错误 | **仍复现** | `POST /api/projects/scan` 发 `{bad` → 400 `Expecting property name enclosed in double quotes: line 1 column 2 (char 1)`。附注亦原样：不存在 task 404 `task not found`、未知路由 404 `not found`（英文），而不存在项目 404 中文「项目不存在：nope123」。 |

## 广面回归结果

- 握手：`GET /api/auth/handshake` 200，version=0.20.18。
- 扫盘：`POST /api/projects/scan` 样本根目录 → 200，count=15，skipped=[]，warning=""，15 款引擎识别与上轮一致。逐款 open（不带 engine）全部 200、均得 project id，入库 15/15。
- 15 款逐款提取（均 200）与上轮对照：kirikiri 5,157/0、Witch House（rpgmaker_rgss）967/0、Butterfly 64/2、The Sky Above 192/0、NothingWINDOWS 201/0、TheCharliesTrial 344/2、rpgmv-3dcube 176/0；0 句款均带中文 reason（godot 两款、nscripter、tyrano WordlessChristmasEve、unity 两款、wolf-madfather），与上轮一致。唯一表面差异 renpy-old-digital：不带 engine open 根目录得 generic/0 句（见观察项），按 UI 扫盘入库口径 `POST /api/library/batch-open` 带 `engine:"renpy"` 入库后提取 301/8，与上轮逐字一致。
- API 冒烟（状态码）：ping/projects/settings/tasks/update-info/llm-presets/library-analytics/library-collections 均 200；项目子资源 entries/estimate/glossary/health/save-dirs 均 200；无 token 访问 projects 401。非法参数中文口径抽查见 142–144（仍为英文/500 的即那三条本身）；不存在项目 404 中文。
- GitHub 发布页：`curl -I https://github.com/juezei/KotoDeck/releases/tag/v0.20.18` → 200。

### 观察项（非候选新问题）

- renpy-old-digital 口径不一致（既有，非 v0.20.18 回归）：扫盘把根目录判为 renpy，但 `identify` 根目录 400「未识别出支持的游戏引擎」、不带 engine `open` 根目录落 generic 提取 0 句；identify/open 其 `game/` 子目录则判 renpy、提取 301/8。已在 v0.20.17 worktree（227fe78，只读运行、PYTHONDONTWRITEBYTECODE）复跑同一探针，结果完全相同，属既有行为；且桌面端扫盘入库（ScanModal）会把扫盘 engine 一并传给 batch-open，实测该路径 301/8 正常，用户主路径不受影响。仅手动选根目录入库时可能落 generic，靠 reason 引导重新识别。建议后续顺手统一 scan/identify/open 三处判定，但不单列新问题。

## 前端自动化数字

- Vitest：`npx vitest run tests/unit --maxWorkers=1 --minWorkers=1 --configLoader runner` → **31 文件 125/125 通过**（Duration 40.66s），与自报一致。
- Build：`npm run build`（vue-tsc --noEmit + vite build --configLoader runner）exit 0，built in 6.82s；单独 `npx vite build --configLoader runner` 复核 **1762 modules transformed**，与自报一致。
- Playwright E2E：`npx playwright test --workers=1` → 2 条均失败于 launch：`browserType.launch: Chromium distribution 'msedge' is not found at /opt/microsoft/msedge/msedge`。VM 缺 msedge 的环境问题，非产品失败；自报 2/2 本轮未复现验证，列未验（与上轮同因）。
- 版本一致性：`python3 scripts/bump_version.py --check` exit 0，core/common.py、desktop/package.json、package-lock（root 与 packages[""]）、tauri.conf.json、Cargo.toml、Cargo.lock 全为 0.20.18，`[OK] All version files match: 0.20.18`。

## 候选新问题

无。132–144 仍复现的不算新问题（判定见上表）；广面回归与前端自动化未发现新的产品失败（Playwright 为环境缺浏览器；renpy-old-digital 为既有口径不一致且 UI 主路径正常，见观察项）。

## 未验项

- Playwright E2E 2 条：VM 缺 msedge 未能启动，自报 2/2 未独立复现（环境问题，需装 msedge 或真机跑）。
- 真机部分（本子任务范围外）：真机升级 v0.20.18、桌面界面实点、实机 OCR 伴随窗、成品游戏局内验证。
- Python 全量单测（自报 451/451）不在本子任务范围，未复跑；本子任务只跑了前端 Vitest/build/E2E 与 API/core 实跑探针。
- 132 的真实 K2 12 包 Hxv4 样本仍无，Hxv4-only 用与单测同构造 fixture 验证。

## 清理

- 隔离后端（18783–18788）均已停；探针与隔离数据在 `/tmp/kd-v2018-c*`，可整目录删除。
- worktree 未改任何文件，`git status` 干净（node_modules/dist 为忽略产物）；未动真机与用户真实数据，真实样本只读。
