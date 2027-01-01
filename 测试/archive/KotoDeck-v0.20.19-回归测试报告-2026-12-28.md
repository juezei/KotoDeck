# KotoDeck v0.20.19 回归测试报告（2026-12-28）

> 对象：main `ba60e10` v0.20.19（修复问题 132–156 共 25 条，上一版 v0.20.18 `d5f9610`）。
> 环境：Muse VM 隔离 worktree `~/workspace/projects/KotoDeck-v2019-test`（detached ba60e10）+ /tmp 隔离数据；真实样本只读；破坏性操作只在隔离副本，未改代码（worktree git 干净）。真机 niliu 安装版 v0.20.19 实机抽查（见下）。
> 子报告：hidden_files/v2019-test-A-identity.md、B-cover-title.md、C-reverify.md（证据细节以子报告为准，附录全文）。
> 复验口径：132–156 逐条按原报告复现细节独立实跑（变体样本/独立探针，不只跑修复方单测），修复记录不照单全收。

## 结论速览
- 问题 132–156 共 25 条逐条实跑复验：**全部已修复**，无部分修复、无未修复，修复记录属实。A 路 145–149+155 六条全修（定向 39 过+1 环境跳过，独立探针覆盖同名归并/编号多义/编号回写/搜索排序/污染冲突清单/译名出处）；B 路 150–154+156 六条全修（定向 42 例 OK skipped=1）；C 路 132–144 十三条全修（定向 54 OK skipped=6，变体样本实跑）。
- 自动化独立复跑：Python unittest 全量 512 tests OK（VM skipped=20，与 Codex Windows 自报 512/512 一致）；Vitest 33 文件 131/131、vue-tsc+vite build 通过（6.41s，--configLoader runner）；`bump_version.py --check` 七处版本均为 0.20.19。Playwright E2E VM 缺 msedge 2 条 launch 失败（环境问题），列未验。cargo VM 无 Rust 工具链未复跑。
- 广面回归无主流程回归：扫盘 15/15、入库 15/15、代表性提取与上轮一致（Butterfly 64/已翻 2、Witch House 967、kirikiri 5,157、Charlie 344/2、3dcube 176、Nothing 201、Sky Above 192）；API 冒烟 200、无/错 token 401、握手版本 0.20.19。
- 封面译名专项残留：已补——旧库冲突清单（149 实测 list_conflicts+API+CatalogConflicts.vue，污染行双向排除）、译名 kind/source 出处贯通（155）；部分补——桌面证据交互（TitleProvenance 已在批量预览/信息弹窗/元数据查询/封面画廊/详情概览展示译名性质来源，封面用途证据仍无）、编号出处（译名出处有，rj/AppID 逐字段来源仍无）；仍残留——卡片方向/标题可见性排序、图片用途/发行版/来源条目 ID 独立字段、社区惯用名实际用法证据/地区偏好/转载去重、标注集召回/精确率/覆盖率、跨商店发行版关联。多属「只是没做」不直接误写。
- 真机：设置页确认「KotoDeck v0.20.19，当前已是最新版本（v0.20.19）」、打包独立版、设置保留（存档目录 C:\software\KotoDeck\saves 不变）；游戏库为空属实（空状态页正常），故封面/译名卡片实际显示、OCR 伴随窗、局内验证无样本列未验，未动真实游戏数据。
- 新问题 157–158 共 2 条，最高【低-中】157，无高/中严重。157 为既有问题（v0.20.17 已存在，非本轮回归引入）。

## 新问题（157 起）
- 157【低-中】renpy-old-digital scan/open 引擎口径不一致（C-1，既有问题非本轮回归）：scan 识别为 renpy（根目录），按该目录 open 却降级 generic 提取 0 句，identify 根目录 400；强制 renpy 对根提取 301/8（上轮数字）、对 game/ 子目录 181/2；`detect_adapter(根)=None` 在 v0.20.17 同样如此。用户按扫盘结果入库会拿到 0 句且无明确提示。
  - 修复记录 [已修复 · 2026-12-28] — `adapters/renpy/adapter.py` 用根目录启动器与 `game/common`、`game/game` 两处 Ren’Py 文件共同识别旧布局。`server/routes_projects.py` 让 identify 复用 open 的目标解析。`tests/test_installation_identity.py` 将授权 Digital 副本的启动器移到外层复现 C-1，实测 scan、identify、batch-open、open 均识别为 Ren’Py，自动入库后提取 301 句（已翻 8 句）。原样本的内层启动器布局提取 181 句（已翻 2 句）。
- 158【低】DLsite 官译未列举发行版前缀仍保留（B-1）：【英文版】【DLsite版】等前缀未剥离作 title_zh（156 修复正则仅列日文/中文类：【日文版】【简体中文版】【繁體中文版】【中文版】【日語版】均已剥离实测通过），显示质量问题，不误写编号/封面。
  - 修复记录 [已修复 · 2026-12-28] — `core/library/metadata_scraper.py` 在同号核验后，按白名单剥离中文候选标题开头的【英文版】【英语版】【英語版】【DLsite版】。`tests/test_scraper_title_provenance.py` 使用 RJ01055128 的 product.json 字段和 B-1 标签变体回放简繁响应，验证错号跳过、英文回退拒收、未列入白名单和位于标题中部的方括号保留，并核对编号、封面及官译来源。

## 未验项
- 真机：封面/译名卡片实际显示抽查（真机游戏库为空无样本）、桌面待确认/冲突清单/出处展示渲染实点、136 二次确认弹窗与 133 进度呈现、实机 OCR 伴随窗与原生 OCR 语言包、成品游戏局内、Tauri 壳内 localStorage 跨重启。
- 在线与样本：Steam/DLsite/Bangumi/VNDB/月幕/Bing 实时响应（本轮 mock/记录回放）、真实 Unity 同名样本（Karlson/Untrust Us，VM 无样本定向例跳过、同逻辑变体探针覆盖）、TheCharliesTrial 真实样本、K2 原包（Hxv4-only 以同构异常包验证）、W1 实样、真实旧库污染存量、标注集指标、社区惯用名实际用法证据。
- 环境：Playwright E2E（VM 缺 msedge）、cargo check（VM 无 Rust）、WebDAV 真服务商/大快照/双客户端竞态、多进程并发写锁、动图封面桌面渲染。

