# 桌面端、HTTP 与 SSE

[导航](../INDEX.md) · [UI 规范](../../UI_DESIGN.md) · [ADR-001、002、005、011、013](../../DECISIONS.md) · [接口契约](../../../contracts/README.md)

## 页面从哪里启动

[main.ts](../../../desktop/src/main.ts) 按 `mode=overlay` 选择 [伴随窗](../../../desktop/src/OverlayApp.vue) 或 [主窗口](../../../desktop/src/App.vue)，挂载 Vue 和 Pinia。主窗口由 [app.ts](../../../desktop/src/stores/app.ts) 管理导航、当前项目与连接。`connect` 握手后并行加载设置、项目、运行状态，另有轮询和重新连接。

[WorkbenchView.vue](../../../desktop/src/views/WorkbenchView.vue) 的 `flattenedTabs` 提供概览、流水线、校对、图片 OCR、导出与存档。ADR-013 保留这五项，单项操作按引擎能力判断。校对的 `TabMeta` 在同屏抽屉内。语言自动启用范围查 [AUTO_ENABLED_LOCALES](../../../desktop/src/i18n/index.ts)。

## 新接口从两端追踪

1. 先查 `desktop/src/api/` 的领域封装与 [client.ts](../../../desktop/src/api/client.ts)。`VITE_API_BASE` 可覆盖默认基址。`waitForBackendReady` 访问 `/api/auth/handshake`，`apiRequest` 统一处理管理端请求头和错误。组件不另写网络层。
2. [app.py](../../../server/app.py) 处理握手、鉴权、Origin 与 HTTP 报文。[route_registry.py](../../../server/route_registry.py) 的 `_import_routes`、`dispatch_get`、`dispatch_post` 挂接领域路由。项目写操作还查 `_dispatch_project_post` 与 [project_write_activity](../../../core/library/project_lifecycle.py)。部分操作在领域路由二次分发，如词典导入。查[错误语义偏差](../DRIFT.md#d03-任务互斥与-http-错误)。
3. 管理请求、[游戏回环及 OCR 原生桥](RUNTIME.md) 的身份和用途各异。日志、任务卡和文档禁止携带真实请求令牌、密钥或完整鉴权 URL。

## 进度没有刷新或结束状态不对

- 后端 [start_bg_task](../../../server/tasks.py) 管理进程内任务、独占、停止信号和进度。[routes_system.py](../../../server/routes_system.py) 提供 `GET /api/tasks`、单任务查询和 `GET /api/tasks/{task_id}/stream`。`_stream_task_sse` 只推变化的快照，遇终态关闭。
- 桌面端 [subscribeTaskStream](../../../desktop/src/api/workbench.ts) → [usePipelineTask](../../../desktop/src/composables/usePipelineTask.ts)。[projects.ts](../../../desktop/src/api/projects.ts) 的 `isTerminalTaskStatus` 识别 `done / error / cancelled / stopped`，兼容旧取消值。`getTaskStatusLabel` 再区分预算暂停、部分完成和完成。恢复历史任务另查[持久化队列](TRANSLATION.md)。
- [Schema](../../../contracts/task_contract.schema.json) 覆盖后台任务、结果和终态。其他端点从[契约增量说明](../../../contracts/README.md)、实际路由与前端类型三方核实。改字段要查[共享样例](../../../contracts/fixtures/task_cases.json)、[兼容基线](../../../contracts/baselines/tasks-v1.json)及[变更检查器](../../../contracts/validator.py)。

**验证入口**　[跨语言契约](../../../tests/test_api_contracts.py) · [请求边界](../../../tests/test_routes_validation.py) · [应用壳](../../../desktop/tests/unit/appShellV2.test.ts) · [任务报告](../../../desktop/tests/unit/taskReport.test.ts) · [浏览器工作流](../../../desktop/tests/browser/workflows.spec.ts)
