# KotoDeck（v0.9.5，原 NextTrans）

面向 Galgame、视觉小说与文字类游戏的**本地游戏启动器 + 双轨智能翻译管理器**：集游戏库、批量扫盘、跨版本三层身份识别（引擎硬指纹 + 剧情内容指纹）、进程游玩时长统计、统一任务中心、双轨上下文精翻、非侵入式运行期挂载、存档云同步与 OCR 于一体。

- 已支持引擎：**Ren'Py**、**RPG Maker MV / MZ**、**TyranoScript**、**Unity（BepInEx / XUnity CustomTranslate）**
- 核心能力：三层游戏身份识别与一键跨版本升级继承、批量扫盘入库、进程与游玩时长监控、上下文双层 SQLite 缓存（同句异译 + 人工锁定）、条件词典（角色/场景/前后文）、多轮连续剧情会话、防风控双通道 + 失败根因分类与 XML 兜底、Runtime Singleflight 去重/熔断/数字模板、独立补丁 ZIP / Ren'Py `tl/schinese` / `.ntpack` 译文包、存档快照与 WebDAV 云同步、图片/截屏 OCR。
- 桌面端可运行打包版 `KotoDeck.exe` 或 `python start_desktop.py` 启动（所有内部目录、旧词库及 `.ntpack` 完全兼容原 NextTrans）。

## 快速启动

```powershell
copy .env.example .env   # 填入你的 OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL
python start_desktop.py  # 或直接双击 启动NextTrans.bat（自动打开桌面窗口）
```

## 测试与打包

```powershell
python -m unittest discover -s tests -v   # 运行回归测试
python build_exe.py                       # 打包绿色版 dist/KotoDeck/KotoDeck.exe + 发布 ZIP + SHA256SUMS.txt
```

```powershell
python cli.py detect "D:\你的游戏目录"
python cli.py extract "D:\你的游戏目录"
python cli.py profiles "D:\你的游戏目录"
python cli.py translate "D:\你的游戏目录"
python cli.py mount "D:\你的游戏目录"      # 一键放入 00_nexttrans_loader.rpy + nexttrans_dict.zlib
python cli.py unmount "D:\你的游戏目录"    # 一键卸载，零残留还原
python cli.py qa "D:\你的游戏目录"
python cli.py export-mtool "D:\你的游戏目录" --template "ManualTransFile.json"
```