## 测试资产与清理
- 子报告与日志：hidden_files/v2019-test-{A-identity,B-cover-title,C-reverify}.md、v2019-pipeline-watch-log.md；隔离数据在 /tmp，未动用户真实游戏数据（真机仅打开应用只读抽查设置页与游戏库空状态），隔离后端均已停，worktree git 干净。

---

## 附录 A：身份与名称库子报告全文

# KotoDeck v0.20.19 子任务 A：问题 145–149 + 155 回归复验

- 基线：隔离 worktree `~/workspace/projects/KotoDeck-v2019-test`，detached `ba60e10`（v0.20.19）。只读不改代码；实跑均在该目录 + `/tmp` 隔离数据/隔离 SQLite + 本地隔离 HTTP 服务，未动用户真实数据，未操控 Windows 真机。
- 对照：`KotoDeck-v0.20.18-全面测试报告-2026-12-28.md` 问题 145–149、155 及附录 A 原复现细节与各条修复记录声称。判定均来自独立实跑（变体样本，非照抄单测场景），不照单全收。

## 结论摘要

- 145、146、147、148、149、155 **六条全部已修复**，无部分修复、无未修复。原场景变体实跑均被挡住/正确回写：同名无旁证批量入库进待确认零吞并、编号多义进待确认零新建、自动补全回写 steam_app_id/external_ids、手动排序精确同名无旁证降 uncertain/79、旧库污染行进冲突清单且双向查询/搜索/人工采用全排除、名称库译名 kind/source/evidence 全程保留不冒充 manual。
- 顺带边界探针未发现新的误写类候选问题（见候选节，含 3 处已核为设计口径/内部 API 的观察，不单列）。

## 实跑结果（数字证据）

### 定向单测：40 例，39 过 + 1 跳过

命令：`python3 -m unittest tests.test_installation_identity tests.test_metadata_recorded_samples tests.test_catalog_candidates tests.test_catalog_identity tests.test_identity_merge_guard -v` → `Ran 40 tests in 1.833s OK (skipped=1)`。跳过项为 `test_real_unity_samples_in_same_named_folders`（需 Karlson/Untrust Us 真实 Unity 样本，VM 无此样本，属环境跳过非失败；该场景的同名不同社团逻辑已由下方 Unity app.info 变体探针覆盖）。

分文件：test_installation_identity 16（15 过+1 跳）、test_metadata_recorded_samples 9、test_catalog_candidates 6、test_catalog_identity 7、test_identity_merge_guard 2。

### 独立探针（自写，隔离 HTTP + 隔离 SQLite + 真实函数路径，变体样本）

入库身份（隔离 HTTP 服务，Ren'Py/Unity 构造目录）：

- 145a：已有 `[RJ200001] Starlight`（Circle X、译名「星光」），新目录 `Starlight`（同引擎、无编号无社团）批量入库 → imported=0、merged=0、pending 1 条（title_alias，原因「缺少一致的商店编号或原名与开发商/社团证据」），项目数仍 1，已有项目 meta 逐字节未变——不再静默 auto_merge、不继承译名/编号。
- 145b：Unity 同名 `Nebula`、app.info 社团 Studio P vs Studio Q 同批入库 → imported=1、merged=0，第二份进待确认（原因明示两社团不同）。
- 145c 边界：同名+同社团+引擎内原名一致、无编号 → merged=1 自动归并。符合「原名+社团共同决定」口径，非缺陷。
- 145d：仅别名命中（已有项目 aliases 含目标目录名、目标社团未知）→ imported=0、merged=0、进待确认，不自动归并。
- 146a：两项目同 AppID 555001，目标带该 AppID 批量入库 → imported=0、merged=0、pending ambiguous_ids（候选 2 个、原因明示 AppID 归属冲突），项目数零增长——不再静默新建第三个。
- 146b：目标 RJ200002 命中项目 A、steam_appid.txt=555002 命中项目 B → 同样 ambiguous_ids 待确认（候选 2 个），零新建零归并。
- 146c 边界：单项目自冲突（rj_code=RJ200003、external_ids.dlsite=RJ200004），目标带 RJ200003 → ambiguous_ids 待确认，候选行同时列出两号与冲突原因，不擅自选一。
- 146d：open 时 attach_to_project_id 指向不存在项目 → HTTP 404「选择的项目已不存在，请重新入库」，不新建替代项目。

编号回写（`compute_safe_meta_patch` 真实函数，假项目对象）：

- 147a：Steam 候选（AppID 999001、external_ids 含 vndb）→ meta_updates 含 `steam_app_id="999001"`、`external_ids={vndb, steam}` 及译名三件套——原「只写 rj_code」缺口已补。
- 147b：候选只有 source=steam+external_id=999002（无 steam_app_id 字段）→ 仍回写 steam_app_id 与 external_ids.steam。
- 147c：小写 `rj200005` → 规范化回写 `rj_code="RJ200005"`、external_ids.dlsite 同步大写。
- 147d：项目已有 AppID 111、候选带 222 → 抛 ValueError「同一来源的作品编号冲突：steam」，不静默覆盖（迟到冲突拦截成立；单测另验 meta 未被触碰）。
- 147e：顶层 steam_app_id 已清空但旧映射 external_ids.steam=111 残留、候选同号 111 → 回填顶层 111（旧数据自愈；用户经界面清空时 sync_edited_store_ids 会同步删映射，不构成清空被推翻，见候选节观察）。
- 147f：非法 AppID（abc/12a）→ 不写入任何编号字段。
- 147g：项目已有 RJ、候选补 Steam → external_ids 合并保留 dlsite 并新增 steam，顶层 steam_app_id 回写。
- 147h：候选自身冲突（steam_app_id=111 与 external_ids.steam=222）→ 抛冲突错误，不任选其一。

