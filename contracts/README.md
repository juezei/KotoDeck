# contracts/ — KotoDeck 前后端接口与任务契约

> 本目录定义 Python 后端（`server/`、`core/`）与 Vue 3 / TypeScript 前端（`desktop/src/`）之间的共享数据契约与回归样例，防止前后端字段漂移或破坏性变更。

---

## 1. 契约清单

| 文件 | 覆盖范围 | 消费方 |
|---|---|---|
| `task_contract.schema.json` | 统一后台任务 `TaskItem`、进度 `TaskProgress`、自动流水线结果 `AutoPipelineResult`、HTTP 错误码（`400`/`403`/`404`/`409`）与 SSE 终态规则 | `server/tasks.py`、`server/routes_system.py`、`core/translation/pipeline.py`、`desktop/src/api/projects.ts`、`TasksView.vue`、`TabPipeline.vue` |
| `fixtures/task_cases.json` | 跨语言共用任务状态与流水线结果样例（正常完成、部分完成、历史旧响应兼容、取消、全失败、挂载失败） | Python 单测与 Node/TypeScript 前端逻辑联合断言 |
| `validator.py` | 契约结构校验器与破坏性变更检查器（`detect_breaking_contract_changes`） | `tests/test_api_contracts.py` |

---

## 2. 兼容演进规则

1. **允许的非破坏性变更**：
   - 在响应体中新增可选字段（`required: false`）并保持既有字段语义不变。
   - 在前端读取端保留对历史旧字段的兼容回退（例如：无顶层 `result.partial_failure` 时回退检查 `result.stages.translate.partial_failure`；取消终态同时识别 `cancelled` 与历史 `stopped`）。
2. **禁止的破坏性变更（由 `detect_breaking_contract_changes` 拦截）**：
   - 删除或重命名已声明的字段（尤其是 `required: true` 字段）。
   - 修改已有字段的数据类型（如 `progress.percent` 从 `number` 改为 `string`）。
   - 收窄枚举允许值集合（如从 `status` 中移除 `cancelled` 或从 `http_errors` 中移除 `409`）。
   - 将既有可选字段改为必填而未提供向后兼容默认值。

## 3. 行动队列与 WebDAV 补充字段（v0.20.15）

- `POST /api/projects/{id}/quality-queue` 可返回 `warnings: string[]` 和行级候选译文 `memory_dst`。类型数量统计全部原文，状态数量限定当前类型与搜索范围。更改标记时校验当前页、原状态和条目版本，过期请求返回 409。
- `POST /api/saves/cloud/sync` 的 `result.uploaded` 与 `result.downloaded` 列出实际传输项。跳过损坏快照时另带 `result.warnings: string[]`，客户端按部分同步展示。旧响应缺少警告时按空列表处理。
- `POST /api/saves/cloud/delete` 接受列表返回的完整路径作为 `filename`，可同时提交 `project_id` 和列表项的 `etag`。提供 ETag 时先比对列表，再用 `If-Match` 执行条件删除。项目级 `cloud-sync` 遇到 WebDAV 连接错误返回 400。

## 4. 离线提取补充字段（v0.20.16）

- `POST /api/projects/{id}/extract` 对吉里吉里接受可选 `encoding`，值为 `auto`、`utf-8`、`cp932`、`utf-16-le` 或 `utf-16-be`。缺省为 `auto`，无效值返回 400。
- 吉里吉里提取任务结果及活跃安装的项目摘要可含 `extraction_summary`，包含 `state`（`script`、`partial`、`dictionary`、`ocr`）、`scripts`、`dialogues`、`choices`、`dictionary`、`reason`。若 `retained` 为真，本次审计已更新，界面仍显示上次成功的原文快照。历史响应缺少摘要时可尝试重新提取。
- Wolf 提取任务增加 `source_counts`、`unique_sources`、`duplicate_positions`、`dialogue_count`、`choice_count`、`coverage`（按来源分组）、`languages`（按语言目录分组）、`mixed_languages`、`mixed_language_items`、`truncated`、`reason`。旧响应缺字段时沿用原有提取数量。

