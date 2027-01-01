# 翻译、模型调用与持久化队列

[导航](../INDEX.md) · [ADR-005、007、008、013](../../DECISIONS.md) · [任务与选句协议](../../../contracts/README.md) · [性能基线](../../PERFORMANCE_BASELINE.md)

## 从送译按钮到词库

1. [workbench.ts](../../../desktop/src/api/workbench.ts) 通过 `POST /api/projects/{id}/translate`、`retranslate` 或 `auto-pipeline` 进入 [routes_translate.py](../../../server/routes_translate.py)。[routes_queue.py](../../../server/routes_queue.py) 的 `build_translate_cfg` 解析请求、设置、预算与备用方案，`start_queued_translation` 建队列项并启动同项目独占任务。人设、术语、升级等也能单独触发，须查各自路由。
2. [run_auto_pipeline](../../../core/translation/pipeline.py) 根据已有快照、配置和模型条件依次决定是否提取、生成角色资料、提取术语，再翻译和按策略挂载。检查 `stages`、`partial_failure`、`mount_status`。升级另看 `upgrade_project_version`，质检另看 [run_qa](../../../core/translation/qa.py)。
3. [translate_project](../../../core/translation/translator.py) → [translation_inputs](../../../core/translation/comparison.py) → [build_jobs](../../../core/translation/translation_jobs.py) → 线程池执行 [TranslationWorker.run](../../../core/translation/translation_worker.py)。默认 `missing`，还支持 `full`、`added`、`changed`。全量和改句处理在内存里准备待译范围，保护锁定与已完成目标。
4. 控制符问题从 [prepare_line / finish_line](../../../core/translation/token_protection.py) 查前后规则、占位符还原和 [validate](../../../core/common.py)，再看[人名校验](../../../core/translation/name_enforcement.py)、[备用模型及 Google 兜底](../../../core/translation/batch_fallbacks.py)和[增量写入](../../../core/translation/translation_cache.py)。失败结果不能污染[全局及上下文词库](DICTIONARY.md)。

## 模型、质量和费用

- [llm.py](../../../core/translation/llm.py) 通过 `get_llm_adapter` 选择 OpenAI 兼容、Anthropic、Gemini 或 Ollama 协议。[quality_presets.py](../../../core/translation/quality_presets.py) 解析文风与角色方案。[场景摘要](../../../core/translation/scene_summary.py)和[校对](../../../core/translation/proofreader.py)各有调用入口。这里的工作流由 Python 函数和队列编排。
- [prompt_registry.py](../../../core/translation/prompt_registry.py) 的 `build_run_provenance`、`tracked_call`、`append_prompt_run_record` 关联提示词、模型参数、术语版本与运行指标，记录在作品内 `prompt_runs.json`。对比效果先固定输入和设置。调研代码无需访问真实配置或付费服务。
- [budget.py](../../../core/translation/budget.py) 分开估价、用量记录和 `BudgetGuard`。实际请求用量、按价格计算的金额与供应商最终账单分别核实。

## 任务显示结束，但队列仍可续传

- [内存任务](../../../server/tasks.py) 用 `task_id` 追踪本次执行和 [SSE](DESKTOP_API.md)。预算暂停可表现为 `status=done`、`progress.phase=paused_budget`。再查结果里的 `paused_by_budget` 及嵌套翻译阶段。
- [TaskQueueStore](../../../core/translation/task_queue.py) 用 `queue_id` 追踪 `config/task_queue.json`。重启后遗留的运行项可转为 `interrupted`。`POST /api/queue/resume` 接受可续传状态，复核[原安装、快照与目标](../../../core/translation/translation_scope.py)，跳过已完成项。旧绑定缺失或目标变化时需要重新确认。
- 失败重试先查 [retry_preview / prepare_payload](../../../server/translation_retry.py)，核对原任务、队列、预览及用户确认。恢复同一队列项会生成新的执行任务，费用还要看累计值。

**验证入口**　[控制符和无效回包](../../../tests/test_translation_matrix.py) · [提示词版本](../../../tests/test_prompt_versioning_and_eval.py) · [预算与重启](../../../tests/test_b2_budget_and_queue.py) · [HTTP 续传](../../../tests/test_translation_scope_http.py) · [安装切换与旧队列](../../../tests/test_translation_scope.py) · [前端报告](../../../desktop/tests/unit/taskReport.test.ts)