手动搜索排序（`rank_metadata_results_for_project`）：

- 148a：精确同名 Starlight、目标无社团无编号、候选社团 Circle Q → uncertain/79，原因「缺少一致的作品编号或原名与开发商证据」——不再 same/90，与 evaluate 口径一致。
- 148b：精确同名+同社团 → same/100（正常核验通过不被误伤）。
- 148c：精确同名+异社团 → conflict/10，原因明示社团不一致。
- 148d/148e：仅别名命中、仅译名相同 → 均 uncertain/79，不标 same。
- 148f：本地名称库候选即使原名+社团全对 → uncertain/79（local 强制人工复核，保守口径保留）。
- 148g 边界：RJ 一致但标题带 FD、社团不同 → same/100（编号优先的设计口径，上一轮已记为低风险残留，非新问题）。
- 148h：AppID 一致但 RJ 不同 → conflict/0，编号互斥优先于单号一致。

旧库污染与冲突清单（隔离 SQLite，先正常 upsert 再直插污染映射模拟旧库）：

- 149a：给《ヒプノワーカー》行直插第二 RJ（RJ01738056）后 `list_conflicts()` 列出该行：source=dlsite、external_ids=[RJ01362137, RJ01738056]——冲突清单已实现。
- 149b：污染后 `lookup_by_external_id` 查两 RJ 及 bangumi 146598 **全部返回 None**——第二 RJ 不再被隐藏、污染行整体隔离（比原问题「lookup 隐藏第二 RJ」更彻底）。
- 149c：`search(rj_code=RJ01738056)` 与按标题搜索均返回空，污染候选不再进人工预览。
- 149d：污染前取得的本地候选在污染后走 `confirmed_candidate` 采用 → 抛「本地名称库记录不存在或编号冲突，请重新搜索并查看名称库冲突清单」，预览后污染也挡住。
- 149e–g：两行共享同一旧列 rj_code=RJ200008 → 冲突清单双向列出（other_work_ids 互指），lookup 与按号/按名搜索全部排除两行。另注：external_ids 表主键 (source, external_id) 使「两行共享同一映射编号」在新 schema 下无法再产生。
- 149h：HTTP `GET /api/library/catalog/conflicts` 路由存在（隔离服务实测返回 conflicts 键；桌面 CatalogConflicts.vue 消费该接口，本子任务未验桌面呈现）。

名称库译名出处（隔离 SQLite + 真实函数）：

- 155a：upsert 社区译名（kind=community、source=bangumi、evidence=[bangumi/146598]）→ hydrate 完整保留三字段。
- 155b/155c：`local_candidate` 与 `confirmed_candidate` 均保留 community/bangumi/evidence，人工采用不再以 manual 写入。
- 155d：确认采用后 `compute_safe_meta_patch(confirmed=True)` 的 meta_updates 中 title_zh_kind=community、source=bangumi、evidence 原样——出处贯通到项目写入。
- 155e：篡改候选 kind 为 official 再采用 → 抛「本地名称库记录已变化，请重新搜索」，出处不可伪造升级。
- 155f：旧行译名无 kind → 显示 unknown、source 为空、evidence 为空，不冒充 manual/official。
- 155g/155h：`title_provenance` 对无 kind 的 bangumi 候选给 unknown+bangumi 证据；无来源候选才给 manual。
- 155i：`record_from_project`（社区译名项目）学习入名称库后 kind/source/evidence 完整保留。
- 155j：同号重 upsert 不带 kind → 保留原 community 出处不被降级清空。
- 155k：官译（official/steam）重 upsert 正常更新出处与编号。

## 145–149 + 155 逐条判定表

| # | 判定 | 证据（输入 → 实际输出） |
|---|---|---|
| 145【中】批量同名同引擎无旁证静默归并 | **已修复** | 探针 145a/145b/145d：同名无编号无社团、Unity 同名异社团、仅别名命中三种变体批量入库均 imported=0/merged=0 进待确认，已有 meta 逐字节未变；145c 同名+同社团+原名一致才自动归并，符合口径。定向单测 Moon/Prey/Unity 同名等用例全过（真实 Unity 样本 1 例环境跳过）。 |
| 146【低-中】编号多义静默无匹配/静默新建 | **已修复** | 探针 146a 重复 AppID、146b 双号分指、146c 单项目自冲突均进 ambiguous_ids 待确认并列全部候选与原因，项目数零增长；146d 选中已删除项目 404 不新建。 |
| 147【低-中】自动补全不回写 steam_app_id/external_ids | **已修复** | 探针 147a–147c/147g：steam_app_id 与 external_ids（含 vndb 等扩展来源）均回写、大小写规范化、旧映射合并；147d/147h 冲突抛错不覆盖；147f 非法编号不写。单测《洗脳学園》双编号重开/名称库反查/Steam 直查用例通过。 |
| 148【低】手动排序精确同名无旁证标 same/90 | **已修复** | 探针 148a uncertain/79 与 evaluate 一致；148b 同社团仍 same/100、148c 异社团 conflict、148d/148e 别名/译名-only 不标 same、148f 本地候选保持人工复核。 |
| 149【低】旧库污染无清单、lookup 隐藏第二 RJ | **已修复** | 探针 149a 冲突清单列出双 RJ；149b 双向 lookup 全 None 不再隐藏；149c 搜索/预览排除；149d 预览后污染采用被拒；149e–g 共享旧列 RJ 双向清单+全排除。原污染行留存供核对（未自动删行），与修复记录一致。 |
| 155【低】名称库不存译名 kind/source、采用冒充 manual | **已修复** | 探针 155a–155d 学习→候选→确认→写入全程保留 community/bangumi/evidence；155e 篡改 kind 被拒；155f 旧行 unknown 不冒充；155i–155k record_from_project 与重 upsert 出处不丢失。v1→v2 迁移备份/回滚由 test_catalog_candidates 用例覆盖并通过。 |