### v0.20.17 增量

- Wolf 的提取请求可带 `source_language`，支持 `auto`、`ja`、`en`、`ko`、`zh`、`unlocalized`。缺省为 `auto`，无效值返回 400。结果中的 `effective_language` 表示实际选中的目录语言。
- Wolf 提取任务返回扫描时统计，项目摘要的可选 `wolf_summary` 返回活跃安装的审计和当前词库统计。`existing_translations`、`needs_review`、`skipped_localized`、`untranslated` 分别计有效译文、校验失败的缓存、仅见于中文目录且无缓存的原文、增量待译，均按唯一原文计数。`imported_existing` 计本次新增导入的有效 MTool 译文。
- `retained: true` 表示上次成功的原文快照仍可浏览。本次审计仍更新，重新成功提取后方可送翻。吉里吉里可选 `extraction_summary.ui` 计可读的系统界面文本位置。

### v0.20.19 增量

- Wolf 的 `wolf_summary.translation_total` 和 `translation_covered` 分别统计可送翻原文及其中的有效译文。项目 `missing` 与待译数一致。手选语言后保留旧快照时，若允许确认空结果，摘要附带 `empty_confirmation`。重新提取时带原 `source_language` 和 `confirm_empty` 提交该值，后端复核安装、扫描结果和确认值。
- 扫盘、识别、单开和批量待确认项在编号归属冲突时可返回 `match_type=ambiguous_ids` 与 `candidate_projects`，单一匹配项目可为空。确认时使用原有 `attach_to_project_id` 或 `force_new`。
- `GET /api/library/catalog/conflicts` 返回 `conflicts`，按作品列出冲突来源、编号及其他所属作品 ID。本地候选用 `external_id` 指向名称库记录。人工采用或仅换图前若记录失效，返回 409。候选可带 `steam_app_id`、`external_ids`、`title_zh_kind`、`title_zh_source` 和 `title_zh_evidence`。
- 批量撤销的 `result.ok=false` 时以 `reason` 提示重试办法，`restored` 仅计本次恢复记录。资料编辑省略未修改的译名、检索词，显式空字符串表示手工清空。

### v0.20.25 增量

- `GET /api/projects/trash` 返回 `projects`，可按 `q` 过滤。回收站记录沿用项目 ID，并附 `trashed_at`（Unix 秒）。`GET /api/projects/{id}/trash-cover` 需要管理令牌。
- `POST /api/projects/{id}/delete` 执行软删除并返回 `result.project_id` 和 `result.trashed_at`。`POST /api/projects/{id}/restore` 返回恢复后的 `project`。同路径恢复冲突返回 409，相似作品返回 409 及 `conflicting_projects`，用户核对后可带 `confirm_similar: true` 保留两份。
- 单条入库精确命中回收路径返回 409 及 `trashed_project_id`，批量入库在逐项 `errors` 中返回同样的字段。扫盘精确命中使用 `status: trashed`。相似安装返回 `trash_match: similar` 和 `trash_projects` 供核对。
- `POST /api/library/chinese-localization-migration` 接受 `action` 为 `preview`、`apply` 或 `rollback`，应用须带 `preview_token`，回退须带 `migration_id`。响应逐项报告已更新、未变化或冲突。项目和安装摘要开放 `chinese_localization`，含存在性、来源、核验状态和证据。
- `POST /api/projects/{id}/chinese-localization` 按 `installation_id` 分页预览原文与安装内译文。`action: review` 按指定安装保存人工核验结论及依据。

### B 版增量

