# DATA_MODEL.md — KotoDeck 存储盘点、数据归属与可恢复迁移规范

> 本文档盘点 KotoDeck 全部持久化存储（SQLite、JSON、项目目录、存档库与 `.ntpack` 译文交换包），明确长期标识、归属层级、读写方、删除影响、版本迁移与故障恢复机制。

---

## 1. 持久化存储全景盘点

所有用户数据默认按职责分目录保存在 `<ROOT_DIR>/`（可通过环境变量 `KOTODECK_PROJECTS_DIR` 或 `run_server.py --data-dir` 隔离重定向）：

- `<ROOT_DIR>/projects/`：纯净游戏项目目录（仅含各 `<project_id>/`，不再混放系统配置/缓存/日志）
- `<ROOT_DIR>/config/`：应用配置（`settings.json`）、智能合集（`smart_collections.json`）与持久化任务队列（`task_queue.json`）
- `<ROOT_DIR>/saves/`：游戏存档备份快照库（原 `projects/_saves_vault/`）
- `<ROOT_DIR>/cache/`：本地游戏名称库（`catalog/game_catalog.db`）、翻译记忆库（`translation_memory.db`）与批量刮削历史（`batch_scrape_history/`）
- `<ROOT_DIR>/logs/`：后端轮转运行日志（`kotodeck.log`）