## 候选新问题

无新的误写/覆盖类候选。以下为边界观察，均已核为设计口径或非生产路径，不单列编号：

- 观察 1（147e）：旧项目顶层 steam_app_id 已清空但 external_ids 映射残留时，同号候选会回填顶层。经界面清空的路径有 sync_edited_store_ids 同步删映射，此状态仅存于修复前旧数据，属自愈而非推翻用户清空。
- 观察 2（148g）：RJ 一致时标题 FD/社团差异仍标 same/100。上一轮已评估为「编号即同一发行条目」设计口径的低风险残留，本轮行为未变。
- 观察 3：直调内部 `GameCatalog.upsert_work` 以 kind=machine 可覆盖已有官译名；生产调用方全部走 `record_from_project`，该路径先剥除机翻译名，界面/自动路径不可达。

## 未验项

- 桌面呈现：待确认候选列表、CatalogConflicts 冲突清单、TitleProvenance 出处展示在桌面端的实际渲染与手选体验未验（VM 无桌面；前端 installationIdentity/catalogProvenance Vitest 因 worktree 无 node_modules 未复跑，属广面回归范围）。
- 真实 Unity 样本（Karlson/Untrust Us）同名归并 1 例环境跳过，已用构造 app.info 变体覆盖同逻辑。
- 在线站点实时响应未验：候选均为构造/记录回放，未打真实 Steam/DLsite/Bangumi 接口。
- 用户真实旧库污染存量规模未查（按任务要求未动真实数据）；冲突清单对真实库的实际条目待真机/主线核对。

## 清理

- 探针脚本与隔离数据（/tmp/v2019_probe_A*.py、/tmp/v2019A_*、/tmp/v2019A2_*）已删除；隔离 HTTP 服务随探针进程结束已停。
- worktree 未改任何代码，结束 `git status --porcelain` 为空、HEAD 仍为 ba60e10。

---

## 附录 B：封面与译名子报告全文

# KotoDeck v0.20.19 子任务 B：问题 150-154+156 复验与封面译名专项残留确认

基线隔离 worktree `~/workspace/projects/KotoDeck-v2019-test` detached ba60e10 v0.20.19。只读不改代码，探针全在 /tmp，未操控用户电脑、未动真实数据。结束 git status 干净。

## 结论摘要
- 150、151、152、153、154、156 六条全部已修复（实跑+独立探针变体均通过），无部分修复。
- 专项残留：旧库冲突清单已补（149）、译名出处已贯通（155）、桌面证据交互已部分补（TitleProvenance 多处展示）；其余残留仍在（卡片方向/标题可见性排序、图片用途/发行版/来源条目ID独立字段、社区惯用名实际用法证据/地区/去重、标注集指标、编号逐字段出处、跨商店发行版关联）。
- 候选新问题 1 条【低】B-1：DLsite 官译【英文版】等未列举发行版前缀仍保留。

## 实跑结果
定向单测：`python3 -m unittest tests.test_batch_cover_recovery tests.test_cover_submission tests.test_scraper_title_provenance tests.test_routes_validation tests.test_catalog_candidates` → Ran 42 tests OK (skipped=1，TheCharliesTrial 样本缺失)。
独立探针（/tmp/v2019_probe_B*.py，本地 HTTP 隔离服务器+mock DLsite+临时项目）：
- 152 变体 13 例：sample/preview/img_smp1/screenshot/ss_1/cover_sample/sample_cover/title_preview/mySampleArt/preview_title/titles1 内 sample/renpy title_sample 全部 NONE（不自动入选）；正常 cover.jpg 入选。
- 154：manual 清空后单条 fill 返回 '' 且 meta 仍空；翻译期间手工改值不被覆盖（meta=手工检索词）；批量 fill manual 清空返回 0 不回填。
- 156 前缀：【日文版】【简体中文版】【繁體中文版】【中文版】【日語版】均剥离得纯译名；【英文版】【DLsite版】保留（B-1）。
- 151：manual 慢下载进行中完成 manual 快下载，慢下载发布抛 ValueError「封面已更改，请重试」，最终封面=快下载文件。
- 156 缺图：manual 文件丢失 flags=(True,False,True)，自动下载成功发布 source=dlsite；manual 文件存在时自动下载被拒「当前使用手动封面，已跳过自动替换」，原图不变。

## 150-154+156 逐条判定表
| # | 判定 | 证据 |
|---|---|---|
| 150【中】旧入口撤销抹手工清空 | 已修复 | 定向 test_legacy_http_task_manual_clear_during_download_survives_undo_and_refill + test_legacy_after_snapshot_containing_manual_clear 通过：旧 HTTP 入口下载期手工清空、撤销、再补全后仍空且 kind/source=manual；旧快照夹带手工清空亦兼容 |
| 151 迟到 manual 覆盖手选 | 已修复 | 定向 late_gallery/newer_gallery 两例通过；独立探针慢 manual 被拒、快图保留（见上） |
| 152 sample/preview 自动封面 | 已修复 | 定向 sample_only 回退图标+手选可用通过；独立探针 13 变体全排除、正常 cover 入选 |
| 153 乱序撤销部分恢复/零恢复消费 | 已修复 | 定向 out_of_order_alias_batches_can_retry_without_partial_undo、alias_only_same_second、old_history_without_after_retry、partial_project_failure_retries_only_pending、undo_dual_ids 五例通过 |
| 154 隐藏检索词无保护 | 已修复 | 定向 hidden_title_edit_during_translation_and_manual_clear_survive_reload 通过；独立探针单条/批量清空不回填、翻译期手工值不覆盖 |
| 156 DLsite 前缀+manual 缺图堵死 | 已修复 | 定向 dlsite_rejects_unchanged_original_and_edition_prefix、missing_manual_recovers_online_but_reappearing_file_is_protected 通过；独立探针五种中文/日文前缀剥离、缺图自动修复、现存 manual 保护 |

