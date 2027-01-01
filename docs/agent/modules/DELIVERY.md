# 本地运行、构建与交付

[导航](../INDEX.md) · [操作命令](../../../AGENTS.md) · [隔离与五级验收](../../COLLABORATION.md) · [ADR-001、002、004、012](../../DECISIONS.md)

## 运行与隔离

- [run_server.py](../../../run_server.py) 在导入网关前处理 `--data-dir`。`KOTODECK_PROJECTS_DIR` 控制项目目录。[storage_paths.py](../../../core/storage_paths.py) 根据末级目录是否名为 `projects` 决定数据根。建议每次隔离使用 `<独立根>/projects`，配置、队列、存档、缓存和日志在独立根内分开。核实自定义存档目录，详见[目录偏差](../DRIFT.md#d02-隔离目录与存档格式)。
- 开发时分别启动 Python 与桌面端，默认后端 `127.0.0.1:8765`，开发服务器见 [Vite 配置](../../../desktop/vite.config.ts)。并行实例须同时隔离端口和数据根，[桌面 API](../../../desktop/src/api/client.ts) 的 `VITE_API_BASE` 要跟随后端。Release 由 [lib.rs](../../../desktop/src-tauri/src/lib.rs) 启动 Sidecar。[sidecar_startup.rs](../../../desktop/src-tauri/src/sidecar_startup.rs) 复核固定端口，[sidecar_lifecycle.rs](../../../desktop/src-tauri/src/sidecar_lifecycle.rs) 管理 Windows 子进程树。退出查 `RunEvent::Exit`。
- [主窗权限](../../../desktop/src-tauri/capabilities/default.json)与[伴随窗权限](../../../desktop/src-tauri/capabilities/overlay.json)分开。原生桥独立于 API 端口，故障查[运行期页](RUNTIME.md)。实机热键、托盘、Release 安装及升级按协作规范串行验收。

## 版本与依赖从哪里确认

| 要核对的事实 | 证据 |
|---|---|
| 项目版本与历史兼容 | [core/common.py](../../../core/common.py) 的 `APP_VERSION` 和 [bump_version.py](../../../scripts/bump_version.py) 指向的六处文件。区分本地提交、版本标签、CI 和实际 Release |
| Python 与工具 | [开发准则](../../../CLAUDE.md) 要求 Python 3.11+。工作流使用 Python 3.13、Node.js 22 与 Rust stable，固定 Python 依赖见 [requirements-dev.txt](../../../requirements-dev.txt) |
| 前端与原生壳 | [package.json](../../../desktop/package.json) 和 [Cargo.toml](../../../desktop/src-tauri/Cargo.toml) 声明依赖，实际解析版本查 [package-lock.json](../../../desktop/package-lock.json) 与 [Cargo.lock](../../../desktop/src-tauri/Cargo.lock)。Tauri v2、Vue 3、TypeScript、Pinia、Tailwind CSS v4 |

## 交付证据

1. [统一门禁](../../../scripts/check.ps1) 默认覆盖 Ruff、规模、架构、两份 JS Loader 语法、Python 编译与单测。`-Full` 增加 npm 安装、Vitest、Playwright、类型检查、Vite 构建和 `cargo check --locked`。`-SkipNpmCi` 只在本机已有依赖时使用。Rust 检查可用临时占位 Sidecar，不能据此判定实包可启动。
2. [CI](../../../.github/workflows/ci.yml) 在主分支推送、针对主分支的 PR 及手动运行时执行完整门禁。真实样本向导另有手动触发条件与专用 runner。[构建脚本](../../../build_exe.py) 先构建独立 [ue_blocks 工具](../../../scripts/ue_blocks/Cargo.toml)，随后由 PyInstaller `--onedir` 收集后端、工具与资源。它供 [Generic 适配器](../../../adapters/generic/unreal_archive.py) 使用，独立于 Tauri 壳。
3. [发布流程](../../../.github/workflows/release.yml) 生成真实 Sidecar 与 [NSIS 安装包](../../../desktop/src-tauri/tauri.conf.json)，用 [verify_release.py](../../../scripts/verify_release.py) 验证安装、升级、卸载与端口清理。手动选主分支生成 7 天预览产物。版本标签路径另生成 [latest.json](../../../scripts/release_manifest.py)、校验文件和 Release。[updater.py](../../../core/runtime/updater.py) 处理更新通道、检查与安装。远端操作需有本次授权。

**验证入口**　[构建布局](../../../tests/test_build_sidecar.py) · [版本一致性](../../../tests/test_build_versions.py) · [发布验收异常](../../../tests/test_release_verification.py) · [更新回退](../../../tests/test_updater_resilience.py)