| 存储路径 | 格式与引擎 | 版本标识 | 核心内容 |
|---|---|---|---|
| `<PROJECTS_DIR>/<project_id>/meta.json` | JSON（原子写入） | `schema_version: 2` | 作品名称、中译名/隐藏检索译名（`search_title_zh`，不展示不入名称库）/原名/别名/RJ 号/Steam AppID（`steam_app_id`）、多版本 `installations[]`、激活版本、指纹、独立 `runtime_token`、游玩状态与统计 |
| `<PROJECTS_DIR>/<project_id>/cache.db` | SQLite WAL | `PRAGMA user_version = 2` + `schema_migrations` | 双层词库：`entries`（全局译文与锁定状态）与 `context_entries`（场景/说话人/前后句覆盖层） |
| `<PROJECTS_DIR>/<project_id>/translation_cache.json` | JSON（历史兼容） | 无（v0.9.x 遗留） | 旧版全量词库 JSON；首次打开旧项目时自动导入 `cache.db` 并保留原文件作只读留档 |
| `<PROJECTS_DIR>/<project_id>/extraction_undo.json` | JSON 对象 | 可选 | 通用手动重提保留上次确认前的原文、审计、人设、运行期记录及安装提取摘要。元数据 `extraction_undo` 绑定安装、状态和文件摘要。撤回前检查一致性，已写入的词库译文保留。 |
| `<PROJECTS_DIR>/<project_id>/glossary.json` | JSON 列表 | 兼容无版本字段 | 角色人设卡与玩家确认的人名/昵称/称呼（`var`/`name`、`zh`、`style`、`relations`、`note`） |
| `<PROJECTS_DIR>/<project_id>/terms.json` | JSON 字典 | 兼容无版本字段 | 固定术语表（原文 → 译文，强制注入提示词与 QA 术语一致性校验） |
| `<PROJECTS_DIR>/<project_id>/rules.json` | JSON 对象 | `schema_version: 2` | 三层规则与条件词典：`pre_replace`、`post_replace`、`dnt`、`conditional` |
| `<PROJECTS_DIR>/<project_id>/dialogue_contexts.json` & `ui_texts.json` | JSON 对象 | 引擎提取结构 | 当前激活版本提取的剧情对话场景上下文（`scenes[]`）与界面/系统文本（`items[]`） |
| `<PROJECTS_DIR>/<project_id>/runtime_sources[.<installation_id>].json` | JSON 对象 | `version: 1` | 按安装保存已收录原文 texts、分来源和区域的 observations、暂停状态及清空时已读的 Ren’Py 原文摘要 missed_seen。清空观察仍保留已收录原文，重提按原文去重合入。归属不明的旧多安装快照先备份。OCR 会话仅在内存中保存。 |
| `<PROJECTS_DIR>/<project_id>/dialogue_contexts[.<installation_id>].json`、`ui_texts[.<installation_id>].json`、`extract_audit[.<installation_id>].json` | JSON 对象 | KAG 安装级产物 | 首个 KAG 安装沿用无后缀路径，其余使用安装 ID 后缀。项目元数据保存 `kag_primary_installation` 与 `kag_extractions`。原文、上下文与审计按安装隔离，`cache.db` 仍由作品共享 |
| 同上 | JSON 对象 | Wolf 安装级产物 | 首个 Wolf 安装沿用无后缀路径，其余使用安装 ID 后缀。`wolf_primary_installation` 与 `wolf_extractions` 记录首安装及各安装的语言和覆盖审计。原文、上下文和审计按安装隔离，`cache.db` 由作品共享。快照、摘要与新增的现有译文由 `CrossMediaJournal` 一致提交。 |
| 各安装的原文快照与审计 | JSON 对象 | 中文对照和增量复提 | 原文项可含 `dst`、`update_status`、`previous_src`、`previous_dst`。审计的 `archived_sources` 保留删句与被改写的旧原文、旧译和位置。`meta.json` 的 `mtool_excluded_installations` 记录暂停复用的安装 ID，该类译文仍保留在现有词库。 |
| `<PROJECTS_DIR>/<project_id>/failed_items.json` & `google_fallback.json` & `qa_report.json` | JSON | 运行产物 | 翻译失败条目、Google 兜底条目、质检明细与 0~100 质量评分摘要 |
| `<PROJECTS_DIR>/<project_id>/quality_queue.json` | 原子写入的 JSON 对象 | `version: 1` | 按作品、安装和引擎隔离处置标记。译文或问题版本变化后回到待处理。队列跳过坏标记并提示，下一次保存前先复制原件到 `.bak.damaged_*`。遇到更高版本停止写入。 |
| 桌面 WebView 的 `localStorage` | JSON 对象 | `kotodeck_first_guide_progress_v1` | 按作品、安装、引擎、提取时间与指纹记录已查看、曾挂载和导出路径。向导开关独立保存在 `kotodeck_first_guide_v1`。 |
| `<PROJECTS_DIR>/<project_id>/cover.*` | 图片文件 | — | 作品本地封面图（`png`/`jpg`/`webp`） |
| `<DATA_ROOT>/cache/catalog/game_catalog.db` | SQLite WAL | `PRAGMA user_version = 3` + `schema_migrations` | 跨作品本地名称库：`catalog_games`、`catalog_aliases`、`catalog_external_ids` |
| `<DATA_ROOT>/config/settings.json` | JSON（原子写入） | 兼容增量字段 | 大模型方案列表（`llm_profiles`）、主力/备用模型、界面偏好、快捷键与 WebDAV/更新通道配置 |
| `<DATA_ROOT>/saves/<project_id>/<snap_id>/` | ZIP / 目录 + `meta.json` | 快照元数据 | 游戏存档快照压缩包、文件清单、大小与时间戳 |
| `<任意路径>/*.ntpack` | ZIP 交换包 | `manifest.json` `format_version: 2` | 便携译文方案包：`manifest.json`、`entries.json`、`context_entries.json`、`glossary.json`、`terms.json`、`rules.json` |
| `<游戏目录>/nexttrans_missed.json` & Loader 钩子 | 游戏侧非侵入文件 | — | 运行期未命中词条记录与引擎非侵入式加载脚本（`unmount` 零残留清除） |

---

## 2. 长期标识体系（Identifiers）

- 持久化队列 `config/task_queue.json` 沿用 schema_version 1。选句和失败重试将安装快照、确认目标保存在 payload，按队列项保存 scope_binding、failed_sources、completed_sources、report 和累计用量。重启续传时重新核对安装、快照和目标，跳过成功或已人工补译的原文。旧队列缺少绑定时须重新确认，历史失败表仍可按当前安装预览。

- `glossary.json` 以 `card_id` 区分同名卡和手工卡。旧行按内容和行号生成稳定标识，保存时持久化。引擎编号只用于关联剧本。以 `manual_fields` 标记手工值（含清空），`auto_fields` 记录自动基线，来源不明的旧值保留，差异存入 `field_conflicts`。
- 中断恢复先暂存并校验整组备份，再逐项替换。新日志带文件摘要，旧日志核对路径、结构及 SQLite 完整性。异常时保留日志用于重试。

