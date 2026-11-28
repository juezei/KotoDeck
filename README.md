# NextTrans（Phase 2）

双轨架构通用游戏翻译工具：**静态结构化抓取（高质量大模型上下文精翻） + 非侵入式运行期挂载（插值前整句匹配 + 自动捕获漏句）**。

- 已支持引擎：**Ren'Py**、**RPG Maker MV / MZ**
- 前后端分离设计（Python 核心服务 + REST API + 响应式 Web UI），桌面端可双击 `启动NextTrans.bat` 以独立应用窗口启动，后续安卓端可直接复用同一套前端与 API。

## 快速启动

```powershell
cd D:\MTool\NextTrans
copy .env.example .env   # 填入你的 OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL
python start_desktop.py  # 或直接双击 启动NextTrans.bat（自动打开桌面窗口）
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
