# KotoDeck v0.20.10 全面测试报告（2026-12-23）

## 虚拟机
- Python 310 项 0 败（skipped 4），Vitest 61/61
- 吉里吉里/NScripter 已识别，中文说明明确
- Nothing 判 rpgmaker（VM），Christmas/Godot 0 句原因细化

## 真机 v0.20.10（库重扫 57 款）
- 56/57 ✅ 扫到，标注暂不支持提取可用 OCR
- 60 ✅ Christmas/Sky 不再归并
- 61 ✅ 中文名不再错成父目录
- 58 ✅ Butterfly 挂载启动不崩
- 62 ❌ Nothing 真机仍 generic（VM 已对，真机扫盘路径不一致）
  - **修复记录** `[已修复 · 2026-12-24]`（修复提交 `e5fbae4`，随 `v0.20.11` 发布）：
    - **改动文件**：`adapters/rpgmaker/adapter.py`、`tests/test_adapter_generic_and_redetect.py`
    - **怎么改的**：`resolve_rm_dirs()` 与 `detect()` 在缺失明文 `data/System.json` 时，只要检测到核心脚本（`js/rmmz_core.js`、`js/rpg_core.js`、`js/rmmz_managers.js`、`js/rpg_managers.js` 任一）即准确识别为 `rpgmaker`；`extract()` 缺失明文 `data/System.json` 时尽力提取 `js/plugins.js` 并返回 Enigma Virtual Box 封包中文引导（建议导入现成词典挂载或使用局内 OCR）。
    - **怎么验证的**：单测 `tests/test_adapter_generic_and_redetect.py` 回归通过；真机目录实测 `D:\download\KotoDeck测试\rpgmz-nothing\NothingWINDOWS` 调用 `detect_adapter()` 返回 `rpgmaker`，只读 `extract()` 返回中文 EVB 封包引导说明。
