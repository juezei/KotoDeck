# COMPATIBILITY_MATRIX.md — KotoDeck 引擎与真实游戏兼容性矩阵（F13）

> 本文档维护各支持引擎与授权游戏副本的实测兼容性记录。
> 遵循 [docs/archive/PLAN_ENGINEERING_GOVERNANCE_F.md](archive/PLAN_ENGINEERING_GOVERNANCE_F.md) F13 规范：**授权真实游戏副本必须存放在仓库外**（不入 Git）；尚未在真实桌面与游戏窗口中完成验收的维度统一填写 **`待验证`**，严禁杜撰结果。

---

## 1. 维护与实测规范

1. **仓库外副本执行**：将授权游戏目录放在仓库外部（例如 `D:\Games\...`），使用沙盒校验脚本在不修改原始目录的前提下执行识别、提取、挂载与零残留卸载检查：
   ```powershell
   python scripts/compat_matrix.py --verify-game-dir "D:\Games\<GameFolder>" --expected-engine renpy
   ```
2. **人工局内实测补填**：
   - 运行期挂载后启动游戏，依次检查：**局内显示**（字体、换行、变量占位符、悬浮窗热键）、**存读档**（保存/读取/跨版本备份恢复）与**卸载还原**（`unmount` 后原目录无残留、游戏原生启动正常）。
   - 全部确认后更新下表对应行，填入实测日期（`YYYY-MM-DD`）、KotoDeck 版本与插件环境；未实测项保持 `待验证`。
3. **本地外部台账校验**：如需在本地维护包含私有游戏名的 JSON 台账（建议置于仓库外或 `.gitignore` 路径），可用以下命令校验字段合法性并生成 Markdown 表格：
   ```powershell
   python scripts/compat_matrix.py --matrix-json "<path_outside_repo>\compat_records.json" --render-md
   ```

---

## 2. 引擎与代表性样本兼容性总表

| 游戏 / 样本 | 引擎与版本 | 软件版本 | 插件 / 运行环境 | 实测日期 | 局内显示 | 存读档 | 卸载还原 | 备注 |
|---|---|---|---|---|---|---|---|---|
| 授权样本 #1（Ren'Py 8.x 视觉小说 / `.rpa`） | `renpy` (8.x / Python 3) | `0.10.0-beta.4` | `.rpa` 只读提取 + `00_nexttrans_loader.rpy` + 自动中文字体 | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（`RPA-3.0` 内 41 个 Pickle v5 `.rpyc` 提取 22,197 条去重原文，卸载后 SHA-256 零残留）；局内显示与存读档待实机补测 |
| 授权样本 #2（Ren'Py 7.x / `.rpa` 归档） | `renpy` (7.3.5 / Python 2.7) | `0.20.10` | `.rpa` 只读提取 + Python 2/3 双兼容 `00_nexttrans_loader.rpy` + AST 预检 | 2026-12-24 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（提取 4 个 `.rpyc` 共 64 条去重原文，含运行期 `nexttrans_missed.json` 卸载后 1,041 文件 SHA-256 零残留）；真机挂载启动无崩溃，完整局内显示与存读档待补测 |
| 授权样本 #3（RPG Maker MV） | `rpgmaker` (MV / NW.js) | `0.10.0-beta.5` | `NextTransLoader.js`（`www/js/plugins.js`） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（提取 1,283 条去重原文，13,832 文件卸载后 SHA-256 零残留）；`0.20.10` 另以第二份 MV 样本复测通过（176 条去重原文，卸载零残留）；局内显示与存读档待实机补测 |
| 授权样本 #4（RPG Maker MZ） | `rpgmaker` (MZ / NW.js) | `0.10.0-beta.4` | `NextTransLoader.js`（`js/plugins.js`） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（提取 38,542 条去重原文，3,258 文件卸载后 SHA-256 零残留）；局内显示与存读档待实机补测 |
| 授权样本 #5（TyranoScript Electron / Web） | `tyrano` (V5 / Electron) | `0.20.10` | `nexttrans_loader.js`（`resources/app/index.html` 注入） | 2026-12-24 | 待验证 | 待验证 | 通过 | 仓库外真实 V5 Electron 散文件副本通过 `compat_matrix.py` 沙盒验收（提取 192 条去重原文，挂载与卸载后 SHA-256 零残留）；局内显示与存读档待实机补测 |
| 授权样本 #6（Unity Mono + BepInEx 5） | `unity` (Mono / BepInEx 5.x) | `0.20.10` | `XUnity.AutoTranslator`（沙盒预置 `AutoTranslatorConfig.ini` 与捕获文本） | 2026-12-24 | 待验证 | 待验证 | 通过 | 仓库外真实 Unity Mono 副本沙盒通过（识别 `UnityPlayer.dll`、提取 3 条样本、生成 `NextTrans.txt` 并还原 `AutoTranslatorConfig.ini`，232 文件卸载后 SHA-256 零残留）；实机插件捕获、局内显示与存读档待补测 |
| 授权样本 #7（Unity IL2CPP + BepInEx 6） | `unity` (IL2CPP / `GameAssembly.dll`) | `0.10.0-beta.5` | `XUnity.AutoTranslator`（沙盒预置 `AutoTranslatorConfig.ini` 与捕获文本） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实 IL2CPP 副本沙盒通过（识别 `UnityPlayer.dll`、提取 3 条含标签/转义样本、生成 `NextTrans.txt` 并改写/还原 `AutoTranslatorConfig.ini`，卸载后 SHA-256 零残留）；实机插件捕获、局内显示与存读档待补测 |
| 授权样本 #8（未知引擎） | `generic` | `0.10.0-beta.3` | 通用管理与 OCR | 待验证 | 待验证 | 待验证 | 不适用 | 显式指定 `--expected-engine generic`，不提供专用挂载或 MTool 导出 |