- `POST /api/projects/{id}/metadata-search` 可带 `include_cover_channels: true`，响应可包含 `cover_assets`、`cover_source_errors` 和 `cover_lookup_token`。素材可带渠道、发行版、尺寸和素材类型。采用搜索中的封面时，客户端回传 `cover_lookup_token`，由后端检查当前安装身份和封面版本。
- `POST /api/projects/{id}/cover` 的 `action: restore_auto` 解除手工清空保护，`action: bind_steamgriddb` 用 `game_id` 保存 SteamGridDB 作品绑定。手动移除封面记为手工清空。批量封面结果用 `cover_status`、`cover_reason` 和可选的 `cover_source_errors` 报告各项目状态。
- 搜索结果和项目摘要可返回 `title_candidates`，含候选原写法、来源、语言、发行版、身份关系和确认状态。`POST /api/projects/{id}/adopt-title` 接受 `candidate_id`、`title_revision` 和可选的 `confirm_identity`。待核验候选须确认属于当前发行版，存在明确冲突或版本已变的候选会被拒绝。采用译名只写译名及其依据。批量结果的 `title_report` 分别计数 `matched`、`needs_confirm`、`blank`，并附逐项原因。
- `GET /api/projects/trash` 为每条记录返回 `trash_revision`。`POST /api/projects/trash/batch-restore` 和 `POST /api/projects/trash/permanent-delete` 均接收 `items`，每项含 `project_id` 和 `trash_revision`。恢复相似作品可逐项带 `confirm_similar: true`。彻底删除另须带顶层 `confirm_permanent_delete: true`。响应返回 `succeeded`、`failed` 和逐项 `results`，失败项带 `code`、`error`、`retryable`。

### v0.20.30 增量

- 扫盘同批的 `upgrade_candidate` 可在目标尚未入库时返回空 `matched_project_id` 和候选名称。批量导入按选中目录重新匹配，待确认项使用实际项目 ID。
- 元数据检索、批量预览、单开和补全请求可带 `cover_portrait: true`。素材按 `cover_role`、`cover_release_id`、`cover_edition_title`、`cover_external_id` 展示，`cover_title_visible` 为可选布尔值。批量封面状态增加 `invalid_image`。`POST /api/library/translate-titles` 携带非空 `project_ids` 和 `only_requested_projects: true` 时只返回请求范围的项目摘要。
- 项目、候选与编号核对可返回 `id_sources`，按 `rj_code` 和 `steam_app_id` 标明值、来源和确认方式。发行版选项及项目可带 `release_links`，区分 `same_release` 与 `related`。选择时重查外链，编号或安装冲突返回 409。
- `POST /api/projects/{id}/title-usage` 接收 `candidate_id`、`title_revision`、`confirm_identity` 和 `evidence`（类别、语言地区、摘录、URL、可选原发 URL）或 `remove_url`，返回更新后的 `project`。候选变更、冲突及无效证据返回 409。社区和机器候选均须显式采用。
- `coverage_summary.by_kind.unknown` 统计证据不足的原文位置。Wolf 指令来源可含 `command`、`text_command`、`parameter`，无法核实事件页时保留空编号和 `unknown_event_page` 缺口。

### v0.20.39 批量刮削报告

- 预览和执行结果按渠道返回可选的 `title_source_errors`、`cover_source_errors` 和 `community_source_errors`，键为来源，值为错误原因。旧版 `source_errors` 继续用于预览兼容。
- 每个项目可附 `title_top3`、`cover_top3`、`adopted_title` 和 `adopted_cover`，分别记录候选排序及实际写入结果。项目耗时见 `elapsed_ms`，请求数按主机汇总在 `requests_by_host`。
- 批次 `timing` 包含总耗时 `total_ms`、项目数及耗时分位数。`timing.requests` 按单次请求统计 `count`、`p50_ms` 和 `p95_ms`，零次请求时分位数为 null。

## 5. 运行期查漏