- 项目根目录的 _work_groups.json（schema_version 1）按主卡 ID 保存以主卡开头的成员 ID 数组。各项目独立持有词库。移入回收站保留关联，恢复后重新核对。彻删先持久化清理标记和组变更，再删除项目文件。删除主卡或剩一张卡时解除整组，其他情况只移除该成员。损坏或高版本的组表阻止彻删，保留原件。
- 替换原路径会更新激活安装的目录、启动文件和安装 ID，递增安装修订。旧目录快照按原 ID 隔离，新目录使用自己的快照。人工确认的中文来源随该安装保留。后台重判遵守人工标记。原项目 ID 由迁出项目继续持有，同路径新建时遇到已占用目录会追加数字后缀。

剧本快照可含显式标签标记 `label_explicit`、事件名 `event_name` 和阅读专用数字选项 `literal_choices`。数字选项记录原指令及相邻条目位置，独立于送译原文。项目元数据 `installation_revision` 缺省为 0，安装路径或引擎变化时递增，用于识别切回原安装后的迟到请求。

v0.20.42 的 RGSS 补抓条目保留历史 `position_ordinal` 与工作台的 `context_prev_src/context_next_src`；离线翻译另用可选的 `translation_prev_src/translation_next_src` 保留旧分支边界，显式空字符串表示原边界。缺省时沿用已有邻句计算。VX 新快照可保留消息中的原始空行，已知旧键继续复用；XP/VX Ace 的键规则保持不变。KAG 恢复旧句时同时查当前快照和词库键，避免丢失暂时离开快照的人工锁。

| 标识 | 生成规则与格式 | 稳定性与作用域 |
|---|---|---|
| **`project_id`** | `<规范化目录名_32字符>_<sha1(abs_game_dir)[:6]>`，正则 `^[A-Za-z0-9_\u4e00-\u9fff-]{1,80}$` | 作品级永久主键；即使后续添加新版本目录或更换激活目录，`project_id` 保持不变，确保持久化词库与存档不丢失 |
| **`work_id`** | `work_<sha1(seed)[:12]>`（存于 `game_catalog.db`） | 跨项目、跨中英文/RJ 号的作品规范标识，用于关联外部刮削信息与识别同名异目录游戏 |
| **`installation.id`** | `inst_<sha1(normcase(abs_game_dir))[:8]>` | 单一本地安装副本标识；同一 `project_id` 下可挂载多个 `installations[]`（如 `v0.4.1` 与 `v0.4.2` 共存） |
| **`entries.src`** | 游戏原文精确字符串（区分空白与控制符） | 全局词库主键（`PRIMARY KEY`），所有版本共享同一条全局译文基准 |
| **`context_hash`** | `sha256(engine \x1f source_lang \x1f target_lang \x1f scene_id \x1f speaker \x1f prev_src \x1f src \x1f next_src)[:32]` | 场景上下文覆盖层主键；同一短句在不同场景或不同说话人下拥有独立 `context_hash`，互不干扰 |
| **`pack_id`** | `pack_<project_id>_<timestamp>`（存于 `.ntpack` `manifest.json`） | 译文交换包来源标识，记录导出时间、来源标签与条目摘要 |
| **`snap_id`** | `<timestamp>_<rand>`（存于 `_saves_vault/<project_id>/`） | 单次存档快照唯一标识 |

---

## 3. 数据归属矩阵与必保行为

