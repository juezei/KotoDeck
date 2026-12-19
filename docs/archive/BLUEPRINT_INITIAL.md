# 下一代通用游戏翻译软件 — 双轨架构早期立项蓝图（历史归档）

> **【归档说明】** 本文档为项目从早期原型迈向双轨架构时的**立项概念蓝图**（文中 `my-game-translator/`、`HSTutor_Extract` 等路径与命名均为早期草稿）。当前真实分层架构与源码定位请以 [docs/ARCHITECTURE.md](../ARCHITECTURE.md) 与 [docs/UI_DESIGN.md](../UI_DESIGN.md) 为准。

> 核心定位：**静态结构化抓取（决定翻译质量上限） + 运行期 Hook 补漏与无侵入挂载（决定覆盖率下限与兼容广度）**，以大模型上下文精翻为核心，彻底解决传统工具“无上下文、切碎变量、脏数据多、无质检闭环”四大痛点。

---

## 一、总体分层架构

```text
┌──────────────────────────────────────────────────────────┐
│  桌面端 UI（Tauri v2 + Vue 3 + TypeScript + Tailwind）    │
│  4 入口极简架构 · 封面游戏库 · 5-Tab 工作台 · 托盘/热键   │
│  详细布局规范见 docs/UI_DESIGN.md                         │
└─────────────────────────┬────────────────────────────────┘
                          │ 本地 HTTP / SSE (127.0.0.1:8765)
┌─────────────────────────▼────────────────────────────────┐
│  Python 核心引擎（可直接复用 HSTutor_Extract 现有模块）    │
│  ├─ Detector：自动识别游戏引擎与版本指纹                  │
│  ├─ Pipeline：人设抽样 → 上下文分批 → 校验重试 → 兜底     │
│  ├─ QA & Review：自动质检 → 定向重翻 / 表格校对           │
│  └─ Cache Store：按原文索引的跨版本主词库（SQLite/JSON）  │
└─────────────────────────┬────────────────────────────────┘
                          │ 标准 EngineAdapter 插件接口
┌─────────────────────────▼────────────────────────────────┐
│  引擎插件层（按引擎热插拔）                               │
│  ├─ RenPyAdapter（Phase 1 MVP）                          │
│  ├─ RPGMakerAdapter（Phase 2：MV / MZ）                  │
│  ├─ UnityAdapter（Phase 3：桥接 BepInEx）                │
│  └─ GenericMToolCompat（兼容导入/导出 MTool JSON 模板）   │
└──────────────────────────────────────────────────────────┘
```

---

## 二、统一中间数据结构（IR）

所有引擎插件提取出的文本，统一转成以下结构，翻译管线无需关心具体引擎：

- **`scenes`（剧情上下文）**：`scene_id`、`branch`、`entries: [{id, type, speaker_var, speaker, text}]`
- **`ui_items`（界面/提示）**：`{id, file, type, text}`
- **`glossary`（角色人设卡）**：`{var, name, zh, style, relations, aliases, note}`
- **`terms`（固定术语表）**：`{en: zh}`
- **`cache`（主词库，跨版本核心资产）**：
  - 键：`src`（原文）
  - 值：`{dst, source: "llm"|"google"|"manual"|"imported", updated_at}`（导出时压平为 `{原文: 译文}`）

---

## 三、引擎插件标准接口（`EngineAdapter`）

每个引擎只需实现 5 个方法即可接入整套翻译、质检、校对与挂载能力：

```python
class EngineAdapter:
    name: str  # "renpy" / "rpgmaker_mv" / "unity"

    def detect(self, game_dir: str) -> bool: ...
    def extract(self, game_dir: str) -> ExtractResult: ...          # 静态结构化提取 + 漏抓自检
    def install_hook(self, game_dir: str, dict_path: str, cfg: dict): ...   # 放入极简 Loader
    def uninstall_hook(self, game_dir: str): ...                    # 删除 Loader，零残留还原
    def export_dict(self, cache: dict, out_path: str, template=None): ...   # 导出挂载词库
```

