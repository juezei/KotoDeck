> **历史设计规格**：保留原方案及实施证据，架构入口见 [ARCHITECTURE](../../docs/ARCHITECTURE.md)。现行业务口径见 [ADR-013](../../docs/DECISIONS.md#adr-013中文有无来源标签统一词库与独立抓取率口径)，译名分档规则继续有效。

# KotoDeck 游戏入库封面、中文译名与文本抓取增强方案

2026-12-28　·　v0.20.21　·　提交 `eda74d5`　·　Windows / Python 3.13.2

**第一轮最值得做的是让入库能说明“凭什么认定这款游戏”，让提取能说明“哪些剧情读到了”。** 在同一款 Butterfly Soup 上，现有流程报出 64 条，但其中没有一句对白或旁白。把包内已有的源码交给现成解析器，排除预告片后仍得到 **5,140 条去重候选**。与此同时，两款不同的 Tyrano 游戏藏着字节完全相同的标题背景。如果只扩大扫描范围，两款游戏可能同时换上同一张图。

## 1. 怎么排期

| 顺序 | 玩家会看到的变化 | 本轮依据 | 建议投入 |
|---|---|---|---:|
| P0 · 先拦住错认 | 说明文件里有多个商店链接时列出冲突。中文菜单文本不再充当游戏名 | 合成样本被判可自动归并到另一作品，置信度 0.98。另一个样本入库名为“开始游戏” | 3–5 人日 |
| P0 · 让剧情缺口可见 | 工作台区分对白、选项、界面和失败脚本。Ren’Py 可从包内源码补抓 | Butterfly Soup 有 5 个编译脚本读取失败，当前 `audit_missed=0` | 4–7 人日 |
| P0 · 保护重提结果 | 切换版本时显示对应的文本，重提后保留已收集的运行期独有句 | 两个临时版本切换后读到对方的句子。重提会丢失已导入的运行期独有句 | 3–5 人日 |
| P1 · 同时改善封面和译名 | 用安装内原名找作品，按需补查开发商，展示同版候选及来源 | Digital、魔女之家换用内部标题后都找到了更相关的条目。Steam 实测能补齐缺失证据 | 3–5 人日 |
| P1 · 改善实际卡片 | 本地首图无效就继续找，识别模板，横竖卡分别预览 | 15 款首轮只有 1 张非图标封面。历史 55 张非图标中有 20 张按横卡规则会裁掉超过 20% 的画面 | 3–5 人日 |
| P2 · 扩展抓取范围 | 先做 Digital 消息、May Sky 明文脚本，再用运行期记录和 OCR 查漏 | 分别定位到 142 条新消息候选、3,559 行待解析的显式文本 | 5–9 人日 |

人日为立项时估算，实机对照与人工标注另计。原研究以 v0.20.21 为基线，v0.20.22 的交付与待验范围见以下状态和各节实施记录。

| 优先级 | v0.20.22 实施状态 | 剩余工作 |
|---|---|---|
| P0 · 作品身份 | [已实施·2026-12-29] 安装级编号证据、冲突确认和本地标题纠错 | §4.1–4.2 |
| P0 · 剧情结构 | [部分实施] Ren’Py 包内源码补抓、结构与来源审计、场景和全量词典筛选已接入 | 稳定人物 ID 筛选、跨引擎归属和独立人工抽样。见 §6.1、§6.5、§7.1 |
| P0 · 重提保护 | [已实施·2026-12-29] 切版本隔离原文，重提保留运行期独有句与锁定译文 | §6.4 的近似查漏和挂载复核属于后续运行期工作 |
| P1 · 候选与卡片 | [部分实施] 安装原名、详情补证、发行版选择、同版图源和横竖预览已接入 | 社区惯用名使用证据、双布局人工验收、冷/热缓存批次观测。见 §4.3–5.4 |
| P2 · 扩大文本范围 | [部分实施] Digital 字面消息、May Sky 只读预览、运行期来源与其他引擎审计已接入 | OCR 近似查漏、挂载定位、第二个可读 KAG 和 NScripter 方言样本。见 §6.2–6.5 |

### v0.20.30 五项复核 · 2026-12-31

- **作品身份 修复记录 [已修复·2026-12-31] · v0.20.30**　`identity.py` 增同批版本索引，`store_provenance.py` 记录编号来源，`test_installation_identity.py` 回放 Peeping Office Worker v1.1.2，`test_catalog_candidates.py` 验证洗脳学園双编号冲突。
- **剧情结构 修复记录 [部分修复] · v0.20.30**　`compiled_cast.py` 与 `text_structure.py` 补静态可解别名和逐位置类型。`test_rpyc_reader.py`、`test_text_window_audit.py` 覆盖 Diya 与 Charlie。运行期赋值、Wolf 页和跨引擎独立源标注仍缺。
- **重提保护 修复记录 [已修复·2026-12-31] · v0.20.30**　核对 `installations.py`、`extraction.py` 与 `runtime_sources.py`。`test_installation_snapshots.py` 覆盖 A→B→A、取消、中断、锁定与运行期句回并，继续使用安装级快照。
- **候选与卡片 修复记录 [部分修复] · v0.20.30**　`cover_candidates.py`、`TitleUsage.vue` 补布局打分与人工用法依据。`test_cover_channels.py`、`communityTitles.test.ts` 核对 Summer Pockets 与蝴蝶汤。双布局实读和在线冷、热耗时缺观测。
- **扩大文本范围 修复记录 [部分修复] · v0.20.30**　`runtime_sources.py`、`RuntimeObservationsPanel.vue` 补 OCR 提示和健康检查入口，`test_runtime_records.py` 回放 Charlie。缺第二款可读 KAG 和 NScripter 第二方言的独立源样本。

## 2. 本轮复测基线

用仓库兼容性测试所用的 15 份免费游戏副本，在两个全新的临时数据根目录各跑一次。调用扫盘、批量入库和同步提取的 Python 处理函数，阻断联网，按实际识别的安装目录提取。两次均发现 15 款、新建 15 款、归并 0、失败 0，各游戏去重数相同。第二次前后比对样本目录内 5,366 个文件，路径、大小、修改时间均一致。在线站点单独用公开作品名和商店编号抽查。

- **离线封面**　1 张本地非图标封面、10 张图标、4 处空缺。卡片有图为 11/15，非图标为 1/15。图像用途还需核验。
- **离线名称**　4 款获得内部标题，2 款获得开发商，0 款读到 RJ 系列编号或 Steam AppID，1 款写入本地中文标题。样本中包含英文原名和自带中文作品，不能用 1/15 评价在线官译命中率。
- **静态文本**　7 款有输出，4 款含适配器标记为对白或旁白的条目。合计 7,140 个场景内位置、796 个 UI 位置，逐款按精确原文去重后相加为 7,081 条。位置数含重复出现，去重数不代表可付费翻译量。

| 样本 | 首轮图 | 场景内位置 | UI 项 | 去重原文 | 实际读到的内容或障碍 |
|---|---|---:|---:|---:|---|
| True Remembrance · KAG | 空 | 5,381 | 37 | 5,157 | 2,537 处对白、2,844 处旁白，选项无样本 |
| Butterfly Soup · Ren’Py 7 | 图标 | 9 | 69 | 64 | 9 处全是菜单选项，4 个正文章节和预告片的编译脚本读取失败 |
| Digital · 旧 Ren’Py | 空 | 0 | 224 | 181 | 只有 UI 项，审计报 142 处疑似漏抓 |
| The Charlie’s Trial · Ren’Py 8 | 本地图 | 251 | 119 | 344 | 227 处旁白、11 处对白、12 个选项、1 处居中文字 |
| 3D 魔方 · RPG Maker MV | 图标 | 0 | 208 | 176 | 自带中文，内部标题为 `3D魔方rmmv`，展示字段为 `3 D魔方rmmv` |
| Nothing · RPG Maker MZ | 图标 | 0 | 0 | 0 | 缺 `data/System.json`，适配器提示可能封包 |
| The Witch’s House · VX | 图标 | 1,314 | 119 | 967 | 1,308 处标为旁白，另有 6 个选项 |
| Wordless Christmas Eve · Tyrano | 图标 | 0 | 0 | 0 | 15 个 KS、48 个脚本块，未见明文对白，需区分无对白与图片演出 |
| The Sky Above · Tyrano | 图标 | 185 | 20 | 192 | 153 处旁白、32 个选项 |
| May Sky · NScripter | 空 | 0 | 0 | 0 | 发现 `0.txt` 和 `arc.nsa`，当前仅导入现成 MTool 词典 |
| Godot Pong / Survivor Wuxia | 各图标 | 0 / 0 | 0 / 0 | 0 / 0 | PCK 分别有 35 / 2,865 个资源，8 / 166 个编译资源，无匹配的明文对白 |
| Unity Mono / IL2CPP | 各图标 | 0 / 0 | 0 / 0 | 0 / 0 | 环境有 UnityPy。两份样本没有得到可用明文或现成词库 |
| Mad Father · Wolf | 空 | 0 | 0 | 0 | 只有未读的 `Data.wolf` 包，未见可扫描文本 |

默认入口用的是扫盘返回的 Digital 内层启动目录。历史报告另有外层目录 301 条的记录，复测口径固定为上表的 181 条。此前已有编号冲突过滤、名称库 v2、人工修改保护、手选封面回滚、旧版 Ren’Py 挂载限制、KAG 与 Wolf 提取审计，本报告以现行代码为准。[既有专项研究](KotoDeck-入库封面与中文译名专项研究.md) · [历次回归和目录差异](KotoDeck-v0.20.19-回归测试报告-2026-12-28.md) · [兼容性矩阵](../../docs/COMPATIBILITY_MATRIX.md) · [原文去重](../../core/common.py#L99)

## 3. 从入库到自动补全，哪些地方决定结果

| 入口 | 目前怎样工作 | 建议落点 |
|---|---|---|
| 单个文件夹 | 新建项目可开启 `auto_scrape`。先取本地图，缺图、仅图标或缺中文名时后台查询。桌面端约 3.5 秒后刷新 | 后台任务返回完成状态，避免慢请求与刷新后的补全重叠。[单个添加](../../desktop/src/views/LibraryView.vue#L191) · [后台补全](../../server/project_helpers.py#L262) |
| 扫盘批量添加 | 服务端按项目去重，最多 4 并发提本地图。桌面刷新后分 4 款一批请求 `translate-titles`，并对可重试项再试一轮 | 单个和批量共用同一份查询计划，先处理本次触及的项目，再补历史缺项。[批量入口](../../server/routes_library.py#L165) · [桌面调度](../../desktop/src/stores/appAutoMetadata.ts#L112) |
| 聚合与选择 | 单个后台入口走默认查询，批量补名支持分层检索。匹配器先核编号、主原名、开发商及版本冲突，再从通过的集合分别选图选名 | 增加证据应发生在匹配前。下载失败只尝试同样通过核验的候选。[聚合](../../core/library/metadata_scraper.py#L321) · [准入](../../core/library/scrape_matcher.py#L365) · [字段选择](../../core/library/metadata_selection.py#L126) |
| 文本提取 | 工作台可同步或后台调用适配器。自动流水线和跨版本升级也会直接调用 `extract()` | 共用提取摘要、安装校验和提交逻辑。仅修改 HTTP 返回值会漏掉流水线。[路由](../../server/routes_translate.py#L145) · [流水线](../../core/translation/pipeline.py#L66) · [升级](../../core/translation/pipeline.py#L225) |

## 4. 入库身份和译名

### 4.1 先解决“编号正确，指向的却是别的游戏”

**合成复现**　已有 Moon Oak，AppID 为 `9990001`。新游戏 Paper Night 的 README 第一行推荐 Moon Oak，第二行才是自己的 `9990002`。扫描得到首个链接 `9990001`，调用 `match_existing_project` 返回 `steam_app_id / 0.98 / auto_merge=True`。单独建项目再给它 Moon Oak 候选，匹配器返回 `matched`，预写入结果同时包含对方的中文名和封面 URL。另一例是目录标了 `RJ555555`，说明文件提及 `RJ666666`，新项目最终记录后者。这里验证到归并决策和待写字段，使用的是虚构条目与临时项目。[读取编号](../../core/library/local_anchors.py#L77) · [归并入口](../../core/library/identity.py#L117) · [初始化](../../core/library/project.py#L420) · [同号判定](../../core/library/scrape_matcher.py#L250)

建议把读取结果从“每站首个值”改成“每个安装的一组出处”，先做以下最小规则。

| 证据组合 | 归并与自动写入 | 仍可提供给用户的内容 |
|---|---|---|
| 人工确认的 ID，或安装专属编号与独立的商店原名、开发商相符 | 沿用现有冲突检查。通过后允许自动采用 | 标明来源，如“安装配置 + Steam 详情” |
| 只在通用 README 中出现，或只来自目录标签 | 用于召回。核对作品前不升为已确认编号 | 商店条目与文档文件名，允许一键确认 |
| 同站出现两个不同编号，或编号与续作、发行版证据矛盾 | 阻止自动归并和字段写入，阻止该候选写入名称库 | 在现有待确认窗口并排列出冲突值和依据，允许单独入库 |
| 无编号，独立获得的内部原名和开发商均精确一致 | 保留现有版本与交叉冲突检查 | 仅同名时展示预览，确认后再记编号 |

在 `local_anchors` 收集来源种类、相对文件、站点、编号和安装 ID。兼容现有顶层字段，新证据放可选的安装记录里。把同一决策用于扫盘、直接打开、补名、后台换图和名称库回灌，避免待确认编号在下一次刷新重新变成强证据。历史记录默认为“出处未知”，先列出可复查的冲突，人工确认后更新。详情页返回的开发商只能补充候选一侧，禁止用它同时充当本地证据。

**实施记录 [已实施·2026-12-29]**　`local_anchors.py`、`id_evidence.py`、`identity.py`、`merge_guard.py` 与 `scrape_matcher.py` 按安装记录配置、文档、目录编号和出处。冲突经扫盘与单开待确认窗口列出，`catalog.py`、批量补名和 `cover_storage.py` 拦截回写，详情 `IdentityReviewPanel.vue` 可逐项确认。为兼容旧项目，单一线索保留在顶层供召回，独立记录确认状态。双编号回归依方案改为先待确认，明确确认 Steam 后再归并。`test_installation_identity.py` 多链接、单个他作链接、目录与 README 冲突 3/3 拦截，误并、错写均 0。

**`4.1 修复记录 [已修复·2026-12-31] · v0.20.30**　`id_evidence.py`、`store_provenance.py` 分字段保留目录、配置、商店和手动来源。`catalog.py` 与 `routes_project_media.py`、`batch_scrape.py`、`analytics.py` 写前复用编号归属检查，事务内复核。单项冲突返回 409，批量返回失败原因，回写失败保留撤销。`test_catalog_candidates.py` 覆盖 RJ318008 / 3773380 分属两条记录、并发变更和 v2→v3 备份恢复。

### 4.2 修正本地译名误取与查询词损失

| 复现与影响 | 改进方式 | 首批验收 |
|---|---|---|
| Ren’Py 主配置名为 `Paper Night`。`tl/schinese/options.rpy` 先有 `Start Game → 开始游戏`，再有 `Paper Night → 纸船夜航`。新项目写入“开始游戏”，再次强制补名仍保留该值 | 先读主标题，再按同一翻译块的 `old/new` 成对匹配。直接赋值只接收明确的标题字段。区分本地化、目录推断、手填 | 调换条目顺序结果一致。仅有菜单翻译时留空。已有可疑值列入修复预览，保留人工编辑和主动清空 |
| 两个 RPG Maker 读名入口各读前 65,536 个文本字符就解析 JSON。`gameTitle` 在开头，填充 100 个 ASCII 字符时成功，填充 85,000 个时内部名和中文名均为空 | 复用一次有文件大小上限的完整解析，超过上限或 JSON 无效时记录原因。限制读取的单位明确为字节 | 大小边界、BOM、损坏文件均有回归。语种判断与内部标题共用同一份解析结果 |
| 精简的 `System.json` 写着 `locale=ja_JP`、`gameTitle=東京幻想`，没有假名时被采为中文。加入日文菜单后留空 | 显式语种优先。纯汉字且缺少中文依据时保留原名，等待本地化证据 | 日文原名、简体中文和繁体中文各做正反例。自带中文的判断与中文标题的判断独立 |
| 实样查询词 `The Charlie s Trial` 变成 `The Charlie s`，`3D魔方rmmv` 变成 `3 D魔方rmmv`。Unity 某样本读到课程项目代号 | 保存原始标题、检索变体和发行版提示。先查内部原文，再试清洗名及有意义的目录名。保留原字距供展示 | 真实标题含 Trial 时可找回，真正的试玩版仍须与正式版区分。工程代号不独占查询 |

已有中文名会触发 `has_display_title`，`force` 可跳过部分封面冷却，无法纠正已占位的误名。建议为来源可疑的旧值增加“重新核对”预览，列出旧值、新值和出处，逐项采纳并支持撤销。[本地中文检测](../../core/library/chinese_detector.py#L175) · [内部原名](../../core/library/local_anchors.py#L158) · [查询清洗和写入保护](../../core/library/batch_scrape_helpers.py#L32) · [补名分支](../../core/library/title_translator.py#L225)

**实施记录 [已实施·2026-12-29]**　`adapters/titles.py` 严格匹配标题字面量与相邻 old/new，`chinese_detector.py` 共用按字节限制 4 MiB 的完整 JSON 及显式语种。`batch_scrape_helpers.py` 保留原始字距和 Trial。`routes_project_media.py` 提供核对、采纳、撤销，手工值与主动清空受保护。菜单单独留空、调序两次均命中纸船夜航，日文和无依据纯汉字留空。身份、刮削、样本回放四组 44/44。

**`4.2 修复记录 [已修复·2026-12-31] · v0.20.30**　`name_parser.py`、`chinese_detector.py`、`title_candidates.py`、`project.py` 在解析、查询和卡片回退时清理招揽语，保留原始证据与手工确认。`test_import_channel_metadata.py`、`test_batch_cover_recovery.py` 覆盖 BLACK SOULS II 的双连字符和空格旧值。

### 4.3 用安装内部标题提高正确候选的排名

**三个实样换词对照。** 用当前查询词搜索 Digital、魔女之家和 May Sky，只有 May Sky 在任一站前 3 出现目标条目。换成安装内的原名后，三款都进入至少一站前 3，且都有封面地址，其中两款有中文社区名。仅给匹配器原名时，三款仍为 `needs_confirm`。这组小样本衡量玩家能否在候选里找到游戏，无法估算全库自动命中率。测试使用项目自带的 VNDB 和 Bangumi 搜索，每站最多 6 条。

| 样本 | 当前检索词和结果 | 可读证据与复查结果 |
|---|---|---|
| Digital | `old digital` 的 Bangumi 首条为《老人之旅》，VNDB 唯一条目也与目标不符 | 读取 `options.rpy` 的 `config.window_title = u"Digital: A Love Story"` 后，两站首条均命中，Bangumi 提供“数码爱情故事”和封面。[Bangumi 28819](https://bgm.tv/subject/28819) · [VNDB v4111](https://vndb.org/v4111) |
| The Witch’s House | `witchhouse` 的 Bangumi 返回两条其他作品 | 从 RGSS 的 `Game.ini → [Game] Title` 去掉版本和快捷键说明，以原名搜索，第 2 条为《魔女之家》，第 3 条为 MV 版。VX 样本应排除 MV。[原版](https://bgm.tv/subject/52337) · [MV 版](https://bgm.tv/subject/525135) |
| 两款 Tyrano | 安装根读不到内部标题，Sky Above 的检索词带有 Portuguese | 用既有 `resolve_tyrano_root` 解析到 `resources/app`，再次调用本地锚点读取，两款分别得到 `文字の消えた聖夜に捧ぐ` 与 `The_Sky_Above`。安装根继续用于启动和版本识别。[根目录解析](../../adapters/tyrano/adapter.py#L27) |
| May Sky | `maysky` | 明文 `0.txt` 有 `caption "May Sky"`。两种检索词均在各站首位找到 VNDB v1371 与 Bangumi 526434，日文名称一致，中文名缺失，应保留原名供确认。[VNDB](https://vndb.org/v1371) · [Bangumi](https://bgm.tv/subject/526434) |

建议在适配器公开入口提供轻量标题、开发商和资源根信息，供入库和手动搜索共用。Ren’Py 同时兼容带 `u` 前缀的字符串和归档中的 `options.rpy`，仅识别字面量。每轮先试 1 个主查询，未命中再试至多 2 个变体，按站点和条目 ID 去重，保留触发命中的变体。

**实施记录 [已实施·2026-12-29]**　适配器共用轻量标题读取；旧 Ren’Py 支持 u 字面量与归档选项，RGSS 读 Game.ini，Tyrano 走 resources/app 资源根，May Sky 读 caption。metadata_lookup 按站先查主词，总计最多三个变体，有返回则保留命中词，汇总按站点与条目去重。15 款只读回归验证五款内部标题；三款换词后的在线 Top 3 为立项时抽样。

**`4.3 修复记录 [已修复·2026-12-31] · v0.20.30**　沿用 `metadata_lookup.py` 的原名变体与站点内去重。`batch_scrape_helpers.py` 清理查询词，`identity.py` 结合内部标题召回同批版本。`test_release_evidence.py` 核对 The Witch’s House 与 MV 区分，`test_installation_identity.py` 核对 Peeping Office Worker 双向扫描及待确认。

### 4.4 站点已经搜到，为什么最后仍然没有中文名

**Steam 先搜再查详情。** 实测 `Black Myth: Wukong` 前三条分别为游戏、音乐精选集、性能测试工具。搜索适配器对这三条都返回空开发商。当本地只提供原名和独立取得的开发商 `Game Science` 时，结果是 `needs_confirm`。用同 AppID 详情替换首条后，现有匹配器给出 `matched` 和“黑神话：悟空”。去掉本地开发商、换成其他开发商、标题末尾加 2，三组对照均仍需确认。该实验使用真实响应与构造的本地条件。[关键词实现](../../core/library/steam_scraper.py#L137) · [详情实现](../../core/library/steam_scraper.py#L60) · [Steam 2358720](https://store.steampowered.com/app/2358720/)

建议在开发商缺失且本地有独立证据时，优先对原名精确匹配的前 1–2 个编号补详情。复用本轮已经读过的同编号、同语言字段。先检查条目类型、版本和社团，再把完整候选交回现有匹配器。失败和限流仅记为暂缺证据。对无本地开发商且无编号的游戏，给用户一个同版候选确认入口。

**保留语言对照。** Steam 845880 简中和日文都返回“東方紅輝心”，本轮程序正确留空。DLsite RJ01055128 在同号简中字段去除“【日文版】”后得到“退货兔子4-我要成为咪管博主了！？”。上述两款和 Steam 2358720 的候选封面地址都通过 HEAD 返回 200 和 `image/jpeg`，这里只验证响应头。把三例保留为正反回放，增加请求超时、错号和图片解码失败的分支。[语言核验测试](../../tests/test_scraper_title_provenance.py#L54) · [DLsite 实现](../../core/library/metadata_scraper.py#L103)

**给社区名一条可确认的路径。** 用 `Summer Pockets` 搜索，VNDB v20424 的简中字段仍是英文，Bangumi 200763 有“夏日口袋”，但搜索适配器未带开发商。实查 Bangumi 详情的“开发”为 `VISUAL ARTS / Key`。用 Steam 897220 的已核验信息和这两条 Bangumi 记录做字段回放，补入开发商后，现有规则可接收本篇别名“夏日口袋”，排除增强版 295957，展示名仍留空。建议在详情页直接提供“采用社区名”，让用户能搜到、能看出处、能主动选用。[Bangumi 本篇详情](https://api.bgm.tv/v0/subjects/200763) · [增强版详情](https://api.bgm.tv/v0/subjects/295957) · [候选转换](../../core/library/vndb_bangumi_scrapers.py#L109)

另一个实样是 Butterfly Soup，Bangumi 有“蝴蝶汤”，VNDB 有“蝴蝶湯”，两站也都返回续作。建议只为已确认本篇建立简繁检索别名，保留实际写法和地区。两站同名可计为候选共识，自动标注“社区惯用名”还需要独立的中文使用证据。官译、社区候选和隐藏机翻检索词继续分开，手动决定优先。[Bangumi 242738](https://bgm.tv/subject/242738) · [VNDB v21875](https://vndb.org/v21875) · [桌面检索](../../desktop/src/utils/projectSearch.ts#L27) · [译名出处](../../desktop/src/components/TitleProvenance.vue)

**实施记录 [部分实施]**　Steam 在有独立开发商证据时补查最多两条原名精确候选；Bangumi 补开发字段，并继续拦截错号、非游戏条目、续作及发行版冲突。官译按同号语言对照，社区译名可作出处明确的别名或由用户采纳。离线回放覆盖 Summer Pockets 及 Steam 补证。独立中文使用证据、地区写法的人工共识与惯用名对照集待补。

**`4.4 修复记录 [部分修复] · v0.20.30**　`title_usage.py`、`TitleUsage.vue`、`communityTitles.ts` 支持带语境和地区的出处、原发链接及摘录去重，实际用法与独立出处分别计数。`test_title_usage.py` 用 Butterfly Soup 242738、v21875 和 #72 摘句测录入与撤回，`communityTitles.test.ts` 测地区排序。缺独立文章存档，自动采集、未注明原发的改写转载和人工共识待补。社区名与机翻仍需人工采纳。

### 4.5 跨站关联要落到发行版

实查 VNDB Kana 的 `/release`，过滤 `["vn","=",["id","=","v20424"]]`，返回 51 条发行记录。以下三条均为 Windows、官方、非补丁、完整发行版。继续用项目的 Steam、DLsite 直查确认了各自原名，三条都没有可独立写入的中文商店名。

| VNDB 发行条目 | 对应商店 | 本次应作的决定 |
|---|---|---|
| [r71942](https://vndb.org/r71942) | [Steam 897220](https://store.steampowered.com/app/897220/) | 本篇，仅用本篇图与别名 |
| [r102263](https://vndb.org/r102263) | [Steam 3418570](https://store.steampowered.com/app/3418570/) | REFLECTION BLUE，保留增强版标识 |
| [r72534](https://vndb.org/r72534) | DLsite VJ013550 | REFLECTION BLUE 下载版，与上行存在版本关系，跨店共图仍需核验 |

因此可以从已核实的 VNDB 作品按需查发行记录，过滤平台、补丁、试玩、语言、发行版名及商店外链。记录命中的 `release_id` 和对应站点编号。一个 VN 下多个 Steam ID 只能存在于候选列表中，项目现有 `external_ids` 只接收已确认适用的编号，维持每站单值约束。遇到歧义先让用户选择发行版。[VNDB 接口字段](https://api.vndb.org/kana/schema) · [编号合并](../../core/library/metadata_selection.py#L102)

**实施记录 [已实施·2026-12-29]**　确认 VNDB 作品后按需列官方 Windows 完整发行，跳过补丁与试玩，可按语种过滤。条目带 release_id、站点、外链编号及冲突原因，用户确认后才绑定，提交前重新核对安装。回放区分 Summer Pockets 本篇与 REFLECTION BLUE，覆盖单站单值和跨版拒绝。

**`4.5 修复记录 [已修复·2026-12-31] · v0.20.30**　`edition_lookup.py`、`store_provenance.py`、`scrape_matcher.py` 和 `batch_scrape_history.py` 区分同一发行记录与其他版本。已选发行号缺链接时拒绝自动跨店，撤销核对发行号、关联和后续人工决策。`test_release_evidence.py` 以 Summer Pockets r71942、r102263、r72534 及同版双店变体测重查、失效与撤销。

## 5. 封面获取与卡片显示

### 5.1 两类可以马上改的本地漏图

**Ren’Py 归档先选一张、再检查，首选失败就丢掉整包的其余图片。** 散文件已有循环质检。归档路径按文件名和大小只保留一个候选，再由上层检查。本轮 Butterfly Soup 的 RPA 列出 371 张图。`gui/main_menu.png` 为 1280×720，被判纯色。`gui/titleScreen.png` 等长图比例不合。`gui/title.png` 为 770×477，通过现有质量检查，且 `screens.rpy` 的主菜单明确引用。它约 49.5% 的像素全透明，适合当标题层候选。包内另有日语标题图，选图时要区分语言。[散文件候选](../../core/library/cover_extractor.py#L198) · [归档取图](../../core/library/cover_extractor.py#L222) · [已有图片枚举与读取](../../adapters/renpy/rpyc_reader.py#L402)

建议复用 `adapters` 导出的 `list_rpa_images/read_rpa_member`，按用途、主菜单引用、语言和文件大小生成有序候选。先试前 6 张非图标，逐张执行尺寸限制、完整解码、纯色和透明度检查，失败继续下一张。透明标题层可在模糊或主题色背景上预览，只有可核验的背景与标题层配对才自动合成。界面标注“标题层”，允许手选。真正的主图不足时保留回退。加一例 RPA 3.2 回归，让文本和图片入口识别同一组归档版本。

**Tyrano 目录修正要和模板识别一起交付。** 现有封面查找以安装目录下的 `data` 为起点，而两款 Electron 样本的资源均在 `resources/app/data`。改用脚本解析器的根目录重跑，两款都找到可用的 `bgimage/title.jpg`，尺寸均为 800×600，完整文件 SHA-256 相同，前 16 位为 `94849f744185c8ba`。Wordless 的 KS 未直接引用该文件，Sky Above 的标题脚本引用了它。引用和图像质量都不足以证明素材独属于这款游戏。[Tyrano 查图](../../core/library/cover_extractor.py#L164) · [质量检查](../../core/library/import_hygiene.py#L313)

建议维护经过复核的常见模板摘要。两款无关作品出现相同图时先降为待确认，同作品多版本共用一张图可正常保留。对重压缩变体用感知哈希提示相似，禁止只凭相似度淘汰。文件名为 `title`、`main_menu` 或图片体积最大都只影响排序。RPG Maker 继续优先配置指定的标题图并过滤已知通用素材。

**实施记录 [部分实施]**　Ren’Py 逐张质检排序前六个归档候选，Butterfly Soup 的纯色首图跳过，主菜单引用的透明标题层可预览。Tyrano 解析 Electron 资源根，两份样本的同摘要模板降级，近似图给核对提示。RPA 3.2 走共用读取；归档标题层与背景的自动配对尚未交付，通用模板库目前只覆盖已核验样本及现有 RPG Maker 规则。

**`5.1 修复记录 [部分修复] · v0.20.30**　`cover_extractor.py`、`cover_storage.py`、`project.py` 屏蔽已知 RPG Maker 模板，保存共享图标摘要，补图后继续识别。`test_import_channel_metadata.py` 以ギャルベヤ和 3D魔方rmmv 名称测同图、手选与重开，`test_story_sources.py` 覆盖 RPA 3.2。现有归档缺图层坐标及组合顺序，透明标题和背景仍需手选，模板识别限已知摘要及可证实复用。

### 5.2 图源优先级与失败处理

| 层级 | 可选图片 | 自动处理 |
|---|---|---|
| 用户决定 | 手选、粘贴、截图 | 保留原文件和来源，后台下载结束时再次检查当前选择 |
| 同发行版 | DLsite 主图，Steam 对应 AppID 的商店素材 | 比较图片用途、语言和画幅。主图失效只尝试核验通过的同版替代图 |
| 同作品待核版本 | 社区主图、其他地区或发行版美术 | 显示具体条目和版本差异，确认后采用 |
| 安装内 | 配置指向的标题图、主菜单、透明标题层 | 过滤模板、样品、空白图。单独的标题层先预览 |
| 兜底 | 应用图标、空卡片 | 继续标识图标，保留后续升级资格 |

实现上先判断身份与图片用途，再在合格集合内部择优。保存可选的 `cover_evidence`，包含站点、条目 ID、发行版、用途、语言、原始尺寸、内容摘要、选择原因。来源与选择方式分开，例如“Steam 主图，由用户选定”。沿用临时文件、项目锁和 `expected_cover`，增加安装与编号快照复核。把证据和封面字段一起加入批量撤销，避免还原旧图后仍显示新出处。[选图排序](../../core/library/metadata_selection.py#L16) · [提交保护](../../core/library/cover_storage.py#L52) · [批量撤销](../../core/library/batch_scrape_history.py#L15)

**实施记录 [已实施·2026-12-29]**　同发行版候选、安装内图层和图标按出处展示。下载完成时在锁内复核当前封面、安装与身份，保留手选保护，并将图源、条目、发行版、用途、语言、尺寸、摘要及选择方式写入 cover_evidence。批量撤销一起恢复来源。15 款离线样本为 1 张本地主图、10 张图标、4 张留空，两个 Tyrano 模板均未自动采用。

**`5.2 修复记录 [已修复·2026-12-31] · v0.20.30**　`cover_channels.py`、`metadata_selection.py`、`cover_storage.py`、`CoverProvenance.vue` 分别保留用途、版本、站点条目、发行名及采用原因，下载回退记录实际图片。`test_cover_channels.py`、`searchAndCoverEnhancements.test.ts` 覆盖 Steam 897220、RJ01055128、手选和撤销。

### 5.3 先验证一个低成本的裁切改动

本机 12 月 23 日的封面接口对照表有 61 行，其中 6 行标为 EXE 图标。对剩余 55 行的“接口封面尺寸”重算当前卡片布局。历史表位于 Git 忽略目录 `封面名字对照/接口测试对照报告.md`，仅使用尺寸和来源。其年代早于本次版本，不能当作当前在线正确率。现有画廊用 4∶3，游戏库使用 16∶10 或 3∶4。当前 `CoverImage` 在比例偏差大于 1.42 时完整显示，其余填满裁切。[卡片尺寸](../../desktop/src/components/LibraryGameCard.vue#L96) · [裁切判断](../../desktop/src/components/CoverImage.vue#L49) · [画廊](../../desktop/src/views/detail/CoverScrapeGallery.vue#L267)

令原图宽高比为 `r`，卡片宽高比为 `t`，`m = max(r/t, t/r)`。完整显示时裁切为 0，填满时理论裁切面积占比为 `1 − 1/m`。忽略圆角、悬停缩放和渲染误差。

| 布局 | 完整显示 | 填满卡片 | 裁切超过 20% | 取舍 |
|---|---:|---:|---:|---|
| 当前横卡，阈值 1.42 | 3 | 52 | 20 | 20 张 460×215 图片各损失约 25.2% 的宽度 |
| 试验横卡，阈值 1.25 | 23 | 32 | 0 | 20 张改为完整显示，留白由现有背景层填充 |
| 当前竖卡，阈值 1.42 | 52 | 3 | 1 | 大部分横图已完整显示，竖卡有效画面偏小 |
| 试验竖卡，阈值 1.25 | 53 | 2 | 0 | 只有 1 张改变。优先找同版竖图更值得验证 |

**建议先试横卡 1.25。** 画廊同时显示横卡和竖卡预览，可手选“完整显示”。460×215 的横幅填满横卡只保留约 344 像素原图宽度。同作品若有 616×353 图，裁切约 8.3%。以 20 张变化图和若干对照图人工核对标题可读性、人物遮挡及留白。上述 20 张是几何风险数，标题实际被裁掉的张数待测。

**实施记录 [部分实施]**　横卡采用 1.25 阈值，竖卡使用 1.42。画廊提供 16∶10 与 3∶4 预览，详情可设单游戏完整显示；Vitest 覆盖阈值和手选。尚未逐张验收 20 张风险图在桌面两种布局下的实际标题可读性，也未人工复核透明标题层的可读性。

**`5.3 修复记录 [部分修复] · v0.20.30**　沿用 v0.20.25 卡片显示与 v0.20.27 候选入口。`coverLayout.ts`、`cover_candidates.py` 以 16∶10 和 3∶4 方向、裁切、有效像素及可用标题标记打分。`test_cover_channels.py` 核对同 AppID 横版大胶囊与竖图排序。缺实际标题边界，20 张双布局和透明图层实读待验。

### 5.4 减少重复查询和无声失败

现有传输层有按主机限流、连接复用和熔断，本地图有补查冷却。建议单个入库和批量补全共用进行中的请求，按“来源、查询词或编号、地区语言、请求字段”合并。项目写入前按各自最新的安装、手工状态和编号重新匹配。命中、确无结果、网络故障、身份冲突、图像无效分别计数，只有临时故障自动退避重试。把 `needs_confirm` 结果接到现有批量预览，刷新时只更新受影响卡片。[传输层](../../core/library/http_client.py#L13) · [冷却规则](../../core/library/dlsite_cover_upgrader.py#L25) · [重试与刷新](../../desktop/src/stores/appAutoMetadata.ts#L154)

**实施记录 [部分实施]**　传输层合并完全相同的进行中请求，项目侧重新核对候选和写入状态。批量预览显示 needs_confirm，自动补全仅对标为暂时故障的项目再试，并保留刷新顺序。图像无效仍有与无需更新共用的状态，列表刷新仍走项目列表接口。缺逐卡增量刷新、完整失败分类和同批冷/热缓存 P50/P95。

**`5.4 修复记录 [部分修复] · v0.20.30**　`cover_download.py`、`cover_report.py`、`BatchCoverReport.vue` 分列无效图、渠道失败和待核对。`routes_library.py`、`project.py`、`appAutoMetadata.ts` 支持只返回请求项目。`test_batch_cover_recovery.py`、`test_cover_channels.py`、`scanModal.test.ts` 核对未选项目跳过统计、质检失败与刷新。离线门禁缺在线同批冷、热 P50/P95 数据。

## 6. 文本抓取，优先补回已经能读到的剧情

### 6.1 Ren’Py 归档中的源码没有进入源码解析器

`read_rpa_archive` 已返回 `.rpy` 与 `.rpyc`，后续归档循环只接收 `.rpyc`。源码解析器从磁盘遍历 `.rpy`。Butterfly Soup 在包里同时带有 9 个源码和 9 个编译脚本，当前有 4 个编译脚本读出，另外 4 个章节和 `trailer.rpyc` 记录为 `empty_or_unreadable_rpyc`。适配器把 5 项失败写在 `rpyc_failed_count`，对外的 `audit_missed` 仍取源码疑似漏句数，所以出现“0 处漏抓、0 句对白”的组合。[包内成员](../../adapters/renpy/rpyc_reader.py#L106) · [归档筛选](../../adapters/renpy/rpyc_reader.py#L328) · [审计与返回](../../adapters/renpy/adapter.py#L134) · [源码遍历](../../adapters/renpy/extractor.py#L310)

**在内存中改变解析器可见的文件集合**，保持同一版本的角色识别和文本规则。以下各行是独立实验。

| 可见输入 | 角色 | 场景 | 场景内位置 | UI 项 | 去重原文 | 源码疑似漏抓 |
|---|---:|---:|---:|---:|---:|---:|
| 原流程 | 0 | 1 | 9 | 69 | 64 | 0，另有 5 个编译脚本失败 |
| 只给 4 个编号章节的源码 | 0 | 99 | 977 | 223 | 1,091 | 4,146 |
| 4 章加 `script.rpy` | 35 | 124 | 5,094 | 233 | 5,019 | 2 |
| 8 个源码，排除预告片 | 35 | 124 | 5,094 | 379 | 5,140 | 2 |
| 全部 9 个源码 | 35 | 126 | 5,143 | 379 | 5,186 | 2 |

只对失败文件逐个回退会漏掉其他文件定义的角色。带上 `script.rpy` 后多出 4,108 个场景内位置。8 文件组的 5,094 个位置由 4,108 处对白、876 处旁白、109 个选项和 1 处续句组成。原流程的 64 条中有 9 条 UI 原文未在这组里出现，两集合并集为 5,149。这个并集可用于差异预览。是否应收入正文，要逐项核实来源和运行时用途。

**建议实施顺序**

1. 在 `adapters/renpy/` 内抽出读取逻辑路径与文本的入口。磁盘源码、包内源码、编译节点共享相对路径索引。排除 Loader、缓存和翻译目录，对归档成员数、单项大小及总读取量设上限，记录跳过原因。
2. 先跨文件收集角色、别名和标签，再按有效脚本提取。保留当前散文件优先规则。同名源码与编译文件内容冲突时显示来源差异，避免按全文并集重复计费。预告片、测试脚本及不确定的 UI 单列预览。
3. 以“安装、相对文件、场景、行或节点、分支和序号”做位置标识。原文精确字符串继续作为共享词库键。相同台词在不同说话人或分支中的位置都保留，复用已有上下文译文能力。
4. 同时报出脚本总数、成功、失败、由源码补回、仍未读以及疑似漏句数。当前示例可以提示“已读 4/9 个编译脚本，4 个正文章节未读取。当前只有选项和界面文字”，提供“预览包内源码”操作。提取规模明显变化时先刷新预算，复核后再排队。

建议首个验收用自制小包覆盖跨文件角色、同名源码和编译件、坏编译件、分支重复、仅编译件和包内翻译目录。真实样本按 4 章抽查，保留原有 9 条差异 UI 的处置记录。实验数字用于定位差异，最终上线以人工对照正文和菜单为准。[已有回归](../../tests/test_offline_extract_upgrades.py#L106) · [角色收集](../../adapters/renpy/extractor.py#L126)

**实施记录 [已实施·2026-12-29]**　`adapters/renpy/script_index.py`、`rpyc_reader.py`、`extractor.py` 有界读包，先建立跨文件角色、别名和标签，再按相对路径优先散件与源码。`text_structure.py` 保留人物原写法、规范名、位置与顺序。`workbench_queries.py`、`SceneProofreader.vue`、`TextCoverage.vue` 提供跨场景人物过滤、上下句和来源审计，`translation_jobs.py` 让有归属的短句留在场景。实样 5,140 条，4,108 对白、876 旁白、109 选项、1 续句、379 UI，编译失败 5 个，补回 4 章，预告片排除，9 条编译差异仅供核对，源码疑似漏句 2。3,930/4,108（95.67%）有角色标识，含 NPC，178 条缺明确姓名保留未知。四章 Diya、DiyaT、cDiya 合计 845 处。位置覆盖非人工真值准确率。

**`6.1 修复记录 [已修复·2026-12-31] · v0.20.30**　核对 `script_index.py` 的源码优先与 `rpyc_reader.py` 的编译回退。`compiled_cast.py`、`extractor.py` 补跨文件 Default、DynamicCharacter、插值与别名链。`test_rpyc_reader.py` 和 `test_story_sources.py` 覆盖 Diya、Ryo 的编译容器和 RPA 3.2。运行时表达式的限制见 `9。

### 6.2 旧版 Digital 的 142 条疑似漏抓可以逐条解释

实样中有 141 处 `message` 和 1 处 `last_message` 跟单个引号字符串。`workbench.rpy` 的两个同名函数把参数传给 `ui.text`。只用现有 `parse_quoted_prefix` 解析字面量，要求无多余尾部且文本有意义，得到 142 条互异候选，与原 181 条无交集。**其中 26 条含旧式命名格式变量。** 合成验证中，`validate("Hello %(screen_name)s!", "你好！", engine="renpy")` 返回 `None`，而丢失 `[screen_name]` 会被拦截。[来源规则](../../adapters/renpy/extractor.py#L269) · [控制符校验](../../core/common.py#L114)

先用受限 AST 检查本地定义中“文本参数直接流向显示函数”的模式，只接受固定字面量。将 `%(name)s`、`%s`、`%%`、常规百分数和现有方括号、花括号混合写成测试，再扩充 Ren’Py 专用保护和校验，覆盖批量、单句和回退翻译。在保护生效前只给预览。对无法静态判定的动态表达式报告位置。Digital 继续按 v0.20.21 的兼容性结果走离线提取、原版启动和 OCR。[旧版运行限制](../../adapters/renpy/adapter.py#L52) · [运行兼容回归](../../tests/test_adapter_renpy_compat.py)

**实施记录 [已实施·2026-12-29]**　`extractor.py` 校验本地函数 AST 直接传参给 ui.text，限定单个字面量，动态表达式保留位置。`engine_tokens.py`、`common.py` 复用批量及单句占位保护。`test_story_sources.py` 逐条对照 Digital 141+1 条消息和 26 条含变量原文，内层 323、外层 443 条。混合占位删除 6/6 拦截。未声明发信人的消息按消息类型展示。

**`6.2 修复记录 [已修复·2026-12-31] · v0.20.30**　沿用 `adapters/renpy/extractor.py` 的受限字面量提取及 `engine_tokens.py` 的占位保护。`test_story_sources.py` 的 controls 单测核对 Digital 格式变量，完整副本逐句用例按外部样本条件跳过。

### 6.3 NScripter 先支持可读的 `0.txt` 子集

May Sky 的明文脚本共 21,115 行，9,367 行以分号开头，4,803 行以反引号开头。后者全部位于 `*start` 后，且都是 ASCII。按“反引号后以左方括号起、以右方括号止”筛出 1,244 个疑似姓名或标签位置，共 17 种写法。其余 3,559 行中有 3,381 行含英文字母，对这 3,559 行去掉前导反引号并保留行尾标记，按原串去重为 3,320。这里计的是脚本行，续行、停顿及标签都可能改变最终句数。[当前适配器](../../adapters/nscripter/adapter.py#L28)

- 第一版识别 `*define`、`*start`、标签、注释、显式文本行、等待与分页。保留物理行范围和原始控制符，展示层再按规则拼接。命令参数、路径、变量表达式留在审计里。
- 在 1,244 个方括号位置中，只有 197 个下一物理行直接出现反引号。说话人关联要跨过空行和已知演出命令，遇到跳转、分支、下一标签时停止。不确定时留空。注释区存在编码差异，解码失败应标出行号，避免整份脚本被拒绝。
- 先做只读预览、校对和导出，保持现有 MTool 导入及 OCR。补一份不同编码或方言的可读样本后，再考虑默认启用。未支持的封包单独记录。

**实施记录 [已实施·2026-12-29]**　`adapters/nscripter/preview.py`、`routes_translate.py`、`TextCoverage.vue` 新增手动只读预览、按人物浏览及带位置 JSON 导出。May Sky 1,244 处姓名标记，3,559 行逐行与源字节一致，3,320 条去重。编码失败逐行列出，命令、封包和不确定姓名留待核对。保留 MTool 和 OCR；未引入第二方言，预览不入付费队列。

**`6.3 修复记录 [已修复·2026-12-31] · v0.20.30**　核对 `adapters/nscripter/preview.py`、`routes_translate.py` 与 `TextCoverage.vue` 的单方言只读预览范围。`test_adapter_kirikiri_and_nscripter.py` 覆盖 May Sky 的 0.txt、arc.nsa 布局和封包提示，外部逐行用例跳过。第二方言的样本缺口列在扩大文本范围项。

### 6.4 让重提、切版本和运行期查漏共用一套结果

| 本轮合成实验 | 影响 | 建议改动 |
|---|---|---|
| Ren’Py A 提取 2 条，激活 B 未提取时读到 A 的 2 条。B 提取 3 条，再激活 A 会读到 B 的 3 条 | 项目统计属于另一安装。流水线以文件存在判断是否提取，可能继续使用旧文本 | 先记录快照归属并检查安装 ID 和对应目录的内容指纹。无对应快照时显示“该版本待提取”。再沿用 KAG、Wolf 的首安装无后缀、其他安装分文件规则 |
| 静态剧情 1 句。漏翻文件包含这句和 1 句运行期独有文本，导入返回 2，去重总数变 2。再导入返回 0，重新静态提取后总数降回 1 | 当前导入只比对 UI，重提会覆盖 UI 文件。运行期独有原文从待译集合消失 | 新增安装级的运行期原文记录。对照场景和 UI 合集，将“新原文、已知原文的新位置、已有译文”分别计数。重提后重新合并 |
| 同一句在 OCR 区域 A、B、A 分别记录，历史最后只有 1 条 | 当前历史能展示最近结果，无法用于统计出现次数或顺序 | 保留现有历史语义。另计安装、区域、首次和末次时间、次数及来源。OCR 近似命中只作复核提示，校对后再写正式词条 |

落地时把静态快照、审计和摘要一起提交。取消、解析失败或切换安装时保留上次成功快照，标明本次失败所属的安装。旧快照归属无法确定时备份并提示重提。手动提取、后台任务、自动流水线、升级、导入预览、工作量估算和导出须读取同一份合并结果。共享 `cache.db` 的锁定译文与各安装的原文快照分开管理。[安装文件绑定](../../core/library/installations.py#L22) · [漏翻导入](../../server/routes_translate.py#L229) · [OCR 历史与校对](../../core/ocr/live_ocr_storage.py#L127) · [数据归属](../../docs/DATA_MODEL.md)

运行中分别接入 Ren’Py 漏翻文件、RPG Maker 和 Tyrano 已有回环请求、Unity 现成翻译文件与连续 OCR。正常游戏过程中只记录用户启用的来源。对每条屏幕文本分成“静态原文已存在但未译”“已有译文但屏幕显示原文”“静态没抓到”“OCR 识别存疑”。前两种分别进入翻译队列和挂载检查，后两种才进入查漏预览。OCR 记录沿用稳定帧去重，近似比较的归一化文本只用于找候选，不改写精确词库键。[运行期入口](../../server/routes_runtime.py#L118) · [稳定帧与查库](../../core/ocr/live_ocr.py#L148) · [行动队列](../../core/library/quality_queue.py#L118)

**实施记录 [部分实施] · 2026-12-29**　`installations.py`、`extraction.py` 与 `adapters/base.py` 在临时目录解析，按安装绑定文件、切换时复核指纹，项目锁内复查安装，以 CrossMediaJournal 提交原文、界面、审计、人设、新增词条和摘要。旧多安装归属不明时备份并提示。`runtime_sources.py` 合并历史 UI 漏句、Ren’Py 手动导入、启用的回环捕获和 Unity 文本。`live_ocr_storage.py` 按安装与区域另记次数，`pipeline.py` 大增量暂停核价。`test_installation_snapshots.py` 验证 A→B→A、重复导入、已译锁定、取消、提交中断、切换冲突，误串 0、重复新增 0、OCR A/B/A 为 2/1。运行期四类状态已记录，近似比对与挂载检查的独立跳转未完成。既有质量队列测试改为各安装显式提供各自文本。

**`6.4 修复记录 [已修复·2026-12-31] · v0.20.30**　`runtime_sources.py` 在候选比较中归一全半角、大小写及空格，8–512 字单替换仅提示唯一近似项，保留精确词库键。`RuntimeObservationsPanel.vue`、`TabPipeline.vue`、`WorkbenchView.vue` 接通挂载健康检查。`test_runtime_records.py`、`runtimeObservations.test.ts`、`test_installation_snapshots.py` 覆盖 Charlie、歧义排除、跳转和安装隔离。

### 6.5 其他引擎的投入次序

| 引擎 | 建议下一步 | 验收重点 |
|---|---|---|
| RPG Maker MV/MZ、RGSS | 复用已有事件码、插件白名单和滚动文本解析，补地图、事件、页、指令序号和来源计数 | 用 3D 魔方验证仅 UI、魔女之家验证剧情分支。Nothing 缺数据时引导导入词典或 OCR |
| Tyrano | 在 KS 已有解析结果外列出图片演出和脚本块数量，用户选定静态图后再 OCR | Sky Above 保住 32 个选项。Wordless 的 48 个脚本块不能直接算成漏掉 48 句 |
| Unity、Godot、Generic | 记录按类型找到、实际读取、被大小或数量上限跳过的文件及示例。优先读取已有本地化表和字幕 | Unity 区分依赖缺失、扫描为空与上限截断。Godot 区分资源存在与有可读文字。Generic 排除配置键和路径 |
| KAG、Wolf | 复用已有来源审计和空快照保护，补第二个可读 KAG 实样、Wolf 多语言与实际画面对照 | KAG 单样本 5,157 条继续做基线，选项分母为 0 时标“待测”。Wolf 纯包样本保留未读说明和 OCR 入口 |

[MV/MZ 事件规则](../../adapters/rpgmaker/adapter.py#L121) · [Tyrano 提取](../../adapters/tyrano/adapter.py#L227) · [Unity 扫描上限](../../adapters/unity/adapter.py#L26) · [Generic 扫描](../../adapters/generic/text_scanner.py#L226) · [D3 研究](kotodeck-d3-engine-eval-2026-12-27.md)

**实施记录 [部分实施] · 2026-12-29**　`adapters/{rpgmaker,rpgmaker_rgss,tyrano,unity,godot,generic,kirikiri}`、`wolf_extraction.py` 与 `text_structure.py` 共用位置计数和来源审计。15 个外部副本扫描后在临时项目只读提取，3D 魔方 208 UI，魔女之家 1,308 旁白与 6 选项，Sky Above 32 选项，Wordless 15 KS、48 脚本块、51 图片演出命令。Unity 7/7、27/27 资源文件扫描无明文。Godot 35/2,865 资源中 8/166 编译资源。KAG 5,157，选项分母零待测。Wolf 纯包未读，保留 OCR。授权集中无第二个可读 KAG 实样，局内画面及人工抽样待验。

**`6.5 修复记录 [部分修复] · v0.20.30**　`adapters/wolf/binary_reader.py`、`adapter.py` 保留命令定位与明确署名。`unity/adapter.py`、`generic/text_scanner.py`、`text_evidence.py` 按结构、署名、菜单词分类，其余计未知。`test_adapter_wolf_language.py`、`test_extraction_162_167.py` 回放 SampleMapA 摘句和 #164、#165。缺 Wolf 事件页原始字节、第二款可读 KAG 和逐帧标注。

## 7. 如何验收改进

### 7.1 每轮同时报告命中数、误写数和留空原因

| 环节 | 度量与样本 | 建议放行条件 |
|---|---|---|
| 作品识别 | 同名异作、续作、同 VN 多发行版、说明文件多编号、用户主动清空 | 固定反例集自动误并、自动错写、人工值被覆盖均为 0。单项失败时降为预览 |
| 封面 | 分开计候选前 3 命中、正确自动采用、图标、模板、空缺、实际卡片标题受损 | 先重放纯色首图和相同模板两例，再对 20 张裁切风险图做双布局对照。实际标题受损数下降才考虑默认启用 |
| 译名 | 分开计官译、已确认社区名、可搜别名、隐藏机翻命中。无通行译名的作品单列 | Steam 同形名、错号 DLsite、菜单误取、日文纯汉字均通过。变体检索新增命中须能指出原始条目 |
| 静态提取 | 每引擎分别抽对白、旁白、选项、UI。按源文件窗口抽漏抓，按输出位置抽误抓 | 建议首轮每类至少 100 个位置，不足时全查并列分母。试行正文精确率 ≥98%、窗口召回率 ≥95%，分母为零时待验。控制符损坏 0 |
| 重提和运行期 | A→B→A、重复导入、取消、失败、运行期新增句、不同区域同句、手动锁定 | 串版本 0，重复计费 0，重提后运行期独有原文保留，失败时可回读旧快照 |
| 成本与耗时 | 同一批冷、热缓存各跑，记录完成首屏时间、每款各站请求数、后台 P50/P95、增量待译字符数 | 本地入库可离线完成。详情补查量受限，大幅增量先展示预算。涉及词库统计时复跑 1 万、10 万词库基线 |

建议把 15 份实样作为固定功能回归集。另建 30–50 款人工标注的封面与译名对照集，分有编号、无编号、同系列多版、简繁差异、无中文名、仅有社区名。历史 61 行表可以帮助抽样，图像相同或不同都需复核。按作品分开发集和保留集，避免把同一作品不同版本拆到两边。争议名称保留多个可接受答案与原始链接。

- **前 3 召回率** = 前 3 有正确候选的作品数 ÷ 有可接受答案的作品数。
- **自动采用精确率** = 正确自动写入数 ÷ 全部自动写入数。应留空却写入也算错。
- **正确覆盖率** = 正确自动写入数 ÷ 有可接受答案的作品数。封面与中文展示名分别计算。
- **文本召回率**以独立抽取的源文件窗口或逐帧人工标注为分母。控制符、重复位置、跨行拼接和 OCR 识别错误分别计数。对没有源码真值的游戏，标明“已观察的屏幕范围”。

以上阈值为建议值。先记录当前版本，再逐项开启新策略，比较新增正确数、引入的错误数、确认次数和耗时。现有 KAG 抽样与性能脚本可作实现参考。[抽样工具](../../scripts/audit_kirikiri.py#L141) · [性能基线](../../docs/PERFORMANCE_BASELINE.md)

**实施记录 [部分实施]**　合成反例验证误并、错写、手工值覆盖、串版本和重复新增均为 0。15 款只读自动回归合计 12,299 条去重原文，May Sky 的 3,559 行是另行只读预览。运行期独有原文在重提后仍可读取。1 万与 10 万词库的基准阈值通过。尚缺 30–50 款独立标注与保留集、每类至少 100 位置或全量的人工精确率与召回率、两种卡片布局的可读性、实际翻译报价与在线冷/热耗时。

**`7.1 修复记录 [部分修复] · v0.20.30**　`scripts/audit_cover_title.py`、`test_cover_title_audit.py` 对 39 款按作品拆分开发 28、保留 11。已填充本地名称库前三召回（封面、译名）37/37、16/16。12 月 23 日历史快照可判定自动精确率 37/37、16/17，正确覆盖率 37/37、16/16。负例「時姦勇者」误写 1，未判定写入 2、12，缺历史排名和线上全量精确率。`test_text_window_audit.py` 在 Charlie、カルティベーター、HOME 摘句内精确与召回各为 2/2、1/1、1/1。完整源窗口、每类 100 处或全查、真实报价、线上耗时与实际卡片可读性仍缺独立观测。

### 7.2 实施边界和回归入口

- 资源解析放在各引擎适配器，经 `adapters` 注册表或公开函数提供给 `core/library`。来源选择、候选核验、快照提交在 Python 业务层完成。沿用 Vue 现有扫盘待确认、封面画廊、译名出处和工作台提取区域。[架构](../../docs/ARCHITECTURE.md) · [界面约束](../../docs/UI_DESIGN.md)
- 优先用可选字段扩展旧响应。针对不同引擎新增通用文本覆盖摘要时保留 `total_unique`、KAG 的 `extraction_summary` 和 `wolf_summary` 原语义，同时覆盖同步、后台、SSE 与自动流水线。数据升级按版本预检、备份、校验和失败恢复执行。禁止改写原游戏资源，保留旧项目、SQLite、`.ntpack` 和 MTool 兼容。[任务契约](../../contracts/README.md) · [存储约定](../../docs/DATA_MODEL.md#L66)
- 先给已有测试增加小型合成反例。站点回放只保留最小必要字段，发布门禁不依赖实时网站。授权原始脚本和封面留在仓库外。[身份与封面](../../tests/test_metadata_recorded_samples.py) · [封面提交](../../tests/test_cover_submission.py) · [译名来源](../../tests/test_scraper_title_provenance.py) · [提取](../../tests/test_offline_extract_upgrades.py) · [多版本](../../tests/test_work_versions.py) · [连续 OCR](../../tests/test_d2_live_ocr.py)

**实施记录 [已实施·2026-12-29]**　解析归引擎层，业务和界面复用公开入口。文本模型增加可选位置与来源字段，旧快照继续可读，归属不明有备份和重提提示，既有词库键及统计字段保留。固定反例使用合成与离线回放，授权原始脚本、游戏和封面均留在仓库外。统一门禁覆盖任务契约、架构、Python、前端及 Rust。

**`7.2 修复记录 [已修复·2026-12-31] · v0.20.30**　核对 `docs/DATA_MODEL.md` 和 `contracts/README.md`，增加可选证据和名称库迁移说明。`test_catalog_candidates.py` 覆盖中断恢复。完整门禁通过，架构扫描 228 文件、体积扫描 383 文件，超限 0。Python 670 项，641 通过、29 跳过，Vitest 37 文件 165/165，Playwright 7/7，vue-tsc、Vite 1,822 模块及 Cargo locked 通过。

## 8. v0.20.21 立项复核方法与当时未验项

**离线基线**　在导入项目模块前将 `KOTODECK_PROJECTS_DIR` 设为新的临时根目录下的 `projects`，关闭自动刮削。以 `scan_games_root(root, [])` 获取目录，传给 `handle_library_post` 的 `/api/library/batch-open`，开启自动归并。对每个项目调用 `handle_project_translate_post` 的 `extract` 动作，传空对象使用默认参数。分别统计 `scenes[].entries`、`ui.items` 和 `unique_source_texts`，单独读取审计文件。这里调用的是业务处理函数，未经过桌面 WebView 或实际 HTTP 传输。

**归档源码实验**　从仓库根目录运行下列独立 Python 片段，将参数指向授权 Butterfly Soup 样本的 `archive.rpa`。代码只把源码映射到内存，替换范围限定于本次提取调用。四组结果依次对应第 6.1 节的四个源码实验。

```python
import io
import sys
from pathlib import Path
from unittest.mock import patch

from adapters.renpy.extractor import extract_renpy_game
from adapters.renpy.rpyc_reader import read_rpa_archive
from core.common import unique_source_texts

sources = {
    name: data.decode("utf-8-sig")
    for name, data in read_rpa_archive(sys.argv[1])
    if name.endswith(".rpy")
}
assert len(sources) == 9 and all(Path(name).name == name for name in sources)
chapters = sorted(name for name in sources if name[0].isdigit())
groups = [chapters, chapters + ["script.rpy"], sorted(set(sources) - {"trailer.rpy"}), sorted(sources)]


def open_source(path, *args, **kwargs):
    return io.StringIO(sources[Path(path).name])


for names in groups:
    # 角色收集和文本提取分别遍历，必须为每次遍历提供新的迭代器。
    with patch("adapters.renpy.extractor.os.walk", side_effect=lambda root: iter([(root, [], names)])), \
         patch("adapters.renpy.extractor.open", open_source, create=True):
        result = extract_renpy_game("virtual")
    contexts, ui = result["contexts"], result["ui"]
    print(len(names), len(result["glossary"]), contexts["total_scenes"],
          sum(len(scene["entries"]) for scene in contexts["scenes"]), len(ui["items"]),
          len(unique_source_texts(contexts, ui)), result["audit"]["missed_count"])
```

**已验证**　当前提交的默认 `.\scripts\check.ps1` 通过，Python 518 项中 517 项通过、1 项因未指定 `KOTODECK_WOLF_W1` 跳过。封面尺寸复算、公开站点抽查、临时项目反例、15 款离线复跑和内存源码对照均已执行。

**待验证**　桌面真实卡片裁切与透明标题可读性、局内逐帧对照和存读档、完整社区译名标注、站点长期稳定性、改造后的真实增量费用与运行耗时。本次只新增研究文档，未执行前端与 Rust 完整构建。所有提取候选量均为离线观测，不作为全游戏准确率或报价。

## 9. v0.20.22 文本规格对照（2026-12-29）

**实施记录 [部分实施]**　统一位置字段和安装归属已落盘。全量词典支持人物、类型、场景和文件筛选，显示来源与位置。旧界面快照可按界面及文件筛选。场景校对保留上下句，Ren’Py 纯编译脚本解析接通字面别名链，合并时按角色定义归一。筛选仍使用显示角色，同名不同角色的稳定 speaker_id 筛选与统计待统一。保留未知人物，其他引擎逐款角色覆盖、OCR 独有句统一定位和缺口跳转仍待验收。[文本分段分人物设计规格](KotoDeck-文本分段分人物设计规格-2026-12-29.md)

**`9 修复记录 [部分修复] · v0.20.30**　核对 `workbench_queries.py`、`TextCoverage.vue`、`RuntimeObservationsPanel.vue` 的人物筛选、位置和缺口，`compiled_cast.py` 补纯编译静态别名。`test_rpyc_reader.py`、`virtualDictTable.test.ts`、`runtimeObservations.test.ts` 覆盖同名区分、未知归属及观察入口。动态分支与循环无法静态确定，Wolf 页缺源证据，跨引擎及 OCR 独有句的完整位置对照仍缺独立标注。

**实样口径**　Butterfly Soup 的 3,930 个已归属位置覆盖 16 个角色标识，4,108 个对白位置中 178 个仍未知。Digital 的 142 条可核对字面消息中有 26 条含旧格式变量。May Sky 的 3,559 行是预览范围，姓名标记不等同于已确认的逐句说话人。15 款副本的统计来自临时项目和源码位置，局内逐帧与存读档另行验收。

**最新完整验证**　`.\scripts\check.ps1 -Full -SkipNpmCi` 退出码 0，用时 209.75 秒。Python 536/536，含 Wolf W1 授权样本，自动/英文/中文各为 538/549/534 条，无跳过。Vitest 33 文件 133/133，Playwright 2/2，vue-tsc、Vite（1,779 模块）和 Rust cargo check --locked 通过。文件规模扫描 336 个文件，41 个预警，0 个超限。1 万与 10 万合成词库的导入、查词、增量和项目列表均满足阈值。本地安装生命周期使用模拟门禁，Windows NSIS 实包升级由发版流水线验收。