## 专项残留逐项确认表
| 残留 | v0.20.19 状态 | 证据 |
|---|---|---|
| 旧库冲突清单 | 已补，不再残留 | catalog.list_conflicts + GET /api/library/catalog/conflicts + CatalogConflicts.vue；test_catalog_candidates 污染行清单/双向排除/预览后污染拒绝通过。原行留存供核对，无自动清理（设计） |
| 卡片方向/标题可见性排序 | 仍残留 | metadata_selection 无方向/标题可见性评分；CoverImage.vue 仅比例失配>1.42 时 contain，否则 object-cover 裁切。显示质量问题，不误写 |
| 图片用途/发行版/来源条目ID标注 | 仍残留 | 项目仅 cover/cover_source/cover_url_remote/cover_is_icon，无 purpose/edition/source_external_id 独立字段（grep 无） |
| 社区惯用名实际用法证据/地区偏好/转载去重 | 仍残留 | 社区名仍只入别名，无独立攻略/汉化/评测证据结构；保守不误写 |
| 标注集召回/精确率/覆盖率 | 仍残留 | test_metadata_recorded_samples 9 例记录回放，无 30-50 款标注集与三项指标计算 |
| 编号逐字段出处 | 部分补、仍残留 | 译名 kind/source/locale/evidence 已贯通（155，TitleProvenance 展示、catalog 保存）；但 rj_code/steam_app_id 本身无逐字段来源（目录标签/配置/商店/人工）记录 |
| 跨商店发行版关联 | 仍残留 | 无 VNDB 发行记录/官方链接关联逻辑，各商店编号独立核验（147 已回写 AppID/external_ids，关联沉淀改善但无发行版关系模型） |
| 桌面证据交互 | 部分补 | TitleProvenance 已在批量预览、ProjectInfoModal、ProjectMetadataLookup、CoverScrapeGallery、DetailOverviewTab 展示译名性质/来源；封面用途/发行版证据仍无展示（与用途字段残留叠加） |

### v0.20.30 专项修复记录 · 2026-12-31

逐项核对 v0.20.25 的统一卡片显示和 v0.20.26 改动随 v0.20.27 交付的同版渠道、译名候选确认及回写保护。本轮沿用这些入口。旧库冲突清单继续由 `CatalogConflicts.vue` 和 `catalog.list_conflicts` 提供，`test_catalog_candidates.py` 覆盖历史冲突。

- **卡片方向与标题可见性修复记录 [部分修复]**　`core/library/cover_candidates.py`、`metadata_selection.py`、`steam_scraper.py` 和 `desktop/src/api/coverLayout.ts` 将布局传入检索、预览和自动选图，按方向、裁切、有效像素、用途和可用的 `cover_title_visible` 证据打分。`test_cover_channels.py`、`searchAndCoverEnhancements.test.ts` 回放 Summer Pockets 897220，横卡首选 616×353、竖卡首选 600×900。缺标题区域标注时仅能估算，20 张风险图双布局可读性待核。
- **图片用途、发行版、来源条目 ID 修复记录 [已修复·2026-12-31]**　`cover_channels.py`、`cover_candidates.py`、`cover_storage.py`、`metadata_scraper.py` 和 `batch_scrape.py` 将 `cover_role`、`cover_release_id`、`cover_external_id`、`cover_edition_title` 贯通到实际采用图的 `cover_evidence`。`test_cover_channels.py` 对照 r71942、r102263 和 RJ01055128，覆盖首选失败回退、手选与撤销。
- **社区惯用名修复记录 [部分修复]**　`title_usage.py`、`title_candidates.py`、`routes_project_media.py` 和 `TitleUsage.vue` 支持录入攻略、评测、汉化与讨论的链接、摘录、地区和原发。`communityTitles.ts` 按简繁及地区排序，对原发、同站和重复摘录去重。有实际用法且至少两个独立出处才提示惯用名候选。社区与机翻均须人工确认。`test_title_usage.py`、`communityTitles.test.ts` 用 Butterfly Soup 的 Bangumi 242738、VNDB v21875 和报告摘句核查。独立文章存档不足，自动采集和无原发标记的改写转载识别待补。
- **标注集与三项指标修复记录 [部分修复]**　`tests/fixtures/metadata/cover_title_samples.json` 按作品拆分 39 款（开发 28、保留 11），取自 12 月 23 日接口对照报告、对照清单和测试输出。`scripts/audit_cover_title.py`、`tests/test_cover_title_audit.py` 以原目录名查询预填的隔离名称库，当前本地前三召回为封面 37/37、译名 16/16，保留集 11/11、7/7。历史自动写入中可判定的精确率为 37/37、16/17（94.12%），保留集 11/11、7/8。正确覆盖率为 37/37、16/16。译名应留空却写入「時姦勇者」1 例。封面 2 款、译名 22 款缺独立真值，分别含 2、12 次未判定写入。历史候选顺序未归档，线上前三召回、全部写入精确率与新版本线上覆盖率待核。
- **编号逐字段出处修复记录 [已修复·2026-12-31]**　`store_provenance.py`、`id_evidence.py`、`catalog.py`、`storage_migration.py`、`IdentityReviewPanel.vue` 为 RJ 和 Steam 分别保存 `id_sources`，旧值无证据时显示未知。名称库 v3 迁移先备份。`routes_project_media.py`、`batch_scrape_helpers.py`、`batch_scrape.py`、`analytics.py` 写前查归属，冲突返回 409 或批量失败，写后并发冲突报告部分写入并保留撤销。`test_catalog_candidates.py`、`test_metadata_recorded_samples.py`、`identityReview.test.ts` 用洗脳学園 RJ318008 / 3773380 覆盖两种出处、分属两条记录、重载、人工确认、迁移中断和回滚。
- **跨商店发行版关联修复记录 [已修复·2026-12-31]**　`edition_lookup.py`、`store_provenance.py`、`scrape_matcher.py` 对照官方 Windows 完整发行外链，区分同版 `same_release` 与其他版 `related`。已有发行号但缺同版证据时拦截第二商店编号。`batch_scrape_history.py` 同时快照发行号、关联与出处，保护后续确认。`test_release_evidence.py` 以 v20424 的 r71942、r102263（3418570）及 r72534（VJ013550）核对跨版、旧项目缺关系、同记录双店变体、撤销及重新确认。
- **桌面证据交互修复记录 [已修复·2026-12-31]**　`CoverProvenance.vue`、`CoverOptions.vue`、`CoverScrapeGallery.vue`、`ProjectMetadataLookup.vue`、`BatchScrapePreviewPanel.vue` 和 `DetailOverviewTab.vue` 复用同一证据展示，覆盖已选图、搜索、画廊及批量预览。`searchAndCoverEnhancements.test.ts` 核对用途、发行名、来源编号及缺字段回退。

