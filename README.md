# <img src="assets/icon-256.png" alt="KotoDeck" width="36" align="top" /> KotoDeck

> KotoDeck（原 NextTrans） · 面向 Galgame、视觉小说及 DLsite 本地游戏的**桌面游戏启动器 + 译文包管理 + 双轨智能翻译工作台**。当前版本与验证记录见 [PROGRESS.md](PROGRESS.md)。

采用 **Tauri v2（Rust 原生薄壳 + WinRT OCR / Win32 截屏热路径） + Vue 3 / TypeScript / Tailwind CSS + Python 3.11+ 本地纯 API 后端** 三端协同架构。所有游戏挂载均采用非侵入式 Loader / 词典方案，**不覆写游戏原始资源，卸载零残留还原**；历史 `projects/` 目录、SQLite 词库与 `.ntpack` 完全兼容。

---

## 支持的引擎与范围

| 引擎 / 模式 | 能力范围 | 说明 |
|---|---|---|
| **Ren'Py** | 文本提取、翻译、非侵入式 Loader 挂载与卸载、图片 OCR | 支持 `.rpyc` / `.rpa`（含 Pickle v5）与 Ren'Py 7 (Py2) / 8 (Py3) 双兼容挂载 |
| **RPG Maker MV / MZ** | 文本提取、翻译、JS 插件非侵入式挂载与卸载 | 兼容 `www/`（MV）、根目录 / `game/`（MZ）及 EVB 封包识别 |
| **TyranoScript** | 文本提取、翻译、JS Loader 挂载与卸载 | 需可访问散文件脚本与入口 `index.html` |
| **Unity** | 文本提取、翻译、生成 XUnity 译文/端点配置 | 兼容 BepInEx 与独立 `AutoTranslator`（ReiPatcher）布局 |
| **RPG Maker XP/VX/Ace (RGSS) · Godot · Wolf RPG** | 离线文本提取、词库桥接 / MTool 导出、局内 OCR | 专注只读解析（`.rgss*` / PCK v1–v4 / 未加密 `.dat/.mps`），暂不执行运行期挂载 |
| **吉里吉里 (Kirikiri/KAG)** | 实验性离线文本提取、词库桥接 / MTool 导出、局内 OCR | 支持散件 KAG 和标准内嵌或外置 XP3 中的 KAG，真实正例为《True Remembrance》。支持诊断并跳过不可读资源 |
| **NScripter** | 自动扫盘识别、启动器、存档备份、局内 OCR | 已接入扫盘探针 |
| **Generic（通用模式）** | 游戏入库、通用只读文本扫描、手动切换/重识引擎、存档备份、局内 OCR | 适用于无专用适配器的任意本地游戏，不执行脚本挂载 |

> 注：MTool 词典兼容范围为常见扁平字符串映射 `ManualTransFile.json`（含 UTF-8 BOM 及单/双层 zlib 压缩字典），通过“导入词库 → 引擎适配器生成挂载文件”工作，不代表覆盖 MTool 的全部扩展规则或游戏范围。

---

## 核心功能

### 1. 游戏库、多版本管理与元数据刮削
- **扫盘入库与多版本归并**：四层作品身份识别（精确目录 / RJ 号 / 引擎内部硬指纹 + 底层二进制 `UnityFS LZ4 bundleVersion` 与 `PE COFF` / 剧情内容指纹 / 本地名称库），同一作品的不同版本自动归入同一张卡片并共享词库，支持按版本独立启动与游戏更新五类差异继承预览。
- **五源智能刮削与公认中文译名（Steam 简中 / DLsite / Bangumi / VNDB / itch.io + AI 联网搜索）**：补全中文名与高清封面，严格校验续作/FD/重制版防错配，支持 4 种名称显示偏好与整批撤销。官方译名、社区公认译名与机器拟译的分档、证据和确认规则继续有效。
- **有 / 无中文与统一工作台**：中文状态只分「有中文 / 无中文」，官方、人工精翻、MTool 等来源仅作标签，不决定功能入口或处理权限。全部游戏始终开放工作台；有中文默认对照查漏，也可选择全量处理，无中文按原文提取与翻译。
- **UI v2 无边框顶栏一体化与智能整理**：`48px` 无边框融合标题栏（取消左侧边栏，最大化封面墙与双语校对视野）、内置深曜石/暖墨炭/暖纸白三套语义主题、`Ctrl+K` 全局命令面板、`Ctrl+Shift+H` 封面隐私防窥模糊、右侧状态感知快启抽屉、智能合集、原版启动（退出自动恢复挂载）及 6 项只读健康体检与脱敏诊断导出。

### 2. 使用已有翻译（零 API Key 离线可用）
- **安全匹配预览与导入**：支持拖放或选择 `ManualTransFile.json` / `.ntpack`，导入前只读展示命中率、覆盖率、冲突与锁定保护统计，导入前自动生成快照，支持原子回滚。
- **MTool 合并与双向转化**：已有 MTool 词典合并进统一词库后，与其他来源译文采用同一套匹配、校对和锁定规则；支持 MTool 与 KotoDeck 词库双向导入导出，来源标签不形成独立处理分支。
- **多套译文包管理**：单游戏可保存与切换多套精修包或自翻快照，切换时彻底清理旧包独有译文，同时完整保留用户人工锁定修改与 OCR 词条；离线模式运行期零模型请求。

