# CLAUDE.md — KotoDeck 开发规范与 AI 协作宪法

> 本文档是 KotoDeck 的最高开发准则。每次新开 AI 会话进行开发前，必须先通读 [AGENTS.md](AGENTS.md)、本文件与 [PROGRESS.md](PROGRESS.md)。
>
> **读取范围补充（2027-01-01）**　上句中 `PROGRESS.md` 的默认必读范围为「当前状态」「待推进任务池」和本任务相关记录。按 [Agent 导航](docs/agent/INDEX.md) 和 [当前状态](docs/agent/CURRENT.md) 定位，历史日志和归档按需检索。本文件与 `AGENTS.md` 仍须通读。

---

## 1. 项目定位与现有基线

- **项目名称**：KotoDeck（原 NextTrans，仓库 `juezei/KotoDeck`）；当前基线版本、阶段与验证结果统一见 [PROGRESS.md](PROGRESS.md)，此处不重复维护版本号。
- **核心定位**：面向 Galgame、视觉小说及 DLsite 本地游戏的**桌面游戏启动器 + 多套译文包管理 + 双轨智能翻译工作台**（静态结构化提取 + 运行期非侵入式挂载）。
- **已支持引擎**：
  - **完整提取 + 非侵入式挂载**：Ren'Py（Py2/3 双兼容）、RPG Maker MV / MZ（含 EVB 封包识别）、TyranoScript、Unity（BepInEx / XUnity AutoTranslator）；
  - **离线提取 / 扫盘识别 + 局内 OCR**：RPG Maker XP / VX / VX Ace（RGSS）、Godot（PCK v1–v4）、Wolf RPG（未加密散文件）、吉里吉里（Kirikiri / KAG）、NScripter、Generic（通用入库 / 通用文本扫描 / 存档备份 / 局内连续 OCR）。

---

## 2. 技术栈与严格版本红线

### 2.1 Python 本地核心后端（`core/`、`adapters/`、`server/`）
- **保留现有架构**：Python 3.11+、标准库 `ThreadingHTTPServer` + SQLite，默认监听 `127.0.0.1:8765`，健康检查接口 `GET /api/ping`，鉴权请求头 `X-NT-Token`。
- **纯 API 化**：`server/` 只负责提供本地 HTTP / SSE 接口，不托管任何前端静态网页。
- **禁止破坏兼容性**：严禁重写或破坏 `adapters/` 现有引擎适配器，必须持续兼容历史 `projects/` 目录结构、SQLite 词库以及 `.ntpack` / `ManualTransFile.json` 格式。
- **模块化边界**：`server/app.py`（纯鉴权与 HTTP 网关）+ `server/route_registry.py`（路由懒加载与分发链），业务路由独立位于 `server/routes_*.py`；`core/` 按 `translation/`、`ocr/`、`library/`、`runtime/` 四子包归类并在根目录保留 `sys.modules` 兼容薄壳，禁止往 `server/app.py` 堆积业务逻辑。

### 2.2 新一代桌面端（`desktop/`）
- **技术栈**：**严格使用 Tauri v2** + Rust + Vue 3（`<script setup lang="ts">`）+ TypeScript + Tailwind CSS + Pinia。
- **Tauri v2 强约束**：
  - 所有系统能力必须通过 Tauri v2 官方插件调用（`@tauri-apps/plugin-shell`、`@tauri-apps/plugin-dialog`、`@tauri-apps/plugin-global-shortcut` 等）。
  - 所有权限必须显式声明在 `desktop/src-tauri/capabilities/` 下的 JSON 文件中。
  - **严禁使用任何 Tauri v1 语法**（如 `allowlist` 配置或旧版 `@tauri-apps/api/shell` 导入路径）。
- **Rust 职责红线**：
  - `desktop/src-tauri` **仅负责**：桌面窗口管理、系统托盘、全局快捷键（截屏 OCR `Alt+Q`）、Sidecar 进程启停与退出清理，以及系统级原生热路径（进程内 WinRT 离线 OCR、Win32 GDI 截屏与原生框选遮罩，经随机令牌回环桥接供后端调用，见 `ADR-012`）。
  - **禁止在 Rust 中编写**：网页爬虫、游戏解包、LLM 调用或翻译业务逻辑。
- **UI 布局蓝图**：所有页面菜单结构、交互与视觉细节必须严格遵循 `docs/UI_DESIGN.md`，禁止自行改动布局骨架或添加花哨装饰。

---

## 3. 核心业务红线

1. **严禁破坏游戏本体**：任何提取、翻译、挂载操作均不得直接覆写或破坏游戏核心原文件；挂载必须走非侵入式 Loader / 字典方案，并保证 `unmount` 零残留还原。
2. **控制符绝对保护**：所有进入 LLM 的文本必须经过 `core/common.py` 中 `ENGINE_TOKEN_RES` 与 `validate` 校验，确保各引擎占位符（如 `[mc]`、`\N[1]`、`{i}`、富文本标签）数量与类型完整无损。
3. **单端桌面架构**：旧版 `web/` 原生 JS 前端已在 `v0.9.5-legacy` 标签归档移除，全量功能仅在 `desktop/`（Tauri v2 + Vue 3）维护，不再引入第二套 Web 前端。
4. **Sidecar 进程防僵尸**：Tauri 2 在 Release 模式下托管 Python Sidecar 时，必须在窗口退出事件（`RunEvent::Exit`）中显式终止子进程，避免残留进程占用 8765 端口。

---

## 4. 代码防腐烂与开发纪律

- **单文件体积熔断**：任何新写或重构的 `.py` / `.ts` / `.vue` / `.rs` 文件，超过 **400~500 行** 时必须先拆分模块，严禁制造新的巨型单文件（参考历史教训：旧版 `web/app.js` 110KB、`server/app.py` 50KB）。
- **重构与新功能隔离**：拆分文件/重构代码与新增业务功能**不得在同一个会话或同一个 Commit 中混合进行**。
- **单任务会话原则**：每个 AI 会话只聚焦 `PROGRESS.md` 中的 1 个具体勾选项；完成后立即提交 Git，再开新会话做下一项。
- **提交前必跑统一回归检查**：凡修改代码，提交前必须执行 `.\scripts\check.ps1`（涉及 `desktop/` 前端或 Rust 改动时必须执行 `.\scripts\check.ps1 -Full` 或 `-Full -SkipNpmCi`），确保 Ruff、文件规模、架构边界、Python 单测、Vitest、Playwright、Vue 构建与 Cargo 检查全部通过。
- **测试文件命名规范**：新增测试统一按模块归档（如 `tests/test_adapter_unity.py`、`tests/test_routes_projects.py`），不再新增按版本号命名的混合测试文件。

---

## 5. 进度同步规则（每次任务结束必做）

每次完成一个功能切片、重构步骤或修复关键 Bug 后，必须同步更新根目录的 `PROGRESS.md`：
1. 勾选已完成项，更新顶部的“当前阶段”与“已知坑点”。
2. 在底部的“迭代日志”顶部追加本次记录（控制在 5 行以内：日期、做了什么、核心改动文件、下一步）。