## 候选新问题
### B-1【低】DLsite 官译未列举发行版前缀仍保留
探针：zh_CN 字段「【英文版】退货兔子4」「【DLsite版】退货兔子4」原样作 title_zh；metadata_scraper.py:105 前缀正则仅列日文/日语/日本語/简繁中文/中文版。中文名带英文版前缀场景罕见，属显示质量，可扩正则或通用【*版】剥离（注意防误剥作品名本身含）。

## 未验项
真机卡片显示/裁切抽查、在线站点实时响应、TheCharliesTrial 真实样本（单测 skipped）、多进程并发写锁、动图封面桌面渲染。

## 清理
探针脚本 /tmp/v2019_probe_B.py、B2、B3 与临时目录在 /tmp，未改 worktree 代码，git status --porcelain 为空。

---

## 附录 C：132–144 复验与广面回归子报告全文

# KotoDeck v0.20.19 回归子报告 C：132–144 复验 + 广面回归 + 前端自动化

- 日期：2026-12-28；对象：隔离 worktree `~/workspace/projects/KotoDeck-v2019-test` detached `ba60e10`，握手版本 0.20.19。只读不改代码（`npm install` 在 worktree 内、package-lock 改动已还原，结束 `git status` 干净；node_modules/dist 为忽略产物）；破坏性只在 /tmp 隔离副本；真实样本只读；未操控用户 Windows 电脑。
- 方法：逐条按 v0.20.17 报告附录 A/B/C 原复现独立实跑（变体样本/改名改数，不只跑修复方单测）；隔离后端 `run_server.py --port 18791 --data-dir /tmp/kd-v2019-c-data`，测完已停。探针：`/tmp/kd_c_probe1.py`、`kd_c_probe1b.py`、`kd_c_probe2*.py`、`kd_c_api*.py`。
- 验收边界：K2 原包未取得，Hxv4 用同构异常包（空首段后第二段索引首块 Hxv4/14 字节）验证。

## 结论摘要

- 132–144 共 13 条全部判定**已修复**，修复记录属实，无部分修复/未修复。
- 广面回归：扫盘 15/15、入库 15/15（open 全 200）；代表性提取与上轮一致（Butterfly 64/已翻 2、Witch House 967、kirikiri 5,157、Charlie 344/2、3dcube 176、Nothing 201、Sky Above 192）；API 冒烟 200、无/错 token 401。1 条候选新问题 C-1【低-中】（scan→open 引擎口径不一致，renpy-old-digital，v0.20.17 已存在、非本轮回归）。
- 前端：Vitest 33 文件 131/131；build（vue-tsc+vite，--configLoader runner）通过 6.41s；Playwright 2 条均因 VM 缺 msedge launch 失败，列未验（环境问题）。

## 132–144 逐条判定表