- 59 ❌ Sky 仍启动失败无窗口，UI 无报错，日志有 rc=1 未透传
  - **修复记录** `[部分修复 · 2026-12-24]`（修复提交 `e5fbae4`，随 `v0.20.11` 发布）：
    - **改动文件**：`core/runtime/process_manager.py`、`desktop/src/api/launchHelper.ts`、`desktop/src/stores/app.ts`、`desktop/src/components/LibraryQuickDrawer.vue`、`desktop/src/views/detail/DetailHeroBanner.vue`、`tests/test_c3_library_and_launch.py`、`desktop/tests/unit/launchFailure.test.ts`
    - **怎么改的**：默认同步启动探活提至 `1.8s`、前 10 秒 `0.25s` 快轮询并将早期崩溃窗口放宽至 `elapsed < 10s`；对空输出的 Electron 异常退出增加 `resources/app/package.json` 缺失诊断；前端 `app.ts` 兼容 `/api/games/running` 的字典/数组格式并维护 `lastLaunchError`，在右侧快启抽屉与详情页 Hero 栏持久展示带「打开日志」与关闭按钮的报错条。
    - **怎么验证的**：单测 `tests/test_c3_library_and_launch.py` 与 `desktop/tests/unit/launchFailure.test.ts` 回归通过。
    - **残留 / 不修说明**：实查真机样本 `D:\download\KotoDeck测试\tyrano-sky-above\The_Sky_Above_portuguese\resources\app\` 自身缺失 `package.json`（`main.js` 读取失败导致 Electron 退出码 `rc=1` 无窗口），属于**游戏样本本身文件缺损**，KotoDeck 侧不修补/伪造游戏本体文件，仅如实诊断并持久透传报错与日志入口。
- 52 ❌ 单次截屏 OCR 仍静默空白；日志不再为空 ✅
  - **修复记录** `[已修复 · 2026-12-24]`（修复提交 `e5fbae4`，随 `v0.20.11` 发布）：
    - **改动文件**：`core/ocr/native_bridge.py`、`core/ocr/recognition.py`、`core/ocr/screen_ocr.py`、`server/routes_ocr.py`、`server/routes_live_ocr.py`、`desktop/src/api/overlay.ts`、`desktop/src/OverlayApp.vue`、`tests/test_native_ocr_bridge.py`、`desktop/tests/unit/liveOcrOverlay.test.ts`
    - **怎么改的**：严格区分「未配置原生桥接」与「已配置但超时/异常」——已配置原生桥接时失败返回结构化中文错误，禁止再回退已剔除的 `tkinter` 崩 HTTP 500；`routes_live_ocr.py` 捕获 `RuntimeError` 返回 400 JSON；交互式 Vision 回退超时收敛为 `timeout=35s / retries=1`；新增 `POST /api/ocr/capture` 实现悬浮窗两段式截屏（框选完立即恢复悬浮窗展示「正在截屏并识别翻译...」进度态，再调 `/api/ocr/image` 识别翻译），且有 `ocrError`/`ocrWarning` 时隐藏默认空白占位引导。
    - **怎么验证的**：基于本机 `C:\software\KotoDeck\logs\kotodeck.log` 定位真实超时与 161s 隐藏根因；单测 `tests/test_native_ocr_bridge.py` 与 `desktop/tests/unit/liveOcrOverlay.test.ts` 回归通过。真机升级 `v0.20.11` 后可物理点验 `Alt+Q` 交互体感。
- 连续 OCR 框选遮罩覆盖全屏，agent 输入被挡，拖拽高亮/取消按钮/Esc/右键无法替验，需物理操作；封面框选未测成
  - **处理说明** `[未修复 · 需人工物理操作]`：自动化测试 agent 输入被系统级置顶全屏遮罩窗口拦截属于预期行为（原生 Win32 框选设计如此），本次不修改遮罩机制，留待真机人工物理拖拽点验拖拽高亮、取消按钮、`Esc` / 右键取消及封面框选。
- 搜索容错 ✅ MadFather

## 新问题
- 63 扫盘失败静默无提示（PermissionError 读 meta.json，界面显示 0）
  - **修复记录** `[已修复 · 2026-12-24]`（修复提交 `e5fbae4`，随 `v0.20.11` 发布）：
    - **改动文件**：`core/common.py`、`core/library/identity.py`、`desktop/src/components/ScanModal.vue`、`tests/test_adapter_generic_and_redetect.py`、`desktop/tests/unit/scanModal.test.ts`
    - **怎么改的**：`load_json()` 补齐 5 次短暂退避重试处理 Windows 并发读写 `PermissionError`；`identity.py` 新增 `_safe_project_meta()` 隔离单个被锁定/损坏的 `meta.json`（记日志跳过，不再拖垮整次扫盘）；`ScanModal.vue` 新增弹窗内持久化红色 `role="alert"` 错误横幅。
    - **怎么验证的**：基于本机 `kotodeck.log` 真实报错堆栈（`The_Shimmering_Horizon_and_Curse_8af415\meta.json`）定位；单测 `tests/test_adapter_generic_and_redetect.py`（覆盖瞬时重试与持续锁定隔离）及 `desktop/tests/unit/scanModal.test.ts` 回归通过。
- 64 卸载残留 nexttrans_missed.json，零残留不彻底；挂载空词库覆盖率显示 100% 误导
  - **修复记录** `[已修复 · 2026-12-24]`（修复提交 `e5fbae4`，随 `v0.20.11` 发布）：
    - **改动文件**：`adapters/renpy/adapter.py`、`desktop/src/components/LibraryQuickDrawer.vue`、`tests/test_adapter_renpy_compat.py`、`desktop/tests/unit/appShellV2.test.ts`
    - **怎么改的**：`RenPyAdapter.uninstall_hook()` 补删游戏根目录与 `game/` 下的 `nexttrans_missed.json` 与 `nexttrans_missed.json.tmp`；`LibraryQuickDrawer.vue` 修复 `!total` 时误返回 `100%`，改为显示「未提取」并在 tooltip 注明当前词库条数。
    - **怎么验证的**：单测 `tests/test_adapter_renpy_compat.py` 与 `desktop/tests/unit/appShellV2.test.ts` 回归通过；仓库外真实样本 `ButterflySoup-2.20-pc` 沙盒实测（含运行期写入 `nexttrans_missed.json`）卸载后 1,041 个文件 SHA-256 零残留。

## 全量回归验证与发布汇总（2026-12-24）
- **Python 全量单测**：`311/311` 通过（0 失败）
- **Vitest 前端组件单测**：`25` 文件 `62/62` 通过（0 失败）
- **Playwright 浏览器 E2E**：`2/2` 通过
- **前端构建 (`vue-tsc --noEmit && vite build`)**：通过（`1737` modules，0 报错）
- **Tauri Rust (`cargo check --locked`)**：通过（0 errors）
- **代码健康**：Ruff、架构边界（175 Python 文件 0 违例）、文件体积（277 文件 0 超 500 行，6 个高水位模块已于 `7f573a1` 拆分至 335 行以内）全绿
- **发布版本与 Commit**：**`v0.20.11`**（修复提交 `e5fbae4`，重构提交 `7f573a1`，文档提交 `8bccd5a`，发版标签提交 `ae0b74d`）

## 2026-12-25 续测记录

- #52 在随后的 v0.20.11 真机测试中再次出现静默空白。当前工作区已补齐首次 Alt+Q 握手失败时的重试和持久错误条，组件回归覆盖断线时的日志入口。原生截屏、连续 OCR 框选和封面框选仍待 Windows 桌面验收。
- #62 和 #64 已有 v0.20.11 真机通过记录。#59 的启动故障提示和日志入口已确认，Sky 样本仍缺少启动所需的文件。#63 已有读权限异常回归，真机失败路径仍待构造复测。
- 相关后续改动见 [v0.20.11 修复优先级](kotodeck-v0.20.11-fix-priority-2026-12-24.md)。