### 3. 自主翻译与质量体系
- **保留习惯人名重译全文**：从旧 JSON 提取译名候选与冲突，全名/简称/昵称/敬称独立锁定并跨版本沿用；默认不沿用旧文风按原文重译，译后自动一致性检出与定向重试。
- **质量控制与上下文增强**：6 套风格预设、角色语气/自称/口癖注入、章节摘要生成与上下文注入、多模型按角色分工（剧情/UI/摘要/校对）、独立校对管线与控制符严格校验。
- **预算、队列与历史记忆**：按模型计价与实际用量账本、预算上限暂停、限流指数退避、持久化可续传队列、仅重试失败项；支持项目/系列/全局三层翻译记忆与版本历史对比撤销。
- **独立参考集抓取率**：以独立读取的原文建立分母，再与后端提取结果对照；v0.20.42 固定输入中 74 份可计分样本的加权抓取率为 **97.62%**，仅适用于列明资源。5 款受保护样本标记待核，另有 Mad Father 原文分母待核，均不按成功计分。逐款范围和结果见 [全库抓取率 CSV](测试/官中对照试验/12-v0.20.42-全库抓取率.csv) 与 [JSON](测试/官中对照试验/12-v0.20.42-全库抓取率.json)。

### 4. 存档安全管理与局内连续 OCR
- **可回滚存档恢复**：存档时间线展示与 WebDAV 云同步；恢复前校验压缩包 CRC、磁盘空间与文件占用，支持合并与显式确认的完整替换（防止大小写误删），中途失败自动回滚并保留安全备份。
- **悬浮窗连续 OCR**：按游戏记忆多个识别区域、无弹窗连续识别、dHash 稳定帧过滤打字机动画、项目词库/缓存优先、窗口失焦自动暂停、双语历史搜索与局内校对回写。

---

## 安装与使用

### 直接安装（Windows 64 位）
前往 [GitHub Releases](https://github.com/juezei/KotoDeck/releases) 下载最新的 `KotoDeck_*_x64-setup.exe` 安装包运行即可。原地覆盖升级与卸载均会保留 `projects/` 中的用户词库与项目数据。

### 本地开发运行

环境要求：Python 3.11+、Node.js 22+、Rust stable（带 Windows MSVC Build Tools）。

```powershell
# 1. 安装 Python 开发依赖
python -m pip install -r requirements-dev.txt

# 2. 启动本地 Python API 后端（默认 127.0.0.1:8765）
python run_server.py --port 8765

# 3. 另开终端启动 Tauri 2 桌面端开发模式
cd desktop
npm ci
npm run tauri dev
```

> 可选：复制 `.env.example` 为 `.env` 预设默认模型配置，也可以直接在桌面端「设置」页面配置。

---

## 验证、打包与 CLI

### 统一检查入口（本地 & CI 共用）
```powershell
# 默认检查（Ruff 关键错误 + 文件规模 + 架构边界 + JS 语法 + Python 编译 + 全量 Python 单测）
.\scripts\check.ps1

# 完整检查（追加前端 Vitest + Playwright E2E + vue-tsc/vite 构建 + Rust cargo check）
.\scripts\check.ps1 -Full

# 已有 desktop/node_modules 时快速跑完整检查
.\scripts\check.ps1 -Full -SkipNpmCi
```

### 本地打包（Windows）
```powershell
python build_exe.py --sidecar-only   # 打包 Python 后端 Sidecar 至 desktop/src-tauri/binaries/
cd desktop
npm run tauri build                  # 构建 Tauri v2 NSIS 安装包
```

### 远端打包与发布（GitHub Actions）
仓库采用「三轨分流」CI/CD（`ci.yml` 仅跑测试检查，`release.yml` 负责 Windows 64 位 Sidecar + NSIS 构建与升级验收）：
- **内部预览包（不影响正式用户）**：在 GitHub Actions 手动运行 `Release KotoDeck` 或执行 `gh workflow run release.yml --ref main`，通过验收后自动上传含 `.exe` 与 `.sha256` 的 7 天预览 Artifact。
- **预发布 / 正式发版**：使用 `python scripts/bump_version.py <version>`（如 `0.20.9-beta.1` 进 Beta 通道、`0.20.9` 进 Stable 通道）同步 6 处版本号，提交并推送 `v*.*.*` Tag（`git tag v<version> && git push origin main v<version>`）自动发布带 `.exe`、`.sha256` 与 `latest.json` 的 GitHub Release。

### 命令行工具（CLI）
```powershell
python cli.py detect "D:\你的游戏目录"
python cli.py extract "D:\你的游戏目录"
python cli.py profiles "D:\你的游戏目录"
python cli.py translate "D:\你的游戏目录"
python cli.py mount "D:\你的游戏目录"      # 非侵入式挂载
python cli.py unmount "D:\你的游戏目录"    # 零残留卸载还原
python cli.py qa "D:\你的游戏目录"
python cli.py export-mtool "D:\你的游戏目录" --template "ManualTransFile.json"
```

---

## 文档导航

- [AGENTS.md](AGENTS.md) — 仓库总导航入口与模块边界约束
- [CLAUDE.md](CLAUDE.md) — 开发规范与核心红线
- [PROGRESS.md](PROGRESS.md) — 当前迭代进度、里程碑与发布记录
- [docs/README.md](docs/README.md) — 完整文档体系索引（含现行规范、交互原型与 `docs/archive/` 历史归档）
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 系统分层架构与源码定位
- [docs/UI_DESIGN.md](docs/UI_DESIGN.md) — 桌面端 UI v2 界面架构与三套语义主题契约
- [docs/DATA_MODEL.md](docs/DATA_MODEL.md) — 存储格式、数据归属与迁移规范
- [docs/COMPATIBILITY_MATRIX.md](docs/COMPATIBILITY_MATRIX.md) — 引擎兼容性矩阵与沙盒验收标准