| 项 | 判定 | 独立实跑证据 |
|---|---|---|
| 132 审计空转 exit 0 / score 0/0 | 已修复 | `audit_kirikiri.py sample` 空目录、非吉里吉里（仅 readme）、`--encoding bogus`、Hxv4-only（同构包）均 exit 2 中文「未找到可抽验的 KAG 文本…positions=0 decoded=0 issues=N」（Hxv4 带首项提示）；真实样本强制 cp932/utf-8 均 exit 2、issues=25、提示 BOM 不符；真实样本正常 sample exit 0 打印 `positions=5418 decoded=25 issues=0`；清空 review 后 score exit 2「精确率需逐项判定全部抽样位置」，0/0 不能通过。 |
| 133 Wolf 进度分母含中文免送翻 | 已修复 | 变体样本（Chinese 3 条 + 通用英文 1 条）选 zh：unique=4、skipped_localized=3、untranslated=1、translation_total=1，项目 stats total_unique=4、missing=1（修复前 missing=4 口径）。 |
| 134 备份/缩写语言目录漏入通用 | 已修复 | English/English_backup/Chinese_old/Japanese.bak/chs/cht/jpn/eng/kor/English (US)/zh-Hans 各 1 条独有句：ja→仅 jpn、zh→chs+cht+zh-Hans、ko→kor、en→English+eng+English (US)、unlocalized→0、auto→ja；所有选择 text（通用）=0，备份三目录从不入选。 |
| 135 超大文件先占 400 额度 | 已修复 | English 下 400 个 >2MB 稀疏文件 + 1 可读 `zzz_good.txt` 选 en：languages.en={total:401, scanned:1, ui_items:1}，skipped_size=400、skipped_file_limit=0，可读句入选 unique=1。 |
| 136 空结果旧快照 retained 锁死 | 已修复 | 仅中文样本提 zh（1 条）后选 unlocalized：retained=false、unique=0、快照清空（明确选择可清）；对照缺失语言路径（ja 成功后选不存在的 en）：retained=true 保留旧句并中文说明，保护仍在；过期 confirm_empty 再发报「提取结果已变化…」不误清。前端二次确认弹窗未实点（见未验）。 |
| 137 非对象 JSON / 目录被删 500 | 已修复 | 真实 HTTP：extract body 为 `["ja"]`/`"ja"`/`null`/`true`/`123` 均 400「请求体必须是 JSON 对象」；隔离副本入库后删目录，前台与 background 提取均 400「游戏目录已移动或删除，请重新定位游戏目录后再提取」。 |
| 138 审计区域名不校验/三合一报错 | 已修复 | `--window openning:…`/`foo:…` exit 2「未知窗口区域…可选 opening, middle, branch, ui」；重名 exit 2「窗口重名：opening」；越界 exit 2「窗口行号越界…有效范围 1-271」；脚本不存在 exit 2「未找到可读的窗口脚本…核对逻辑路径和大小写」，三类已分开。 |
| 139 审计报错英文透传 | 已修复 | 文件当目录 exit 2「游戏路径不是目录」；未知子命令/未知参数中文「参数错误：…可用 --help」；score OUT 不存在「审计路径不存在」；OUT 已存在「审计输出路径已存在」；review 坏 JSON「review.json JSON 格式错误（第 1 行，第 2 列）」；缺键「review.json 缺少字段：coverage_notes」。无英文堆栈/Errno。 |
| 140 空白 ks 误报编码 / data.xp3 目录静默 | 已修复 | 纯空白 .ks 提取 reason「data/scenario/a.ks · 脚本内容为空」+OCR 引导，state=ocr；名为 data.xp3 的目录 issues=[「XP3 路径是目录，已跳过，请检查归档文件」]，reason 明示，不再静默。 |
| 141 OCR 提示重复 / precision 不分层 | 已修复 | 3 个 Hxv4 同构包提取 reason：每包只报段/块/字节/已跳过整包（无逐条「可使用局内 OCR」），结尾 Alt+Q 引导仅一次，「共 3 项提示」；真实样本 audit sample 输出分类型分母 dialogue 46/2537、narration 53/2844、choice 0/0（无可抽位置无法评价）、ui 1/37，均带「样本量不足 100，精确率仅供参考」小样本提示。 |
| 142 scan/identify 非字符串路径 500 | 已修复 | 真实 HTTP：scan root_dir=123/数组/true、identify game_dir=123/数组均 400「目录路径 root_dir/game_dir 必须是字符串」。 |
| 143 max_depth 英文原始错误 | 已修复 | max_depth='abc'/1.25/true 均 400「扫描深度 max_depth 必须是整数」；max_depth=0→200、'5'→200（扫出 15）。 |
| 144 坏 JSON 英文 / task·未知路由 404 英文 | 已修复 | `{bad`→400「请求体 JSON 格式错误（第 1 行，第 2 列）」；非法 UTF-8 字节→400「请求体必须使用 UTF-8 编码」；不存在 task→404「任务不存在」；未知路由 GET/POST→404「接口不存在」。 |

旁证：定向单测 `test_kirikiri_audit_cli + test_wolf_extraction + test_routes_validation + test_routes_translate + test_kirikiri_resources + test_kirikiri_extraction` Ran 54，OK（skipped=6）。

## 广面回归结果

- 扫盘：样本根 `kotodeck-test-games-download` scan 200，count=15；逐款 open 全部 200，入库 15/15；逐款 extract 全部 200。
- 提取对照（total_unique/已翻）：Butterfly 64/2 ✓、Witch House 967/0 ✓、kirikiri-true-remembrance 5,157/0 ✓（scenes 3,128、dialogues 5,381、ui 37、scripts 25，与上轮一致）、Charlie 344/2、rpgmv-3dcube 176、NothingWINDOWS 201、Sky Above 192、其余 0 句中文 reason（godot×2、nscripter、tyrano-christmas、unity×2、wolf-madfather）。renpy-old-digital 见候选 C-1。
- API 冒烟：handshake 200 version=0.20.19；projects/settings/tasks 200；无 token、错 token 均 401。注：本子任务自拟的 /api/collections、/api/analytics、/api/update-info、/api/llm-presets、/api/games-running 返回 404「接口不存在」——系探针路径猜测错误（非产品路由），不计问题；真实路由冒烟以 projects/settings/tasks/handshake 为准。

## 前端自动化数字

- `npm install`（worktree 内，186 包，package-lock 改动已还原）在前；Vitest 全量（`npm test`，含 --configLoader runner）：**33 文件 131/131 通过**，40.55s，exit 0（与 v0.20.19 独立核验数字一致；上轮 31 文件 125）。
- `npm run build`（vue-tsc --noEmit + vite build --configLoader runner）：通过，built in 6.41s，exit 0。
- Playwright E2E：实测确认 VM 缺 msedge，2 条均 `browserType.launch: Chromium distribution 'msedge' is not found at /opt/microsoft/msedge/msedge`，exit 1，环境问题非产品失败，列未验。

## 候选新问题（不定号）

### C-1【低-中】scan 识别 renpy 的目录，open 入库却降级 generic 提取 0 句（renpy-old-digital）
- 复现：scan 样本根返回 renpy-old-digital engine=renpy（game_dir 为样本根）；按该 game_dir open→项目 engine=generic，extract 200 但 total_unique=0，reason 为通用扫描未发现明文、建议重新识别。identify 同一根目录直接 400「未识别出支持的游戏引擎」；identify 其 `game/` 子目录为 renpy。
- 证据：强制 RenPyAdapter 对根目录提取 total_unique=301、已翻 8（与上轮数字一致，文本可提）；对 `game/` 子目录提取仅 181/2。`detect_adapter(根)=None` 在 v0.20.17 worktree 同样如此，故非 132–156 修复引入的回归，属既有 scan/open 口径不一致；上轮 301/8 应为按 renpy 引擎提取的数字。
- 影响：用户扫盘看到 Ren'Py、点入库却变 generic 0 句，需手动重新识别/切引擎才能提 301 句；老 Ren'Py 布局（根目录 exe + game/ 子目录）可能同类。

