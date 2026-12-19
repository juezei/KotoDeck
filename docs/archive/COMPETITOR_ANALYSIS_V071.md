# NextTrans 竞品对比与代码审计报告（v0.7.1 历史归档）

> **【归档说明】** 本报告针对早期 `NextTrans v0.7.1` 进行审计。报告中列出的全部 🔴 高危问题（运行期 LLM 拆包 Bug、RPGM 401 多行匹配、SQLite `CacheStore` 并发锁、本地 API `X-NT-Token` 与 Origin 隔离、`.rpa` 受限反序列化、NSIS 更新 SHA-256 校验与 190+ 自动化测试）**均已在 `v0.9.5 ~ v0.10.0-beta.7` 中全部修复闭环**。仅作历史技术演进备查。

> 调研对象：NextTrans v0.7.1（commit `55a7c60`，Phase 4）
> 方法：通读 `core/`、`adapters/`、`server/`、加载器模板与打包脚本（约 7k 行）；联网核对同类开源项目 README / 文档。
> 结论分级：🔴 功能失效或安全风险，建议立即修复；🟠 影响质量或覆盖率；🟢 体验 / 工程改进。
> 说明：第一章问题均为**读代码确认**（未运行实测），个别推断处已注明。

## 目录

1. [现状速览](#一现状速览)
2. [代码审查：已确认的问题](#二代码审查已确认的问题)
3. [同类项目调研](#三同类项目调研)
4. [能力对比矩阵](#四能力对比矩阵)
5. [可借鉴的设计（按模块）](#五可借鉴的设计按模块)
6. [工程化改进](#六工程化改进)
7. [路线图建议](#七路线图建议)
8. [附录：修复要点速查](#附录修复要点速查)

---

## 一、现状速览

| 维度 | 现状 |
|---|---|
| 架构 | Python 核心 + `http.server` 手写 REST（`server/app.py` 1073 行）+ 原生 JS 单页（`web/app.js` 1827 行）+ pywebview 桌面壳 |
| 引擎 | Ren'Py（`.rpy` 正则提取 + `.rpyc/.rpa` 安全反序列化）、RPG Maker MV/MZ（JSON 提取 + JS 插件）、Unity（仅桥接 XUnity 文本文件） |
| 翻译 | 多协议 LLM（OpenAI 兼容 / Claude / Gemini / Ollama）；场景内上下文窗口 + 前后文 + 人设卡 + 术语；缩批重试 → Google 兜底 |
| 质检 | 占位符校验、残留英文、长度异常、人名不一致；CSV 校对导入导出（`key_hash` 防误改） |
| 运行期 | 插值前整句匹配（Ren'Py `say_menu_text_filter`）、漏句捕获、实时补翻接口 `/api/runtime/translate` |
| 附加功能 | 游戏库 / 封面 / 标签、存档备份与 WebDAV 云同步、图片 OCR 重绘、截屏 OCR、自动更新、版本指纹迁移 |
| 测试 | **无**任何自动化测试 |

**核心优势**（相比 MTool / 传统工具）：
- 基于源码结构化提取，带剧情上下文的大模型精翻，而不是逐句孤立机翻；
- Ren'Py 在变量插值之前做整句匹配，从机制上避免“[mc] 切碎导致语序生硬”；
- 角色人设卡自动生成，质检后可定向回炉重翻，形成闭环；
- 挂载 / 卸载零残留，同一游戏的不同版本可以通过指纹复用词库。

## 二、代码审查：已确认的问题

### 2.1 🔴 功能失效 / 数据丢失

**① 运行期实时翻译的 LLM 路径实际不可用** — [translator.py:480](../../core/translator.py)
```python
raw, _ = call_llm(rt_cfg, msgs)      # call_llm 返回 str，拆包必抛 ValueError
arr = parse_json_array(raw)          # 返回 dict，下一行却当 list 遍历
by_id = {str(it.get("id")): ... for it in (arr or []) if isinstance(it, dict)}
```
异常被 `except Exception: pass` 吞掉，因此**游戏内补翻始终走 Google**，人设卡和术语都没有生效。
修复：`raw = call_llm(...)`，`by_id = parse_json_array(raw)`；同时把吞掉的异常写进日志。

**② RPG Maker 对话基本无法命中词库** — [loader_template.js:101](../../adapters/rpgmaker/loader_template.js)
- 提取阶段把连续的 401 指令以 `\n` 拼成一条，作为词库的键（`_extract_event_list`）；
- 运行时 `Game_Interpreter.command101` 对每一行 401 **单独调用** `$gameMessage.add(line)`，按行查表自然对不上；
- 未命中的行会被逐行送去实时翻译，产生“半句英文半句 Google”的结果。

修复：改为 Hook `Game_Interpreter.prototype.command101`，先把后续 401 收集成整段，再查整段译文，译文按窗口宽度重新折行后逐行 `add`（参考 DazedMTLTool / Translator++ 的 word wrap）。兜底方案：`install_hook` 时在行数一致的情况下派生逐行映射（Ren'Py 适配器里已有同样逻辑）。

**③ 翻译任务与实时接口并发写词库，存在丢失更新** — [translator.py:199](../../core/translator.py) / [translator.py:501](../../core/translator.py)
翻译任务持有整份词库的内存副本，每 50 条整体覆盖写盘；实时接口则是“读盘 → 合并 → 写盘”。翻译任务下一次保存会把实时接口写进去的条目覆盖掉。
修复：所有读写统一经由一个进程内单例 `CacheStore`（加锁 + 增量写），或直接改用 SQLite（见 6.2）。

### 2.2 🔴 安全

**④ 本地 API 无鉴权 + `CORS: *` + 明文返回密钥** — [app.py:445](../../server/app.py)
- `GET /api/settings` 明文返回 `api_key`、`webdav_pass`；
- 所有响应都带 `Access-Control-Allow-Origin: *`，浏览器里打开的**任意网页**都能用 `fetch("http://127.0.0.1:8765/...")` 读取密钥，或调用启动 exe、删除项目、覆盖存档等接口；
- `--lan` 模式绑定 `0.0.0.0`，整个局域网都能直接访问。

修复：
1. 去掉 `*`，只允许本服务自身的 Origin；校验 `Host` 头防 DNS rebinding；
2. 启动时生成随机 token，由桌面壳注入前端，所有 `/api/*` 校验 `X-NT-Token`；游戏加载器只开放 `/api/runtime/*`，使用单独的低权限 token；
3. 设置接口对密钥打码（`sk-****abcd`），写入时空值表示不修改；
4. 局域网模式强制 token，并在 UI 显示二维码配对。

**⑤ `.rpa` 索引用裸 `pickle.loads` 反序列化** — [rpyc_reader.py:60](../../adapters/renpy/rpyc_reader.py)（另见 335、363 行）
`.rpyc` 已经使用 `_SafeRenPyUnpickler`，但 RPA 索引仍是 `pickle.loads`。来源不明的游戏包可以借此**在 NextTrans 进程中执行任意代码**。
修复：RPA 索引也改用受限的 Unpickler，只放行 `dict / list / tuple / bytes / str / int`。

**⑥ 自动更新没有完整性校验** — [updater.py:112](../../core/updater.py)
下载 zip/exe 后直接解压并 robocopy 覆盖，不校验哈希或签名；配合“代理前缀”，中间人可以替换更新包。
修复：发布时附带 `SHA256SUMS`（最好再加 minisign / Ed25519 签名），下载后先校验再应用。

### 2.3 🟠 正确性 / 兼容性

| # | 问题 | 位置 | 建议 |
|---|---|---|---|
| ⑦ | `--lan` 时 `NEXTTRANS_SERVER_URL=http://0.0.0.0:8765` 被写进游戏加载器；Windows 客户端一般无法连接 0.0.0.0（按经验推断，未实测） | [app.py:1065](../../server/app.py) | 加载器里固定写 `127.0.0.1`，监听地址与回连地址分开 |
| ⑧ | MV 把 `params[0]`（立绘文件名，如 `Actor1`）当作说话人 | [adapter.py:50](../../adapters/rpgmaker/adapter.py) | 无 MZ 名字框时，从首行 `\n<Name>` / `Name:` / `【Name】` 等常见写法识别；否则设为 `None`，立绘文件名只作为提示 |
| ⑨ | Ren'Py 加载器直接**覆盖** `say_menu_text_filter` / `replace_text`，游戏原有的过滤器失效 | [loader_template.rpy:204](../../adapters/renpy/loader_template.rpy) | 先保存原函数，再串联调用 |
| ⑩ | 实时译文回来后没有刷新当前对话 | 同上 | 主线程里调用 `renpy.restart_interaction()`（借助 `renpy.invoke_in_main_thread`） |
| ⑪ | 漏句只在 `atexit` 时落盘，游戏崩溃或强制结束就丢了 | 同上 | 每 N 条或每 30 秒追加写一次 |
| ⑫ | 自动字体写死 `C:\Windows\Fonts\msyh.ttc`，且只设置了 `style.default` | 同上 | 把开源字体（思源黑体 / 霞鹜文楷）复制进 `game/`，同时设置 `gui.text_font` / `gui.name_text_font` / `gui.interface_text_font`，或使用 `config.font_replacement_map` |
| ⑬ | RPG Maker 没有中文字体替换，MV 默认字体缺大量简体字，会显示成方块 | 加载器 | 注入 `@font-face` 或改写 `Window_Base.prototype.standardFontFace`（MZ 用 `$dataSystem.advanced.mainFontFilename`） |
| ⑭ | 屏幕 / 图片 OCR 的结果通过 `translate_runtime_texts` 写入**项目词库**，OCR 噪声会污染正式译文 | [screen_ocr.py:158](../../core/screen_ocr.py) | 写入单独的 `ocr_cache`，或加 `source=ocr` 标记，挂载导出时排除 |
| ⑮ | 词库只保存 `{原文: 译文}`，没有来源和状态（蓝图里设计的 `source / updated_at` 未实现） | `core/project.py` | 见 6.2；“全量润色”需要跳过 `manual / locked` 条目 |
| ⑯ | 占位符规则只覆盖 `[...]` / `{...}`，RPG Maker 的 `\C[2]`、`\N[1]`、`\G`、`\|`、`\!`、`\>` 不受保护；模型丢掉反斜杠后，`[2]` 依然能通过校验 | [common.py:13](../../core/common.py) | 由每个适配器提供 `token_patterns`，`validate` 按引擎选择规则 |
| ⑰ | 存档恢复只过滤了 `..`，没有拒绝绝对路径 / 盘符开头的条目（云端下载的 zip 不可信） | [saves.py:322](../../core/saves.py) | `os.path.realpath` 后校验结果仍在目标目录内 |
| ⑱ | README 仍写“Phase 2”，启动路径为 `D:\MTool\NextTrans`，与实际状态（Phase 4 / 桌面目录）不一致 | `README.md` | 更新文档 |

## 三、同类项目调研

以下项目均通过 GitHub 仓库与 README 核实（数据截至调研当日）：

| 项目 | 仓库 / 开源协议 | Stars（约） | 定位与覆盖引擎 | 值得重点关注的特性 |
|---|---|---:|---|---|
| **GalTransl** | `xd2333/GalTransl`（GPL-3.0） | 2,400+ | Galgame 内嵌补丁自动化翻译流水线（Tauri + React 桌面端） | • 三层字典体系：译前字典、GPT 字典（人设/人称/生词）、译后字典与条件字典<br>• 丰富的译后问题检测（残留日文、标点错漏、换行不一致、退化重复、长度异常）并支持定向重翻<br>• 实时缓存 + 断点续翻；支持 SakuraLLM 专用提示词<br>• 已引入「提取 Agent / 翻译 Agent」降低未知引擎门槛 |
| **LinguaGacha** + **KeywordGacha** | `neavo/LinguaGacha`（闭源展示，All Rights Reserved，**仅借鉴思路，不复用代码**）<br>`neavo/KeywordGacha` | 2,800+<br>900+ | 全格式 AI 翻译（含 MTool / Ren'Py / RPG Maker / Godot / Tyrano / Kirikiri / WolfRPG / SRPG Studio 等） | • `KeywordGacha`：用 LLM 自动从全文抽取专有名词（人名/地名/招式/组织）并生成术语表<br>• 译前/译后正则替换、禁翻表、质量审校闭环<br>• 支持多种游戏导出格式与漫画/字幕统一管线 |
| **AiNiee** | `NEKOparapa/AiNiee`（AGPL-3.0） | 6,500+ | 多模态 AI 翻译工具（RPG/SLG 游戏、电子书、字幕、漫画等） | • 多 API Key 轮换、RPM/TPM 并发限速控制<br>• 提示词工程模板库、术语表、禁翻表、正则保护<br>• 实时 Token 与费用统计 |
| **SakuraLLM** | `SakuraLLM/SakuraLLM`（GPL-3.0） | 4,800+ | 轻小说 / Galgame 专用日→中本地大模型 | • 专为二次元文本微调，日翻中自然度高且无商业 API 风控拒答<br>• 标准化 GPT 字典输入格式，便于和通用管线对接 |
| **XUnity.AutoTranslator** | `bbepis/XUnity.AutoTranslator`（MIT） | 3,500+ | Unity 游戏运行期自动翻译插件（BepInEx / MelonLoader，支持 Mono & IL2CPP） | • **`CustomTranslate` 自定义 HTTP 接口**：`GET <Url>?from=&to=&text=` 返回纯文本译文<br>• 正则翻译行 `r:"..."=...` 与拆分正则 `sr:`（把动态拼接 UI 拆开再查表）<br>• 自动字体覆盖（`OverrideFont`）、文本自动缩放防溢出（`Resize`）、文本预处理替换 |
| **LunaTranslator** | `HIllya51/LunaTranslator`（GPL-3.0） | 14,300+ | 视觉小说实时翻译（文本 Hook + OCR + 剪贴板） | • 面对未知或加密引擎时的通用兜底方案（内嵌 Hook + 多引擎离线/在线 OCR）<br>• 悬浮透明译文窗、热键查词、多翻译源并行对比 |
| **DazedMTLTool** | `dazedanon/DazedMTLTool`（MIT） | 14 | RPG Maker 等游戏 AI 翻译工具 | • RPG Maker 完整事件代码提取（含战斗/改名/插件指令）<br>• 面向对话框宽度的自动折行（Word Wrap） |
| **Translator++** | 商业/免费版（`dreamsavior.net`，未逐页核对最新版本号） | — | 综合游戏翻译工作台（RPG Maker 全系列、Ren'Py、WolfRPG、Tyrano、Unity 等） | • 表格化上下文校对界面（按地图/事件分组，支持原文/机翻/精校多列与行级锁定）<br>• 内置自动折行、标签保护、一键导出独立补丁 |
| **MTool** | 闭源工具（未核对官网最新清单） | — | 通用游戏运行期挂载翻译（引擎覆盖极广） | • 社区云词库按游戏共享，极大降低普通玩家门槛<br>• 一键注入启动，无需了解引擎细节 |

---

## 四、能力对比矩阵

`●` 完善 / 强项　`◐` 部分支持或有缺陷　`○` 暂缺

| 能力维度 | NextTrans（现状） | GalTransl | LinguaGacha / AiNiee | XUnity | Translator++ | MTool |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| 源码级上下文精翻（剧情/分支/人设） | **●** | **●** | ● | ○ | ◐ | ○ |
| 插值前整句匹配（Ren'Py 不切碎变量） | **●** | ●（内嵌） | ◐ | ◐（`r:`/`sr:`） | ◐ | ○ |
| 角色人设卡自动生成 | **●** | ◐（手动 GPT 字典） | ●（KeywordGacha） | ○ | ○ | ○ |
| 译前 / 译后替换 & 禁翻表 | ○ | **●** | **●** | ◐ | ● | ○ |
| 多源语言（日文 / 韩文）与 SakuraLLM | ○（写死英文） | **●** | **●** | ● | ● | ● |
| 多 Key 轮换 / RPM 限速 / 真实费用统计 | ○（粗略估算） | ● | **●** | ○ | ○ | — |
| 引擎覆盖广度 | ◐（3 个，Unity 仅文件桥） | ◐（需配合提取器/Agent） | ● | Unity 专精 | **●** | **●** |
| RPG Maker 自动折行 & 字体替换 | ○（且对话查表有 bug） | — | ◐ | — | **●** | ● |
| Unity 实时 LLM 翻译 | ○ | — | — | **●**（CustomTranslate） | ◐ | ● |
| 未知引擎通用兜底（Hook / 悬浮 OCR） | ◐（有截屏 OCR，无悬浮窗） | ○ | ○ | ○ | ○ | ◐ |
| 上下文表格校对（带状态/锁定） | ○（仅词典搜索 + CSV） | ◐ | ◐ | ○ | **●** | ◐ |
| 词库元数据 & 增量存储 | ○（纯 JSON 键值） | ● | ● | ○ | ● | ● |
| 存档管理 / 云同步 / 图片 OCR 重绘 | **●**（差异化亮点） | ○ | ◐（漫画） | ○ | ○ | ○ |
| 社区译文包 / 独立补丁导出 | ○（仅 MTool JSON） | ●（补丁） | ◐ | ●（txt） | ● | **●**（云词库） |

## 五、可借鉴的设计（按模块）

### 5.1 翻译管线与 LLM 调度（借鉴 GalTransl / LinguaGacha / AiNiee / SakuraLLM）

1. **三层字典与规则体系**
   - **译前替换（Pre-Dict）**：把容易被模型误译或破坏的固定词/符号先归一化；
   - **禁翻表（Do-Not-Translate）**：技能代码、英文专有缩写、UI 快捷键等跳过翻译或强制原样保留；
   - **译后替换（Post-Dict）**：统一标点（半角→全角）、修正高频机翻腔、强制替换人名误译。
2. **自动术语抽取（借鉴 KeywordGacha）**
   - 现有 `profiler.py` 只覆盖 `define` 定义的角色；可增加一次轻量扫描，让 LLM 从剧情高频实体中抽取地名、组织、招式、道具名，人工确认后写入 `terms.json`。
3. **支持多源语言 + SakuraLLM 专用模式**
   - 现有 `SYSTEM_PROMPT` 写死“英文”，`google_translate` 写死 `sl="en"`；
   - 增加项目级 `source_lang`（`auto / en / ja / ko`），检测日文比例自动切换提示词与 Google `sl=ja`；
   - 为本地 Ollama / llama.cpp 增加 **SakuraLLM 提示词模板**（适配其 GPT 字典格式，解决 R18 商业 API 拒答问题）。
4. **Prompt 前缀缓存与结构化输出**
   - DeepSeek / Claude / OpenAI 均支持前缀缓存：把稳定的 System Prompt 与全局人设卡放在最前面，变化内容（`previous_lines` / `lines`）放在后面，可显著降低输入成本；
   - 对支持 JSON Mode / `response_format` 的模型开启结构化输出，降低 `parse_json_array` 失败率。
5. **多 Key 池、限速与真实计费**
   - 允许一个 Profile 配置多个 API Key 轮询，遇 429 自动切换并退避；
   - 引入令牌桶按 RPM / 并发数限速；
   - 解析接口返回的 `usage`（`prompt_tokens` / `completion_tokens` / `prompt_cache_hit_tokens`），替代 `server/app.py` 里的粗略估算。
6. **更细粒度的 QA 规则（借鉴 GalTransl）**
   - 新增检查项：换行符数量不一致、重复退化检测（同词连续重复 ≥3 次）、括号/引号不配对、UI 文本超长溢出预警（按字符宽度估算）。

### 5.2 引擎适配器与运行期挂载

**Ren'Py**
- **串联原 Hook**：挂载时保存原有的 `config.say_menu_text_filter` / `config.replace_text`，先调原函数再查词典，避免破坏游戏自带文本处理；
- **实时刷新与定期落盘**：实时译文返回后通过 `renpy.invoke_in_main_thread(renpy.restart_interaction)` 刷新当前对白；漏句每 N 条或每 30 秒落盘；
- **导出官方 `tl/schinese` 翻译文件**：作为“独立补丁模式”的选项，完全兼容 Ren'Py 原生语言切换与安卓/Mac 端，且支持打包成可分享的独立 zip。

**RPG Maker MV / MZ（借鉴 Translator++ / DazedMTLTool）**
- **修复整段对话 Hook + 自动折行**：Hook `Game_Interpreter.prototype.command101`，合并连续 401 整段查表，译文按对话框像素宽度（或中文字数阈值，区分有无立绘头像）自动折行再 `add`；
- **补齐静态提取覆盖面**：
  - 地图显示名 `MapInfos.json` / `displayName`；
  - `Troops.json` 战斗事件；
  - 事件指令 `320`（改名）、`324`（改称号）、`325`（改简介）、`356 / 357`（常见插件指令里的文本参数）；
  - `System.json` 中的 `elements`、`skillTypes`、`weaponTypes`、`armorTypes`、`equipTypes`、`currencyUnit`。
- **自动替换中文字体**：在加载器中注入 `@font-face` 或覆盖 `Window_Base.prototype.standardFontFace`（MZ 覆盖 `$dataSystem.advanced.mainFontFilename`），解决方块字问题。

**Unity（借鉴 XUnity.AutoTranslator）**
- **零成本接入 XUnity `CustomTranslate` 协议**（性价比最高）：
  - 在 `server/app.py` 增加一个极简接口：
    `GET /api/xunity/translate?project_id=<id>&from=ja&to=zh&text=<urlencoded>`，直接返回 `text/plain` 译文；
  - 在 `UnityAdapter.install_hook` 时可自动生成/更新 `BepInEx/config/AutoTranslatorConfig.ini` 的 `[Service] Endpoint=CustomTranslate` 与 `[Custom] Url=...`；
  - 这样 Unity 游戏就能直接复用 NextTrans 的项目词库、角色人设卡与大模型实时翻译。
- **进阶能力**：
  - 支持导出 XUnity 的 `r:"..."=...` 正则翻译行与 `sr:` 拆分规则；
  - 一键检测 Mono / IL2CPP 并引导安装对应版本 BepInEx + XUnity；
  - 探索基于 `UnityPy` 的静态 `TextAsset` / Localization 表提取。

**新引擎与通用兜底（借鉴 MTool / LunaTranslator）**
- **下一批低成本引擎优先级**：TyranoScript（纯 HTML/JS，可直接复用 RPG Maker 的 JS 插件挂载思路）→ RPG Maker VX Ace（`.rvdata2`）→ Wolf RPG → KiriKiri；
- **未知引擎兜底**：把现有的 `screen_ocr.py` 扩展为“热键触发 + 固定区域轮询 + 透明悬浮译文窗”，类似 LunaTranslator 的轻量版，让无法静态提取的游戏也能直接用上项目人设卡与大模型。

### 5.3 校对、分享与生态

1. **上下文表格校对器（借鉴 Translator++）**
   - 在现有词典搜索外，新增“按场景/地图浏览”的表格视图：展示说话人、前一句、原文、译文、来源（LLM / Google / Manual）、状态（待校 / 已校 / 锁定），支持快捷键保存与下一条；
   - 锁定的条目在“全量润色”或重翻时强制跳过。
2. **独立补丁导出 & 译文包格式**
   - 一键打包“脱离 NextTrans 可独立运行”的汉化补丁 zip（含加载器 + 词库 + 字体 + 卸载脚本），方便分享给朋友；
   - 定义带指纹和版本号的 `.ntpack` 译文包（词库 + 人设 + 术语 + 元数据），支持导入导出与冲突合并，为后续社区共享（类似 MTool 云词库）打基础。

## 六、工程化改进

### 6.1 自动化测试（当前为 0）
引入 `pytest`，优先覆盖最容易回归且代价最低的 4 类测试：
1. **校验器测试**：覆盖 `validate` 及各引擎自定义 `token_patterns`（Ren'Py `[mc]/{i}`、RPG Maker `\C[2]/\N[1]/\G`、嵌套与未闭合括号）；
2. **提取器快照测试**：准备最小样例目录（`tests/fixtures/renpy_mini`、`rpgm_mv_mini`、`unity_mini`），断言提取的场景数、说话人、选项、UI 条目；
3. **实时翻译与并发测试**：Mock `call_llm`，验证 `translate_runtime_texts` 正常走 LLM、异常记日志并回退 Google、并发写入不丢条目；
4. **安全测试**：验证未带 Token 被拒、`.rpa` 恶意 pickle 被拦截、存档恢复路径穿越被拒绝。

### 6.2 词库存储升级为 SQLite
将 `translation_cache.json` 升级为单项目 `cache.db`（启动时自动兼容迁移旧 JSON）：
```sql
CREATE TABLE entries (
  src        TEXT PRIMARY KEY,
  dst        TEXT NOT NULL,
  source     TEXT NOT NULL,   -- llm | google | manual | imported | ocr
  status     TEXT DEFAULT 'auto', -- auto | reviewed | locked
  model      TEXT DEFAULT '',
  updated_at INTEGER NOT NULL
);
```
收益：
- 彻底解决批量翻译与实时补翻并发覆盖写盘的问题（WAL 模式 + 事务）；
- 大词库（5 万条以上）不再每 50 条全量序列化整个 JSON；
- 天然支持来源区分、“锁定人工译文不被润色覆盖”、以及按来源/状态筛选校对。

### 6.3 服务端与前端结构整理
- **后端路由拆分**：`server/app.py`（1073 行手写 `if self.path == ...`）拆分为 `server/routes/{projects,translate,saves,ocr,settings,runtime}.py`（或平滑迁移到 FastAPI）；
- **任务推送**：用 SSE（`text/event-stream`）替代前端轮询，降低延迟并支持实时日志流；
- **前端模块化**：`web/app.js`（1827 行单文件）按视图拆分为 ES Modules（无需引入重型构建工具即可用 `<script type="module">`）；
- **结构化日志**：替换关键路径的 `except Exception: pass`，写入轮转日志文件 `projects/_logs/nexttrans.log`，方便排查运行期问题。

---

## 七、路线图建议

| 阶段 | 目标 | 核心事项 |
|---|---|---|
| **P0：止血修复**（1~2 天） | 修掉已确认的功能失效与安全风险 | ① 修 `translate_runtime_texts` LLM 拆包/解析 bug<br>② 修 RPG Maker `command101` 整段查表<br>③ 词库写锁防并发覆盖<br>④ 本地 API 加 Token 鉴权、收紧 CORS、密钥打码<br>⑤ `.rpa` 改用受限 Unpickler + 存档解压路径校验<br>⑥ 修 `--lan` 写入 `0.0.0.0` 问题 |
| **P1：质量与稳定性**（1~2 周） | 把现有三引擎打磨扎实 | • 按引擎区分 `token_patterns` 占位符校验<br>• RPG Maker 自动折行 + 中文字体 + 补齐提取范围<br>• Ren'Py 加载器串联原 Hook / 实时刷新 / 定时落盘 / 打包字体<br>• 词库迁移 SQLite（含 `source / status`）<br>• 建立 `pytest` 基础回归测试<br>• 更新包 SHA256 校验 |
| **P2：能力跃升**（2~4 周） | 追平一线开源工具的核心优势 | • 支持日文/多源语言 + SakuraLLM 模板<br>• 译前/译后替换 + 禁翻表 + 自动术语抽取（类 KeywordGacha）<br>• XUnity `CustomTranslate` 接口对接<br>• 上下文表格校对器（含行级锁定）<br>• 多 Key 轮换 + 真实 Token 费用统计 + 细粒度 QA |
| **P3：生态与扩展**（长期） | 扩大引擎覆盖与分享闭环 | • 新引擎：TyranoScript → VX Ace → Wolf RPG<br>• 未知引擎兜底：热键 + 悬浮透明 OCR 译文窗<br>• 独立补丁 zip 导出 & Ren'Py `tl/schinese` 导出<br>• `.ntpack` 译文包格式与分享机制 |

---

## 附录：修复要点速查

| 编号 | 文件 | 行号 | 一句话定位 |
|---|---|---|---|
| ① | [core/translator.py](../../core/translator.py) | 480-486 | `call_llm` 返回值误拆包 + `parse_json_array` 返回值当 list 遍历 |
| ② | [adapters/rpgmaker/loader_template.js](../../adapters/rpgmaker/loader_template.js) | 101-104 | `Game_Message.add` 逐行查表与提取的整段键不匹配 |
| ③ | [core/translator.py](../../core/translator.py) | 199, 501 | 批量翻译全量覆盖写盘与实时翻译并发冲突 |
| ④ | [server/app.py](../../server/app.py) | 445-447, 494 | `CORS: *` + 无鉴权 + `GET /api/settings` 明文返回密钥 |
| ⑤ | [adapters/renpy/rpyc_reader.py](../../adapters/renpy/rpyc_reader.py) | 60, 335, 363 | `.rpa` 索引用裸 `pickle.loads` |
| ⑥ | [core/updater.py](../../core/updater.py) | 112-149 | 自动更新缺少 SHA256 / 签名校验 |
| ⑦ | [server/app.py](../../server/app.py) | 1065 | `--lan` 时 `NEXTTRANS_SERVER_URL` 为 `0.0.0.0` |
| ⑧ | [adapters/rpgmaker/adapter.py](../../adapters/rpgmaker/adapter.py) | 50-52 | MV 把立绘文件名当说话人 |
| ⑨-⑫ | [adapters/renpy/loader_template.rpy](../../adapters/renpy/loader_template.rpy) | 167, 204-218 | 覆盖原 Hook / 未刷新交互 / 仅退出落盘 / 硬编码 Windows 字体 |
| ⑭ | [core/screen_ocr.py](../../core/screen_ocr.py) | 158 | OCR 翻译结果混入正式项目词库 |
| ⑯ | [core/common.py](../../core/common.py) | 13, 67-79 | `TOKEN_RE` 未保护 RPG Maker 反斜杠控制符 |
| ⑰ | [core/saves.py](../../core/saves.py) | 322-324 | 存档恢复未用 `realpath` 校验防绝对路径穿越 |