`POST /api/projects/{id}/runtime-observations` 读取或操作当前安装。读列表时省略 `op` 或使用 `list`，`offset` 默认 0，每页 50 行，按末次检测时间倒序。可传列表返回的 `installation` 校验当前安装。其余操作和收录均需传 `installation`。安装已切换、OCR 会话过期或选句变更返回 409，参数无效返回 400。

- 列表返回 `installation`、`items`、`total`、`paused`、`renpy_refresh_available`、`loopback_available`、`pending_count`、`pending_characters` 和可空的 `project`。待译计数按精确原文去重。每行含 `installation`、`source`、`region`、`text`、`first`、`last`、`count`、`status`、`action`、`similar`、`review`。时间为 Unix 秒。状态值为 `untranslated`、`missing_static`、`ocr_review`、`confirmed`、`check_mount`。Ren’Py 漏翻文件只提供原文集合，时间与次数表示 KotoDeck 的检测。
- `op=refresh` 读 Ren’Py 漏翻文件并返回列表及 `result`。`result.status` 为 `refreshed`、`paused` 或 `empty`，另含 `imported`、`repeated` 和可选 `note`。旧 `POST /api/projects/{id}/import-missed` 仍可空体调用，`imported` 表示新增观察数。
- `op=pause` 带布尔值 `paused`。`op=clear` 带 `confirm=true`，清空该安装的观察记录并保留已收录原文和译文。`op=export` 额外返回可本地另存的 `export` 对象，含 `version`、`project_id`、`installation` 和全部 `items`。
- `op=ocr-start` 带框选 `box`，格式 `{x1,y1,x2,y2}` 或四整数数组，返回 `session` 与 `region`。用户启用后串行轮询 `op=ocr-tick`，传 `session`。状态为 `stabilizing`、`unchanged`、`recorded`、`empty`、`busy`、`paused_unfocused`、`native_unavailable` 或 `error`。`recorded` 另带 `text`，失败可带 `warning`。关闭界面时发 `op=ocr-stop` 和 `session`。暂停、清空、切换安装及 Sidecar 重启均结束会话。
- 收录请求为 `{installation, confirm: row.text, source: row.source, region: row.region}`。已存在的原文或译文保留。`{op: "estimate", installation, texts}` 按选句返回现有估价结构。用户确认送译后，再调用现有 `POST /api/projects/{id}/translate` 并传 `{runtime_selection: {installation, texts, confirmed: true}}`，返回原有 `task_id` 和 `queue_id`。
- MV/MZ 和 Tyrano Loader 的 `POST /api/runtime/translate` 只查询作品已有译文。新版 Loader 同时携带安装 ID、引擎来源与作品运行期令牌，只有匹配当前安装和引擎、令牌有效且启用采集时才写观察记录。旧 Loader 可在从未切换目录、切换引擎或关联多安装的单安装作品中观察。`loopback_available` 表示当前引擎支持新版回环。

### v0.20.38 选句、失败重试与续传

- 运行期选句估价返回可选的 `selection_token`。新版桌面在 `runtime_selection` 中携带它与确认值，原文、安装或报价变化返回 409。旧版首次请求仍支持显式确认。
- `POST /api/projects/{id}/retranslate` 的 `source: "failed"` 先传 `preview: true`。任务范围同时提供 `retry_task_id` 和 `retry_queue_id`，省略两者时预览当前安装的项目失败项。返回 `scope`、`installation`、`texts`、`reasons`、`estimated` 和 `preview_token`。提交时带原范围、令牌及 `confirmed: true`，缺确认返回 400，范围或报价过期返回 409。
- `GET /api/queue?summary=1` 省略请求体，可返回 `report` 和 `failed_count`。`POST /api/queue/resume` 提交 `queue_id` 和可选的当次 `budget_limit_cny`，零为解除限额。过期快照或缺失绑定返回 409。任务结果中的 `queue_cost_cny`、`queue_usage` 为累计值。

## 6. 剧本目录与定位

### v0.20.40 中文对照与更新差集