专用引擎按已提取的对白与界面原文去重计数。零条原文、没有生成词典条目、卸载后文件新增、缺失或内容变化均视为检查失败。Unity 样本需先准备可供提取的捕获文本或词典。

### 2.1 扩展引擎只读识别与离线提取实测（不改原目录，不执行运行期挂载）

| 匿名样本 | 识别引擎 | 软件版本 | 实测日期 | 识别 / 提取实测结果 |
|---|---|---|---|---|
| 扩展样本 #1（RPG Maker MZ EVB 封包） | `rpgmaker` | `0.20.10` | 2026-12-24 | 凭 `js/rmmz_core.js` 准确识别为 `rpgmaker`（无明文 `data/System.json` 时返回 Enigma Virtual Box 封包中文引导，支持导入词典或局内 OCR） |
| 扩展样本 #2（RPG Maker VX / `.rgss2a`） | `rpgmaker_rgss` | `0.20.10` | 2026-12-24 | 只读解析 `Game.rgss2a` 提取 967 条去重原文（3 角色 / 813 场景 / 119 UI，0 失败） |
| 扩展样本 #3（Godot 3.4.2 / PCK v1） | `godot` | `0.20.10` | 2026-12-24 | 解析 PCK v1 共 35 项资源（8 项二进制编译资源），无明文对白时返回清晰中文 OCR 引导 |
| 扩展样本 #4（Godot 4.7.2 / PCK v4） | `godot` | `0.20.10` | 2026-12-24 | 解析 PCK v4 共 2,865 项资源（166 项二进制编译资源），无明文对白时返回清晰中文 OCR 引导 |
| 扩展样本 #5（Wolf RPG 加密 `.wolf`） | `wolf` | `0.20.10` | 2026-12-24 | 准确识别加密 `Data.wolf`，提示仅支持未加密 `Data/` 散文件提取或局内 OCR |
| 扩展样本 #6（吉里吉里内嵌 XP3） | `kirikiri` | `0.20.10` | 2026-12-24 | 扫盘探针准确识别内嵌 XP3 主程序并提示使用局内 OCR 伴随窗 |
| 扩展样本 #7（NScripter `0.txt` + `arc.nsa`） | `nscripter` | `0.20.10` | 2026-12-24 | 扫盘探针准确识别脚本文档与归档并提示使用局内 OCR 伴随窗 |
| D3 K1（吉里吉里内嵌 XP3，《True Remembrance》） | `kirikiri` | `0.20.16` | 2026-12-27 | 695 项，25/25 KS 严格 UTF-16LE 解码。5,262 个剧情文本位置、5,138 条去重原文、0 个文本选项。重提一致，EXE 散列一致。实机逐帧 OCR 待验证 |
| D3 K2（吉里吉里外置 XP3） | `kirikiri` | `0.20.16` | 2026-12-27 | 12 个包均遇非标准 File 索引，0 个脚本可读，提示具体原因并提供局内 OCR 入口 |
| D3 W1（Wolf 多语言散文件与分包） | `wolf` | `0.20.16` | 2026-12-27 | 扫描 400/32,308 个散文件，534 条 UI 文本均来自中文目录，0 个剧情场景，11 个分包未读。显示来源与截断原因 |
| D3 W2（Wolf 纯封包） | `wolf` | `0.20.16` | 2026-12-27 | 0 条原文，报告纯封包并提供 OCR 入口 |
| D3 W3（Wolf 3.739 官方示例） | `wolf` | `0.20.16` | 2026-12-27 | 5 个场景、285 个事件条目、394 条 UI 文本、666 条去重原文 |
| D3 K1 复核（《True Remembrance》，内嵌 XP3） | `kirikiri` | `0.20.17` | 2026-12-27 | 695 项、25/25 KS 严格解码、3,128 场景、5,381 个剧情文本位置、37 个字面按钮提示、5,418 总位置、5,157 条合并去重原文；K1 EXE SHA-256 复跑前后相同。100 个抽样位置精确率 100/100，100 个剧情窗口目标召回 100/100，37 个按钮提示复查 37/37。核验者为 AI，运行时和人工验收待做 |
| D3 K2 复查（《Sickly Days and Summer Traces》，外置 XP3） | `kirikiri` | `0.20.17` | 2026-12-27 | 12/12 包的第二段索引首个顶层块均为非标准 `Hxv4`，0 个可读脚本。整包跳过并提示 OCR |
| D3 W1 语言选择复测（Wolf 多语言散文件） | `wolf` | `0.20.17` | 2026-12-27 | 自动选日文得 538 条，手选英文得 549 条、中文 534 条。中文待付费 0，未读封包 11。隔离词库加入 10 条有效译文，日文增量待译从 538 降至 528 |
| D3 W2 复查（Wolf 纯封包） | `wolf` | `0.20.17` | 2026-12-27 | 1 个未读封包，0 条原文，提供 OCR 入口 |
| D3 W3 复查（Wolf 3.739 官方示例） | `wolf` | `0.20.17` | 2026-12-27 | 5 场景，244 处对白、41 个选项、415 条 UI、687 条去重原文 |

---

## 3. 历史基线说明

- 仓库内自动化回归测试（`tests/test_engine_matrix.py`）已覆盖 6 种引擎最小合成目录的识别、提取、JSON 导入、重复挂载与卸载哈希还原；真实商业/同人游戏窗口渲染、字体遮挡与游戏内原生存档读写受限于版权与桌面交互，统一通过本矩阵在仓库外副本逐步登记。
