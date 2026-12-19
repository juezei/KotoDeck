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
| 授权样本 #2（Ren'Py 7.x / `.rpa` 归档） | `renpy` (7.x / Python 2) | `0.10.0-beta.3` | `.rpa` 只读提取 + `00_nexttrans_loader.rpy` | 待验证 | 待验证 | 待验证 | 待验证 | 重点核查 `.rpa` 加密/旧版 pickle 兼容与字体回退 |
| 授权样本 #3（RPG Maker MV） | `rpgmaker` (MV / NW.js) | `0.10.0-beta.5` | `NextTransLoader.js`（`www/js/plugins.js`） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（提取 1,283 条去重原文，13,832 文件卸载后 SHA-256 零残留）；局内显示与存读档待实机补测 |
| 授权样本 #4（RPG Maker MZ） | `rpgmaker` (MZ / NW.js) | `0.10.0-beta.4` | `NextTransLoader.js`（`js/plugins.js`） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实副本沙盒通过（提取 38,542 条去重原文，3,258 文件卸载后 SHA-256 零残留）；局内显示与存读档待实机补测 |
| 授权样本 #5（TyranoScript Electron / Web） | `tyrano` (V5 / Electron) | `0.10.0-beta.3` | `nexttrans_loader.js`（`index.html` 注入） | 待验证 | 待验证 | 待验证 | 待验证 | 重点核查 `resources/app` 目录识别与多分支脚本还原 |
| 授权样本 #6（Unity Mono + BepInEx 5） | `unity` (Mono / BepInEx 5.x) | `0.10.0-beta.3` | `XUnity.AutoTranslator`（CustomTranslate 端点） | 待验证 | 待验证 | 待验证 | 待验证 | 重点核查单游戏 `runtime_token` 鉴权与 `AutoTranslator` 配置文件还原 |
| 授权样本 #7（Unity IL2CPP + BepInEx 6） | `unity` (IL2CPP / `GameAssembly.dll`) | `0.10.0-beta.5` | `XUnity.AutoTranslator`（沙盒预置 `AutoTranslatorConfig.ini` 与捕获文本） | 2026-12-17 | 待验证 | 待验证 | 通过 | 仓库外真实 IL2CPP 副本沙盒通过（识别 `UnityPlayer.dll`、提取 3 条含标签/转义样本、生成 `NextTrans.txt` 并改写/还原 `AutoTranslatorConfig.ini`，卸载后 SHA-256 零残留）；实机插件捕获、局内显示与存读档待补测 |
| 授权样本 #8（未知引擎） | `generic` | `0.10.0-beta.3` | 通用管理与 OCR | 待验证 | 待验证 | 待验证 | 不适用 | 显式指定 `--expected-engine generic`，不提供专用挂载或 MTool 导出 |

专用引擎按已提取的对白与界面原文去重计数。零条原文、没有生成词典条目、卸载后文件新增、缺失或内容变化均视为检查失败。Unity 样本需先准备可供提取的捕获文本或词典。

---

## 3. 历史基线说明

- 仓库内自动化回归测试（`tests/test_engine_matrix.py`）已覆盖 6 种引擎最小合成目录的识别、提取、JSON 导入、重复挂载与卸载哈希还原；真实商业/同人游戏窗口渲染、字体遮挡与游戏内原生存档读写受限于版权与桌面交互，统一通过本矩阵在仓库外副本逐步登记。