- 项目摘要可返回 `existing_chinese`、`missing`、`update_added`、`update_changed`、`update_removed`、`has_mtool` 和 `mtool_excluded`。`chinese_localization.comparison_state` 取 `present`、`absent`、`pending` 或 `unknown`。人工标记保存在 `manual_source`，仅供显示。
- 翻译与估价支持可选 `translation_scope`，取 `missing`、`full`、`added` 或 `changed`，缺省查漏补缺。跨版本升级可传 `translate_only_added: true`。`GET /api/projects/{id}/entries` 可用 `update_status=added|changed` 过滤，改句行附 `previous_src`、`previous_dst`。
- 导入词典允许 `reuse_mtool: true` 复用 MTool 译文。`POST /api/projects/{id}/export-mtool` 支持输出 MTool JSON，可用 `include_empty` 加入待译原文模板。指定输出路径时，应选游戏目录之外。

- `GET /api/projects/{id}/scenes` 支持按人物、来源、类型和场景过滤。`directory_label` 为显式标签或表示文件入口的 null，缺省沿用 label。地图摘要可含 map_id、event_id、event_name 和零起算的 page。locate_scene 和 locate_index 同时命中优先，索引失效时按唯一场景或 locate_position 定位。歧义返回 409。
- `GET /api/projects/{id}/scene-entries` 支持 scene_id、position_id、entry_index、speaker_id、actor_scenes、scene_search、kind、status、origin、only_issues、q、page 和 size。指定 size 时最多 100 处，原调用缺省时保留单场景完整正文。reading=true 可返回 literal 数字选项，仅用于阅读。Ren’Py 和 Tyrano 的该类条目可通过原脚本行号定位。RGSS 可返回含原空行的 dialogue_text，沿用 src 保存和送译。Wolf 数据库同文可对应多个独立 position_id。display_group 仅在同场景内分组。两个路由收到已失效的 installation_id 均返回 409。
- 校对单句重翻可传 installation_id。安装发生切换或等待模型期间同一词条被修改时返回 409，保留当前文本及锁定状态。

## 7. 基线与跨版本升级

`v0.10.0-beta.3` 标签尚无契约文件，初始基线 `baselines/tasks-v1.json` 取自首次提交契约的 `bd71b09`。`tests/test_api_contracts.py` 在常规单测和 CI 比较基线与当前契约，拒绝新增必填字段、引用变化和约束收窄。发布后另存经过审核的版本基线，保留历史文件，不随候选自动刷新。

升级结果 `UpgradeResult` 嵌套 `pipeline`，顶层 `partial_failure` 兼容缺省。界面同时读取嵌套翻译结果、挂载错误及 `migrated_saves.error`。共享样例覆盖旧版缺省状态、部分翻译失败、挂载失败、存档失败及成功。

## 安装归属与作品卡（v0.20.33）

- 单开、识别、扫描和批量入库可返回 `ambiguous_candidates`。多候选时 `matched_project` 为空，`candidate_projects` 按项目 ID 顺序列出编号、目录、`candidate_version` 和 `candidate_revision`。桌面确认归入或替换时回传所选修订值。过期返回 409 或批次行错误 `installation_changed`。单独入库沿用 `force_new`。
- 卡组核对失败时列表返回 `work_group_warning` 和可选的 `work_group_owner_id` 供撤销。展示时展开各项目，成员搜索命中可直达自己的工作台。

## 人设与重提（v0.20.35）

- 项目 `glossary` 接口返回卡片和 `revision`。保存时可带回该修订值，拒绝过期写入和编号冲突。旧请求仍可按唯一非空引擎变量关联。
- 通用后台 `extract` 请求可传 `review: "preview"`，结果 `result.review` 给出前后数量、减少的原文数、消失的角色和确认 token。传回 `review: token` 重新提取并核对。用项目摘要中的 `extraction_undo_token` 作为 `undo_token` 可撤回最近一次确认。Wolf 和 KAG 继续使用专用参数。