## 未验项

- Playwright E2E（VM 缺 msedge，实测确认）；真机界面实点（136 二次确认弹窗、133 进度条呈现、141 reason 呈现）未验，前端以 Vitest+build+后端字段判定。
- 真实 K2 12 包 Hxv4 原包未取得，Hxv4 均为同构异常包验证；W1 真机多语言实样未复验（133/134 以构造变体样本验证口径）。
- Python 全量未在本子任务复跑（定向 54 项 + 广面 API 实跑）；全量数字以主流水线独立核验为准。

## 清理

- 隔离后端 18791 已停（握手无响应确认）；隔离数据/探针在 /tmp/kd-v2019-c*、/tmp/kd_c_*.py，可整目录删除。
- worktree git status 干净（package-lock 已还原）；未动用户真实数据与 Windows 电脑。

## 阶段三 真机样本补测（2026-12-28，v0.20.20 真机）

- 真机一键升级：设置「通用与更新」检查更新发现 v0.20.20（KotoDeck_0.20.20_x64-setup.exe），一键下载并静默升级、自动重启；后端版本 v0.20.20，设置保留（暖纸白 Paper、突出中文译名+原名副标题、Microsoft YaHei、OCR 快捷键 Alt+Q、启动自动挂载词库均与升级前一致），游戏库仍为空、未动真实数据。
- 样本入库：批量扫盘 `D:\download\KotoDeck测试` 发现 15 款、全部勾选入库成功（已入库 15 款）。卡片封面/图标与标题显示正常（Butterfly Soup、The Charlies Trial 有封面图，3 D魔方rmmv 显示官中，其余多为图标+未翻译）；renpy-old-digital 卡片无封面（手柄占位图）、标题 renpy old digital、引擎 renpy。
- 提取：renpy-old-digital 翻译流水线提取文本完成，共 181 句（内层启动器布局，与 157 修复记录数字一致），进度 1%（2/181 已翻）。
- OCR 伴随窗：悬浮窗可打开（单次截屏/连续 OCR/局内修译，Alt+Q 框选）；框选游戏像素字体蓝底标题未识别到文字并给出明确提示（缺日语语言包、未配置大模型）；框选清晰界面文字识别成功（STEP 1→步骤1 等），引擎 winocr 正常，像素字体未识别属字体/环境限制，不计新问题。
- 局内启动：原版启动正常进入游戏（Digital: A Love Story 标题画面，状态栏显示正在运行）；开始游戏（自动挂载）崩溃，见新问题 159。

### 新问题 159【中】旧 Ren'Py（2010 年版）挂载 loader 语法不兼容，开始游戏即崩溃
- 复现：renpy-old-digital（构建 2010-03-01）点「开始游戏」自动挂载非侵入式补丁后启动，游戏弹出 traceback：`Syntax error on line 78 of ...\renpy-old-digital\game\game\00_nexttrans_loader.rpy`；点「原版启动」则正常进入游戏，且原版启动会卸载补丁。
- 证据：loader 文件头自称兼容 Ren'Py 6.99/7 Python 2.7 与 Ren'Py 8 Python 3；第 78 行为 `return b""`，bytes 字面量为 Python 2.6+ 语法，该游戏自带 Python 2.5 时代运行时无法解析，整份 loader 编译失败。157 修复后旧布局能正确入库提取，但挂载启动仍崩。
- 影响：老 Ren'Py 游戏（6.99 之前）点开始游戏必崩，用户只能原版启动、无汉化挂载，且崩溃以 traceback.txt 形式呈现、无中文提示。建议：挂载前按引擎/运行时版本判断，旧版生成兼容 loader（去掉 b"" 等新语法）或禁用挂载并明确提示只能原版启动/OCR。

- 修复记录 [已修复 · 2026-12-28] — v0.20.21 采用禁用旧运行时挂载方案。
  - `adapters/base.py`、`adapters/renpy/{compat,adapter}.py` 识别旧式引擎版本串和启动器、lib 目录下的 Python DLL。检测到 Ren’Py 早于 6.99 或 Python 2 早于 2.7 时，在写入 Loader 和词典前拒绝挂载。`core/runtime/launch_service.py` 在检查词库指纹前清理旧补丁及编译缓存，清理失败则停止启动。正常启动和原版启动都走原版，退出后不恢复旧补丁。
  - `core/library/{project,quality_queue,packaging}.py`、`server/routes_translate.py` 和 `desktop/src/` 下的 API、快启抽屉、工作台、版本与导出等入口按当前安装判断能力。禁用挂载、全自动挂载流水线和独立补丁 ZIP，提示仅原版启动、可用局内 OCR。离线提取仍可用。
  - `tests/test_adapter_renpy_compat.py` 用授权 Digital 实样副本验证内外层路径、引擎与 DLL 单独判定、挂载前零写入、残留及清理失败拦截。`desktop/tests/unit/p2UxSemantics.test.ts` 验证提示与挂载开关。全量 `scripts/check.ps1 -Full -SkipNpmCi` 通过，Python 518/518、Vitest 33 文件 132/132、Playwright 2/2、Vue 构建 1,768 模块、Rust cargo check --locked 通过。
  - 真机复验使用 `renpy-old-digital` 临时副本和隔离 APPDATA，确认 Ren’Py 6.10.2e / Python 2.5，提取 181 句、已翻 2 句。手动挂载被拦截。开启自动挂载，通过 `launch_game_project` 分别从 v0.20.20 遗留补丁且词库指纹一致、干净目录启动真实 `Digital.exe`。两次都以原版启动，探活后第 4、8 秒检查到可响应的 1024×640「Digital: A Love Story」窗口，未生成 traceback.txt，退出后无 Loader、词典或挂载指纹。