### 主流引擎的“静态 + 运行期 Hook”双轨对照

| 引擎 | 静态结构化提取（主路） | 运行期挂载 & 补漏（Hook 路） | 卸载还原 |
|---|---|---|---|
| **Ren'Py** | 解析 `.rpy`（未解包时可选调 UnRen/rpatool） | 放入 1 个 `game/00_trans_loader.rpy`，挂 `config.say_menu_text_filter`（插值前整句匹配 `[mc]`）+ `config.replace_text` | 删除该 `.rpy/.rpyc` |
| **RPG Maker MV/MZ** | 解析 `data/Map*.json`、`CommonEvents.json`、`Actors/Items/...json`（保留事件顺序与立绘头像） | 注入 1 个 `js/plugins/TransLoader.js`，拦截 `Window_Base.prototype.drawTextEx` 与数据库加载 | 移除插件注册与该 `.js` |
| **Unity** | 可选解析 `TextAsset`/资源包；加密游戏直接走右路 | 桥接 BepInEx 插件，拦截 `TMP_Text` / `UI.Text` / `GUI`，实时查库 + 记录未命中 | 移除插件 DLL |
| **MTool 兼容模式** | 仍走源码结构化翻译 | 导出时传 `--mtool-template`，自动保留元信息头并按占位符对齐碎片键 | 无需改游戏目录 |

---

## 四、运行期 Hook 与补漏协议（解决静态抓取盲区）

1. **查词优先级（在游戏进程内 O(1) 哈希查找，零卡顿）**
   1. **插值前完整原句精确命中**（优先，避免把 `[mc]`、`{i}` 拆碎）；
   2. 规范化换行符（`\n` ↔ `\\n`）与首尾空白后命中；
   3. （可选）按模板/正则匹配动态提示（如 `Relationship Points with {0}: {1} out of {2}`）。
2. **未命中自动捕获（Miss Logger）**
   - 仅当原文含有效英文字符、不在忽略表（文件名/路径/纯数字/引擎关键字）时，异步追加写入 `runtime_missed.json`；
   - **可选实时兜底**：开启“实时机翻兜底”后，Hook 通过本地 HTTP 把未命中句子发给后台服务，由快模型或 Google 翻译异步返回并热更新内存词库，同时标记为 `source="runtime_fallback"`，事后一键用大模型精翻替换。
3. **加密游戏自动降级**
   - 若 `extract()` 发现游戏无源码且未解包，自动切到“纯 Hook 捕获模式”：玩家边玩边捕获，或一键导出现有 Hook 捕获表批量翻译，保证软件始终可用。

---

## 五、LLM 翻译与质检闭环（已在 `HSTutor_Extract` 验证）

1. **角色人设与称谓卡**（`build_profiles.py`）：开翻前抽样每个角色 25 句台词，自动生成 `zh / style / relations`。
2. **上下文窗口翻译**（`translate_contexts.py`）：
   - 同场景内顺序翻译（前文带译文 + 后文 3 句只读预览），不同场景并行；
   - 高频短句（≥5 次且 ≤3 词）独立中性化，避免被单一语境带偏；
   - 强校验 Ren'Py/引擎占位符与标签；不合格/空返自动缩批纠错重试，仍失败则 Google 翻译兜底并记入 `google_fallback.json`。
3. **质检 → 定向修正闭环**（`qa_check.py` + `--retranslate` + `review_csv.py`）：
   - 自动检出残留英文、人名未统一、长度异常、占位符错误；
   - 可直接 `--retranslate qa_report.json` 自动回炉修正，或导出 UTF-8-SIG CSV 给 Excel 人工校对（按 `key_hash` 防误改原文键）。

---

## 六、推荐工程结构与里程碑

