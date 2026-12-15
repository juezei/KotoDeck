# PROGRESS.md — KotoDeck 演进路线与开发存档点

> 给自己和 AI 看的项目进度总控表。每次新开对话先读 `CLAUDE.md` 和本文件，按勾选顺序推进，做完一项勾一项。

---

## 当前状态（每次迭代覆盖更新此区）

- **当前基线版本**：`v0.9.5`（准备打 `v0.9.5-legacy` 标签后直接推倒旧前端）
- **当前阶段**：Phase 0 — 工程文档与 v2.0 演进规划落盘
- **目标架构**：`Python 纯 API 后端 (core/ + adapters/ + server/)` + `Vue 3 + TS + Tailwind CSS` + `Tauri 2 (Rust 薄壳)`
- **回归测试命令**：`python -m unittest discover -s tests -v`
- **当前已知约束 / 坑点**：
  - 删除 `web/` 前务必先打 Git Tag `v0.9.5-legacy`，方便后续查阅旧版接口入参/交互细节。
  - `server/app.py` 已达 50KB，严禁继续直接堆砌大段代码；已自带 `GET /api/ping`、CORS 跨域头与 `X-NT-Token` 校验，端口默认 `127.0.0.1:8765`。
  - Tauri 2 严禁混用 v1 的 `allowlist`；Sidecar 退出时必须主动 `kill` 子进程防僵尸端口占用。

---

## 总任务清单（按阶段垂直切片推进）

### Phase 0：文档体系与开发护栏（当前阶段）
- [x] 确立 v2.0 目标技术栈（Python 纯后端 + Vue 3 + Tauri 2，直接推倒旧前端）
- [x] 建立根目录 `CLAUDE.md`（AI 开发规范与红线）
- [x] 建立根目录 `PROGRESS.md`（本文件：路线图与迭代存档）
- [x] 建立 `docs/DECISIONS.md`（架构决策记录 ADR）
- [x] 建立 `docs/UI_DESIGN.md`（桌面端界面布局与交互蓝图）
- [x] 为当前代码打上 Git Tag `v0.9.5-legacy` 留档
- [x] 更新 `BLUEPRINT.md` 中桌面端章节，与 Tauri 2 + Vue 3 架构对齐
- [ ] 准备独立测试沙盒目录（不入 Git），放入最小 RPG Maker 与 Unity 测试样本

### Phase 1：清理旧前端 & Python 后端纯 API 化瘦身
- [ ] 移除旧版前端与启动壳：`web/`（仅保留 `icon.ico` / `favicon.svg` 供新端复用）、`start_desktop.py`、`启动NextTrans.bat`
- [ ] 清理 `server/app.py` 中的静态网页文件托管逻辑，使其成为纯本地 HTTP API 服务
- [ ] 新增根目录 `run_server.py` 纯无界面后端入口（支持 `--host` / `--port` 参数，供开发联调与 Sidecar 打包）
- [ ] 拆分 `server/app.py`（50KB → 目标 <15KB），参照已有的 `routes_ocr.py` / `routes_saves.py` / `routes_runtime.py`，抽离：
  - [ ] `server/routes_projects.py`（项目管理、扫盘、指纹识别、版本升级）
  - [ ] `server/routes_translate.py`（提取、翻译、重翻、质检、导出/挂载）
  - [ ] `server/routes_llm.py`（LLM 预设、本地模型探测、连通性测试、设置）
  - [ ] `server/routes_system.py`（健康检查、文件/目录选择、更新检查、运行中游戏）
- [ ] 为统一异步任务进度接入 SSE（Server-Sent Events）推送
- [ ] 清理或适配 `tests/` 中依赖旧版静态路由的用例，跑通全量 `python -m unittest discover -s tests -v`