| 数据类别 | 归属层级 | 读写方 | 删除影响 | 必保行为与约束 |
|---|---|---|---|---|
| **作品、安装路径、版本 (`meta.json`)** | 作品级（1 作品 → N 安装版本） | 读：`Project.meta`、`stats()`、`identity.py`；写：`Project.save_meta()`、`add_or_update_installation()`、`activate_installation()` | 移除单个 `installation` 仅解绑该目录（至少保留 1 个）；删除整个 `project_id` 目录才清除作品与词库 | 切换激活版本仅更新顶层 `game_dir`/`exe_path` 与当前提取原文，绝不丢弃旧安装记录与已有词库 |
| **玩家确认的人名、昵称、称呼 (`glossary.json` / `terms.json`)** | **默认归属作品**；外部 `.ntpack` 覆盖已存在项需显式 `overwrite=True` 确认 | 读：`translator.py`、`qa.py`、`packaging.py`；写：`routes_translate.py`、`profiler.py`、`term_extractor.py`、`import_ntpack()` | 删除单条仅影响后续提示词与 QA 校验，不自动清空已锁定正文 | 更换大模型、重译正文或跨版本升级后持续沿用人名与术语；非覆盖导入 `.ntpack` 时保留本地已确认名称 |
| **旧 JSON、精修包、自主翻译 (`cache.db` + `.ntpack`)** | 译文方案级（`entries.source` 区分 `manual` / `llm` / `imported` / `google` / `ocr`；`.ntpack` 记录 `pack_id`、`pack_label`、`summary`） | 读：`CacheStore`、`export_ntpack()`；写：`update_cache()`、`import_ntpack()`、`import_any_dict()` | 导出 `.ntpack` 为只读快照；导入 `.ntpack` 前自动建立跨介质备份 | 非覆盖导入不覆盖已有译文与人工锁定；`overwrite=True` 覆盖合并并保留包外键。完整恢复另需显式确认，见 4.4 |
| **人工锁定、场景覆盖、校对历史 (`entries.status='locked'` & `context_entries`)** | 粒度隔离：**全局整句锁定** vs **场景上下文覆盖 (`context_hash`)** vs **人名/术语表** | 读：`resolve_translation()`、`SceneProofreader`；写：`update_cache()`、`update_context_cache()`、`delete_context_entry()` | 撤销单条 `context_entries`（`delete_context_entry`）仅回退该上下文译文，保留全局词库与其余场景修改 | 锁定人名（`glossary`/`terms`）不会锁定整句译文（正文仍可按新人名重译）；全局翻译绝不覆盖 `status='locked'` 或 `source='manual'` 条目 |
| **原文、漏翻、存档快照 (`dialogue_contexts.json`、`ui_texts.json`、`nexttrans_missed.json`、`_saves_vault`)** | 关联当前激活安装版本与场景；存档快照归属 `project_id` 并记录 `game_version` | 读：`Project.stats()`、`saves.py`；写：`adapters/*.extract()`、`routes_translate.py`、`saves.py` | 重提原文仅刷新 `dialogue_contexts.json`/`ui_texts.json`，不删除 `cache.db` 历史译文 | 目前按词库命中跳过已有原文。版本差异分类属于 A4 规划 |

---

## 4. 版本化迁移、升级前备份与高版本写保护

### 4.1 协议版本号注册表（定义于 `core/library/storage_migration.py`）

| 存储对象 | 版本字段 | 当前版本 | 兼容读取范围 | 遇到更高版本时的行为 |
|---|---|---|---|---|
| `cache.db` | `PRAGMA user_version` | `2` | `0`（含仅存在 `translation_cache.json` 的旧项目）、`1`、`2` | 立即抛出 `HigherVersionDataError`，停止一切建表与写入 |
| `game_catalog.db` | `PRAGMA user_version` | `3` | `0`、`1`、`2`、`3` | 立即抛出 `HigherVersionDataError`，停止写入 |
| `meta.json` | `schema_version` | `2` | 无版本字段（`0`）、`1`、`2` | 立即抛出 `HigherVersionDataError`，拒绝覆写 `meta.json` |
| `rules.json` | `schema_version` | `2` | 无版本字段（`0`）、`1`、`2` | 立即抛出 `HigherVersionDataError`，拒绝读取/覆写 |
| `.ntpack` (`manifest.json`) | `format_version` | `2` | 无 `manifest.json` 的旧包、`1`、`2` | 立即抛出 `HigherVersionDataError`，拒绝导入 |

名称库 v2 为 `catalog_games` 增加译名性质 `title_zh_kind`、来源 `title_zh_source` 和 JSON 数组 `title_zh_evidence`。旧记录缺少证据时按未知处理。编号冲突行留在原库，查询和候选列表过滤这些行，单独提供冲突清单。

作品的 `meta.json` 以 `external_ids` 按来源保存已核验编号，兼容顶层 `rj_code` 和 `steam_app_id`。手工修改或清空隐藏检索词会设置 `search_title_zh_kind=manual`。自动生成仅补空缺，保留历史检索词。批量刮削历史按记录保留写入前后值和纳秒时间，撤销只恢复仍属于该批次的字段，重试跳过已撤销记录。

名称库 v3 在 `catalog_games` 增加 `id_sources` JSON 对象列，默认值为 `{}`。项目与名称库均按 `rj_code`、`steam_app_id` 记录匹配当前值的证据。历史值无证据时显示出处未知。首次打开 v2 时先保存 `.bak.v2_*` 一致性备份，降级需关闭程序并恢复对应旧版备份。

