# KotoDeck Telegram Desktop 整批入库测试修复补页 · v0.20.30

仓库测试目录与本机 Muse 副本路径均缺少同名原报告。下列问题摘自 2026-12-31 任务说明，修复状态和验证范围限代码及自动化测试，供 Muse 归入原报告。

## 168 Peeping Office Worker 与 Peeping Office Worker v1.1.2 同作品两版本扫盘未识别归并、未进待确认队列，分别入库。应识别为同作品新版本自动归并，或至少进待确认队列。

**修复记录 [已修复·2026-12-31]**　`core/library/identity.py` 按引擎和去版本原名索引同批待导入项，沿用既有作品匹配与编号冲突检查。强指纹一致可归并，仅版本差异且缺开发商证据时进入待确认。`tests/test_installation_identity.py` 覆盖两种顺序、内部标题版本、冲突编号与续作、关闭自动归并及 12 月 23 日 #15 的 Horny Doge 指纹，5 个相关单测通过。

## 169 BLACK SOULS II 译名带广告尾巴「简体中文版--更多游戏，欢…」未清洗。译名清洗应剥离此类渠道广告后缀。

**修复记录 [已修复·2026-12-31]**　`core/library/name_parser.py` 在拆分文件名之前识别招揽语，`chinese_detector.py`、`local_anchors.py`、`batch_scrape_helpers.py` 和 `title_candidates.py` 统一清洗译名、检索词与候选，保留来源原文。`project.py` 清理旧项目卡片回退的原名和名称，`server/routes_library.py` 与 `routes_project_media.py` 保护手工确认值。`tests/test_import_channel_metadata.py`、`test_batch_cover_recovery.py` 回放 BLACK SOULS II 原串、分隔符已变为空格的旧值、仅剩广告、有效中文名和手工确认，覆盖误删反例。

## 170 ギャルベヤ图标与 3D魔方rmmv 相同，疑似 RPG Maker 默认图标被当封面。默认/占位图标应识别并走占位或渠道补图，不要当正式封面。

**修复记录 [已修复·2026-12-31]**　`core/library/cover_extractor.py` 拦截已知 RPG Maker 默认图及对应 EXE 回退。`cover_storage.py`、`project.py` 识别同引擎不同作品复用的自动图标，将摘要保存到各自项目，列表和详情统一显示占位，允许渠道补图。一个项目手选后另一个仍保留占位。`tests/test_import_channel_metadata.py` 用ギャルベヤ、3D魔方rmmv 的报告名称、已知模板摘要前缀和隔离的同图样本覆盖缺摘要旧项目、单项刷新、重开、自动重提与手选保护。原批次图标字节未随报告提供。