### Phase 2：`desktop/`（Tauri 2 + Vue 3）脚手架与最小联调闭环
- [ ] 在根目录初始化 `desktop/`（Tauri v2 + Vue 3 + TypeScript + Vite + Tailwind CSS + Pinia）
- [ ] 配置 `desktop/src-tauri/capabilities/default.json`（v2 权限：`dialog`、`shell`、后续加 `global-shortcut`）
- [ ] 编写 `desktop/src-tauri/src/lib.rs`：Debug 模式直连本地手动启动的后端，Release 模式自动拉起 Sidecar 并在 `RunEvent::Exit` 清理进程
- [ ] 封装前端 `desktop/src/api/client.ts`（统一基址、`X-NT-Token`、错误拦截、启动轮询 `/api/ping`）
- [ ] 跑通联调验证：Tauri 2 窗口成功拉取 `/api/projects` 并渲染游戏列表

### Phase 3：全新 Vue 3 桌面界面构建（严格遵循 `docs/UI_DESIGN.md`）
- [ ] **全局框架**：左侧 4 入口导航（游戏库 / 任务中心 / 存档中心 / 设置）、浅/深色切换、底部状态栏、Pinia Store、`shadcn-vue` 基础配置
- [ ] **页面 1：游戏库** — 封面网格墙、搜索与引擎筛选、添加/扫盘入库、悬停启动与游玩时长显示
- [ ] **页面 2：游戏工作台** — 顶部总控栏 + 5 个平铺 Tab 子组件：
  - [ ] 翻译流水线：4 步横排卡片（识别 → 提取 → 翻译 → 挂载）+ 一键全自动与实时日志
  - [ ] 词典校对：虚拟滚动三列表格、双击编辑、控制符高亮、人工锁定与定向重翻
  - [ ] 人设与术语：左右双栏（角色人设卡 / 条件词典与术语表）
  - [ ] 图片 OCR：左侧缩略图列表 + 右侧预览与识别结果回填
  - [ ] 导出工具：2×2 功能卡片（独立补丁 ZIP、Ren'Py `tl/schinese`、`.ntpack`、MTool JSON）
- [ ] **页面 3：任务中心** — 运行中任务进度/取消 + 历史失败原因展开
- [ ] **页面 4：存档中心** — 左右分栏游戏列表 + 存档探测、本地快照还原/删除、WebDAV 云同步
- [ ] **页面 5：设置（合并原双设置页）** — 3 个横排 Tab（大模型配置 / 界面与快捷键 / 通用与更新）

### Phase 4：桌面原生体验增强与架构长远治理
- [ ] 在 Rust 侧补齐系统托盘（Tray）与全局快捷键（截屏 OCR 热键、老板键一键隐藏）
- [ ] 评估并落地 `core/` 按业务域拆分子包（`translation/`、`ocr/`、`library/`、`runtime/`）
- [ ] 整理 `tests/` 目录：历史版本回归测试归档至 `tests/regression/`，新增测试按模块命名
- [ ] 改造打包脚本与 `.github/workflows/release.yml`：PyInstaller 产出后端 Sidecar + Tauri 2 打包安装包/绿色版

### 远期功能增强池（Backlog，主架构稳固后再挑着做）
- [ ] 多源元数据刮削增强（DLsite RJ 号 / VNDB / Bangumi / SteamGridDB 封面补全）
- [ ] 游玩时长数据看板（总时长排行、年度游玩热力图）
- [ ] 更多引擎适配器扩展（如 Wolf RPG、吉里吉里）
- [ ] CI 流程增加静态检查（Python `ruff` + 前端 `vue-tsc`）

---

## 迭代日志（按时间倒序，每次开发完追加）

### [2026-12-15] 落盘 v2.0 四件套工程文档与 UI 蓝图
- **做了什么**：在本地仓库写入 `CLAUDE.md`、`PROGRESS.md`、`docs/DECISIONS.md` 与 `docs/UI_DESIGN.md`，确立 Python 纯后端 + Vue 3 + Tauri 2 演进路线与简洁四入口 UI 布局。
- **核心改动文件**：`CLAUDE.md`、`PROGRESS.md`、`docs/DECISIONS.md`、`docs/UI_DESIGN.md`。
- **下一步**：确认工作区现有 3 个未提交改动，打 `v0.9.5-legacy` 标签留档，随后进入 Phase 1（移除旧前端、新增 `run_server.py` 并拆分 `server/app.py`）。
