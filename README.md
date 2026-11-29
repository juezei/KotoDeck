# NextTrans（v0.8.0）

双轨架构通用游戏翻译工具：**静态结构化抓取（高质量大模型上下文精翻） + 非侵入式运行期挂载（插值前整句匹配 + 自动捕获漏句）**。

- 已支持引擎：**Ren'Py**、**RPG Maker MV / MZ**、**TyranoScript**、**Unity（BepInEx / XUnity CustomTranslate）**
- 核心能力：多源语言（英/日/韩自动识别 + SakuraLLM 模板）、角色人设卡 + AI 自动术语抽取、三层字典规则（译前/禁翻/译后）、SQLite 词库与人工锁定防覆盖、独立补丁 ZIP / Ren'Py `tl/schinese` / `.ntpack` 译文包导入导出、存档备份与 WebDAV 云同步、图片/截屏 OCR。
- 前后端分离设计（Python 核心服务 + Token 鉴权 REST API + 响应式 Web UI），桌面端可双击 `启动NextTrans.bat` 或运行打包版 `NextTrans.exe` 启动。

## 快速启动

```powershell
copy .env.example .env   # 填入你的 OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL
python start_desktop.py  # 或直接双击 启动NextTrans.bat（自动打开桌面窗口）
```

## 测试与打包

```powershell
python -m unittest discover -s tests -v   # 运行回归测试
python build_exe.py                       # 打包绿色版 dist/NextTrans/NextTrans.exe + 发布 ZIP + SHA256SUMS.txt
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