项目可选字段 `release_links` 保存当前发行版关联，切换安装或解除发行版时清理。社区用法保存在候选的 `usage_evidence` 内，按安装、发行版和候选隔离。重查保留人工录入依据。封面证据增加 `edition` 发行名，旧记录支持留空。

批量历史同时保存 `release_id`、`release_links` 与编号出处，撤销时保留后续人工确认。`placeholder_icon_sha256` 记录同引擎不同作品复用的自动图标摘要，补图后仍可识别该占位图。`name_confirmed`、`original_title_confirmed` 标记手动设置的展示值。旧项目无这些标记时仅在展示层清理原名的渠道后缀。

### 4.2 升级前一致性备份与分步回滚流程

1. **只读版本预检**：打开任意 SQLite 库或 JSON/交换包前，先以只读方式探测版本；若高于当前软件支持版本，直接抛出 `HigherVersionDataError` 并提示升级 KotoDeck。
2. **升级前一致性备份**：
   - SQLite 数据库使用 `sqlite3.Connection.backup()` 在线备份 API 生成 `<db_path>.bak.v<from>_<time_ns>_<uuid>`（确保 WAL 脏页完整落盘）。
   - JSON 文件复制生成 `<json_path>.bak.v<from>_<time_ns>_<uuid>`。
3. **分步迁移与审计**：每步 DDL/数据规范化在独立事务中执行，写入 `schema_migrations(from_version, to_version, note, applied_at)` 并递增 `PRAGMA user_version`。
4. **迁移后校验与自动恢复**：执行 `PRAGMA integrity_check`、关键表存在性检查及版本号校验；任何一步抛出异常或校验失败时，自动关闭连接并从备份快照恢复原文件（同时清理残留 `-wal`/`-shm`）。

### 4.3 跨介质更新与中断恢复（`CrossMediaJournal`）

- 当单次操作同时修改 SQLite（`cache.db`）与外部 JSON（`glossary.json`、`terms.json`、`rules.json`）时（如 `import_ntpack`），先通过 `CrossMediaJournal.begin()` 为所有目标文件建立一致性备份并写入 `<project_dir>/.migration_journal.json`（`status: "in_progress"`）。
- 同一进程同一项目的导入、词库读写和打开恢复共享可重入锁。导入中的重入读取不会触发恢复；独立进程仍须隔离数据根目录。
- 成功提交删除日志。异常时先核对整组备份与目标，再恢复。新日志包含 SHA-256，旧日志兼容检查 SQLite 完整性或 JSON 可读性。缺失或损坏时停止，保留日志和当前文件，先复制整个项目目录再排查备份。
- 项目打开和保存前检查 `meta.json`，补迁老文件及曾被标为 v2 的不完整记录。迁移前保留备份。

### 4.4 译文包恢复边界

`POST /api/projects/<id>/import-ntpack` 接受 `path`、`mode` 与 `confirm_restore`。默认 `merge` 保留原词条。`overwrite` 允许覆盖冲突（含锁定），保留包外数据。历史 `overwrite=true` 对应后者。

`restore` 要求 `confirm_restore=true` 和 `complete_translation_snapshot=true` 的完整包，先另存 `before_restore_<uuid>.ntpack`，响应 `backup_path` 指向该备份。覆盖全局译文、来源、锁定、全部场景、角色、术语和规则。保留图片 OCR 全局词条，游戏文件和存档不在恢复范围。需要撤销时对备份执行同一恢复流程。旧版包可能截断场景条目，仍支持两种合并，不可用于完整恢复。

---

## 5. 历史样本与回归测试索引

- **脱敏历史样本目录**：`tests/fixtures/legacy/`
  - `v095_project/`：模拟 `v0.9.5` 旧项目（无 `schema_version` / 无 `installations[]` 的 `meta.json`、仅有 `translation_cache.json` 无 `cache.db`、含 `glossary.json` / `terms.json` / `rules.json` / `dialogue_contexts.json` / `ui_texts.json`）。
  - `v095_sample.ntpack`：模拟 `v0.9.5` 导出的 `format_version: 1` 译文包。
- **自动化验证套件**：`tests/test_storage_migration_and_ownership.py`
  - 覆盖：首次迁移、重复运行幂等性、迁移中途失败自动回滚重开、跨介质崩溃日志恢复、高版本数据库/JSON/`.ntpack` 停写保护，以及五大归属场景的逐条内容比对。
