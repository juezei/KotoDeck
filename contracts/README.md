# contracts/ — KotoDeck 前后端接口与任务契约

> 本目录定义 Python 后端（`server/`、`core/`）与 Vue 3 / TypeScript 前端（`desktop/src/`）之间的共享数据契约与回归样例，防止前后端字段漂移或破坏性变更。

---

## 1. 契约清单

| 文件 | 覆盖范围 | 消费方 |
|---|---|---|
| `task_contract.schema.json` | 统一后台任务 `TaskItem`、进度 `TaskProgress`、自动流水线结果 `AutoPipelineResult`、HTTP 错误码（`400`/`403`/`404`/`409`）与 SSE 终态规则 | `server/tasks.py`、`server/routes_system.py`、`core/translation/pipeline.py`、`desktop/src/api/projects.ts`、`TasksView.vue`、`TabPipeline.vue` |
| `fixtures/task_cases.json` | 跨语言共用任务状态与流水线结果样例（正常完成、部分完成、历史旧响应兼容、取消、全失败、挂载失败） | Python 单测与 Node/TypeScript 前端逻辑联合断言 |
| `validator.py` | 契约结构校验器与破坏性变更检查器（`detect_breaking_contract_changes`） | `tests/test_api_contracts.py` |

---

## 2. 兼容演进规则

1. **允许的非破坏性变更**：
   - 在响应体中新增可选字段（`required: false`）并保持既有字段语义不变。
   - 在前端读取端保留对历史旧字段的兼容回退（例如：无顶层 `result.partial_failure` 时回退检查 `result.stages.translate.partial_failure`；取消终态同时识别 `cancelled` 与历史 `stopped`）。
2. **禁止的破坏性变更（由 `detect_breaking_contract_changes` 拦截）**：
   - 删除或重命名已声明的字段（尤其是 `required: true` 字段）。
   - 修改已有字段的数据类型（如 `progress.percent` 从 `number` 改为 `string`）。
   - 收窄枚举允许值集合（如从 `status` 中移除 `cancelled` 或从 `http_errors` 中移除 `409`）。
   - 将既有可选字段改为必填而未提供向后兼容默认值。
