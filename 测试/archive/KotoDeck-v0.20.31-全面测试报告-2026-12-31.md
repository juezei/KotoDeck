# KotoDeck v0.20.31 全面测试报告 · 修复补页

本机仓库测试目录缺少同名原报告。以下保留任务说明的问题原文，修复记录供 Muse 并入原报告。

## 171【中】Scarlet Law 拆成三张卡

171【中】Scarlet Law 拆成三张卡：「猩红法则 v0.4.1」「猩红法则 v0.4.0（renpy·2版）」「Scarlet Law」同作品未归并。Telegram 整批时曾归入 2 版，现拆开，疑似归并/迁移回归。修复归并逻辑并提供已有库的自愈合并（不丢词库、不串句），加真实样本回归测试。

**修复记录 [部分修复]（2026-12-31）**

- `core/library/identity.py`、`merge_guard.py`、`work_identity.py`、`installations.py` 和 `id_evidence.py` 用引擎内原名补足中英文目录匹配，登记过的 Scarlet Law 名称可召回待确认候选。添加安装前核对各安装的编号及人工确认记录，冲突时返回理由。
- `core/library/work_groups.py`、`project.py` 和 `server/routes_library.py` 提供旧库归并预览、确认及撤销。`WorkGroupModal.vue`、`LibraryToolbar.vue`、`LibraryView.vue`、`LibraryGameCard.vue`、`api/workGroups.ts`、`api/client.ts` 和 `stores/appAutoMetadata.ts` 接入「游戏库 → 更多操作 → 归并同作品卡片」。选定主卡后，可从「查看归并安装」打开各原项目工作台。归并只存卡片关联，各项目继续读取自己的 SQLite、旧 JSON、译文包和安装快照；编号或路径归属冲突的卡片须先核对。
- 单测 `tests/test_work_groups.py` 回放 #171 三个卡名、ADR 记录的 Scarlet Law 目录拼法及仓库 `v095_project` 留档，验证跨语言命中、归并撤销、重复请求、失败重试、编号冲突和同一句在不同项目独立保留人工锁定译文。Python 定向回归 53 项，50 通过、3 跳过。Playwright `workGroups.spec.ts` 回放三卡核对、单卡展示、从「查看归并安装」进入归并详情和撤销，并覆盖从归并详情打开原工作台。
- 残留：缺少 Telegram 整批入库原报告和原三卡项目数据库。安装目录和编号冲突使用隔离数据验证。原三卡如有重复路径或 Ren’Py 根目录与 `game` 子目录重叠，系统会拦截归并，需先核对实际安装归属。

## 172【中】官中无法手动确认

172【中】官中无法手动确认：My Bully is My Lover 用户确认是官中（官方 AI 翻+人工精校，可能）但确有漏抓。现状标「中文待核验」，点「核验来源」无可见变化、无手动标记入口，库卡显示「翻译中 0%」。要求：允许用户手动确认中文来源（官中/社区汉化/内置机翻/未知），确认后标签与默认行为更新（官中默认不自动跑流水线），工作台/提取/运行期查漏入口常开可补漏抓，卡片状态不再误导显示翻译中 0%；手动确认值后台重判不覆盖。

**修复记录 [已修复·2026-12-31]**

- `core/library/chinese_localization.py`、`project.py` 和 `server/routes_project_media.py` 按安装保存四类人工来源，核验依据可选，可恢复自动检测。后台重判、同安装版本识别更新和迟到写入保留人工结果。确认官中后沿用默认跳过自动流水线的规则，仍可手动提取和查漏。
- `ProjectChineseLocalization.vue`、`api/chineseLocalization.ts`、`api/client.ts`、`LibraryGameCard.vue`、`LibraryQuickDrawer.vue` 和 `LibraryView.vue` 直接显示四种来源选择，提交后更新卡片及抽屉并反馈成功或失败。库卡根据实际任务显示「翻译中」，无任务时展示提取状态或已有译文比例。
- Python `tests/test_chinese_localization.py` 和 Vitest `chineseLocalization.test.ts` 回放 My Bully is My Lover 的仓库留档安装元数据和 `tl/chinese` 目录观测，覆盖四档标签、安装隔离、重判和迟到响应、官中升级默认行为、手动提取及运行期收录。Python 定向回归 19 项，18 通过、1 跳过；Vitest 新增 18 项通过，`wolfExtraction.test.ts` 同步检查空提取状态。运行期漏句使用隔离测试文本，需授权脚本副本的旧单测跳过。

## 两项共同门禁

完整门禁 `.\scripts\check.ps1 -Full -SkipNpmCi` 通过（184.17 秒）。Python 729 项，682 通过、47 跳过，含 Windows 8.3 短路径用例；Vitest 39 文件、192/192；Playwright 8/8；vue-tsc 与 Vite 构建通过（1,825 模块，Vite 3.06 秒）；Cargo check --locked 通过。