```text
my-game-translator/
├─ core/
│  ├─ ir.py              # 统一中间数据结构与校验器
│  ├─ cache.py           # 跨版本主词库（SQLite / JSON）
│  ├─ translator.py      # 上下文分批 + 缩批重试 + Google 兜底
│  ├─ profiler.py        # 角色人设/称谓卡自动生成
│  ├─ qa.py              # 质检 + CSV 校对导入/导出
│  └─ server.py          # 本地 FastAPI/HTTP 服务（供 UI 与运行期 Hook 调用）
├─ adapters/
│  ├─ base.py            # EngineAdapter 抽象基类
│  ├─ renpy/             # extract.py + 00_trans_loader.rpy（挂载器）
│  ├─ rpgmaker/          # mv_mz_extract.py + TransLoader.js
│  └─ unity/             # bepinex_bridge.py
└─ desktop/              # Tauri v2 (Rust 薄壳) + Vue 3 + TS 桌面前端
```

### 分阶段落地路线

| 阶段 | 目标 | 交付物 |
|---|---|---|
| **Phase 1（MVP，1~2 周）** | 打穿 **Ren'Py** 双轨闭环，彻底脱离 MTool | `RenPyAdapter` + `00_trans_loader.rpy`（整句匹配 + 运行期补漏）+ 命令行一键挂载/卸载 |
| **Phase 2（2~3 周）** | 上桌面端 UI + 扩展 **RPG Maker MV/MZ** | 拖入游戏识别、进度/费用面板、内置人设卡与校对表编辑、`RPGMakerAdapter` |
| **Phase 3（长期）** | 扩展 **Unity** + 实时兜底 + 词库分享 | BepInEx 桥接、本地实时补翻服务、一键导入/导出多格式（含 MTool 兼容） |

---

## 七、实战踩坑与核心工程经验（HSTutor 实测沉淀）

以下 5 条均为实测暴露出的关键问题与验证有效的解决方案，须作为新软件的**硬性设计规范**：

1. **挂载时机必须优先放在“变量插值之前”**
   - 实测 MTool（`renpy4`）与第三方旧加载器都在插值后截胡：`[mc]` 已被替换成玩家自定义名，导致带变量的整句 0 命中；即使按变量切碎拼接，中英语序不一致时仍会出现“你不会以为我会 罗伯特 那么轻易放弃吧”之类的生硬语序。
   - **规范**：Ren'Py 必须同时挂 `config.say_menu_text_filter`（插值前整句匹配，中文语序完全自由）+ `config.replace_text`（处理 UI、角色名与系统弹窗）；其他引擎同理，优先拦截未插值模板。
2. **严禁“短语子串遍历 + 单词正则盲替”**
   - 第三方旧加载器未命中时遍历十万条短语并做单词盲替，导致“能 I go 让 我的 卧室 现在吗?”“你是 当然。 你 want...”等鬼畜拼贴，同时引发严重渲染卡顿。
   - **规范**：运行期只做 O(1) 哈希精确查表 + 按 `\n` 拆行精确查表；未命中宁可干净保留原英文并写入 `runtime_missed.json`，绝不做模糊子串/单词盲替。
3. **每个引擎插件自带一份“引擎内置系统文案包”**
   - Ren'Py 的确认弹窗（返回主菜单、退出、覆盖/删除存档、快进确认等）写在引擎自带的 `renpy/common/00layout.rpy`，不在 `game/*.rpy` 中，跨游戏完全一致。
   - **规范**：各 `EngineAdapter` 内置一份精翻好的引擎公共 UI 词典，安装新游戏时自动合并，避免每次重复抓取和遗漏。
4. **运行期动态 `.format()` 通知用轻量正则模板兜底**
   - 如 `Relationship Points with {Name}: {0} out of {1}` 在运行期数字已展开，纯静态字典永远打不中。
   - **规范**：Hook 支持按游戏配置几条编译好的正则模板规则（O(1) 级开销），自动联动主词库里的角色中文名。
5. **若需兼容导出 MTool JSON，必须做“模板对齐”**
   - 导出给 MTool 时需传入其 `ManualTransFile.json`：保留首行 `MTool_Meta_DO_NOT_REMOVE` 元信息头，并对标签顺序一致的整句按 `[变量]`/`{标签}` 无损切分碎片键（过滤纯标点防误伤）；**但切出的短碎片绝不能反向塞进整句加载器**。
