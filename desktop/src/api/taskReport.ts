import {
  getTaskFailureSummary,
  isTaskPartialFailure,
  isTerminalTaskStatus,
  type TaskItem,
} from './projects'

export type TaskMountStatus =
  | 'mounted'
  | 'failed'
  | 'skipped_on_failure'
  | 'not_mounted'
  | 'cancelled'
  | 'skipped'
  | 'n/a'

export type TaskReportOutcome = 'running' | 'success' | 'partial' | 'failed' | 'cancelled'

export interface TaskCompletionReport {
  hasReport: boolean
  outcome: TaskReportOutcome
  outcomeLabel: string
  reused: number | null
  translated: number | null
  failed: number | null
  skipped: number | null
  mountStatus: TaskMountStatus
  mountLabel: string
  mountError: string
  canRetryFailed: boolean
  canContinueMount: boolean
  costs?: string
  detail: string
}

function toNum(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v
  return null
}

function resolveMountStatus(
  t: TaskItem,
  pipeline: Record<string, unknown>,
  stages: Record<string, unknown> | undefined
): { status: TaskMountStatus; label: string; error: string } {
  if (t.status === 'cancelled' || t.status === 'stopped' || pipeline.cancelled === true) {
    return { status: 'cancelled', label: '已取消（未挂载）', error: '' }
  }
  const mountErr = typeof stages?.mount_error === 'string' ? stages.mount_error.trim() : ''
  if (mountErr || pipeline.mount_status === 'failed') {
    return { status: 'failed', label: '挂载失败', error: mountErr || '自动挂载失败' }
  }
  if (stages?.mount_skipped === 'partial_failure_policy' || pipeline.mount_status === 'skipped_on_failure') {
    return { status: 'skipped_on_failure', label: '因失败暂停挂载', error: '' }
  }
  const mountObj = stages?.mount as Record<string, unknown> | undefined
  if (mountObj) {
    if (mountObj.skipped) {
      return { status: 'skipped', label: '已跳过挂载', error: '' }
    }
    return { status: 'mounted', label: '已挂载', error: '' }
  }
  if (pipeline.mount_status === 'mounted') {
    return { status: 'mounted', label: '已挂载', error: '' }
  }
  if (pipeline.mount_status === 'skipped') {
    return { status: 'skipped', label: '已跳过挂载', error: '' }
  }
  if (t.status === 'error') {
    return { status: 'not_mounted', label: '未挂载', error: '' }
  }
  if (stages) {
    return { status: 'not_mounted', label: '未挂载', error: '' }
  }
  return { status: 'n/a', label: '未涉及挂载', error: '' }
}

/** 统一解析独立翻译、全自动流水线、跨版本升级及旧版响应的完成报告（TabPipeline 与 TasksView 共用）。 */
export function buildTaskCompletionReport(t?: TaskItem | null): TaskCompletionReport {
  if (!t || !isTerminalTaskStatus(t.status)) {
    return {
      hasReport: false,
      outcome: 'running',
      outcomeLabel: '运行中',
      reused: null,
      translated: null,
      failed: null,
      skipped: null,
      mountStatus: 'n/a',
      mountLabel: '未涉及挂载',
      mountError: '',
      canRetryFailed: false,
      canContinueMount: false,
      detail: '',
    }
  }

  const result = (t.result ?? {}) as Record<string, unknown>
  const pipeline = (result.pipeline ?? result) as Record<string, unknown>
  const stages = pipeline.stages as Record<string, unknown> | undefined
  const tr = (stages?.translate ??
    (typeof result.translated === 'number' || typeof result.failed === 'number' ? result : undefined)) as
    | Record<string, unknown>
    | undefined

  const kind = String(t.type || t.kind || '').toLowerCase()
  const isTranslateRelated =
    kind === 'translate' ||
    kind === 'upgrade' ||
    Boolean(tr) ||
    Boolean(stages?.mount || stages?.mount_error || stages?.mount_skipped)

  if (!isTranslateRelated) {
    return {
      hasReport: false,
      outcome: t.status === 'error' ? 'failed' : t.status === 'done' ? 'success' : 'cancelled',
      outcomeLabel: t.status === 'error' ? '失败' : t.status === 'done' ? '全部成功' : '已取消',
      reused: null,
      translated: null,
      failed: null,
      skipped: null,
      mountStatus: 'n/a',
      mountLabel: '未涉及挂载',
      mountError: '',
      canRetryFailed: false,
      canContinueMount: false,
      detail: getTaskFailureSummary(t),
    }
  }

  const prog = (t.progress && typeof t.progress === 'object' ? t.progress : {}) as Record<string, unknown>
  const reused = toNum(tr?.reused)
  const translated = toNum(tr?.translated) ?? toNum(prog.translated)
  const failed = toNum(tr?.failed) ?? toNum(prog.failed)
  const skipped = toNum(tr?.skipped)
  const mount = resolveMountStatus(t, pipeline, stages)

  let outcome: TaskReportOutcome = 'success'
  let outcomeLabel = '全部成功'
  const isAllFailed =
    t.status === 'error' ||
    tr?.all_failed === true ||
    ((translated ?? 0) === 0 && (failed ?? 0) > 0)

  if (t.status === 'cancelled' || t.status === 'stopped' || pipeline.cancelled === true) {
    outcome = 'cancelled'
    outcomeLabel = '已取消'
  } else if (pipeline.paused_by_budget || tr?.paused_by_budget) {
    outcome = 'partial'
    outcomeLabel = '预算暂停'
  } else if (isAllFailed) {
    outcome = 'failed'
    outcomeLabel = translated ? '中途失败' : '全部失败'
  } else if (isTaskPartialFailure(t) || (failed ?? 0) > 0 || mount.status === 'failed' || mount.status === 'skipped_on_failure') {
    outcome = 'partial'
    outcomeLabel = '部分失败'
  }

  const estimate = tr?.estimated as { cost_cny?: number; context_tokens?: number } | undefined
  const usage = tr?.usage as { prompt_tokens?: number; completion_tokens?: number } | undefined
  const cumulative = result.queue_usage as typeof usage
  const cumulativeTokens = (cumulative?.prompt_tokens ?? 0) + (cumulative?.completion_tokens ?? 0)
  const tokens = (usage?.prompt_tokens ?? 0) + (usage?.completion_tokens ?? 0)
  const costs = [
    typeof estimate?.cost_cny === 'number' ? '预估 ¥' + estimate.cost_cny.toFixed(4) : '',
    estimate?.context_tokens ? '含上下文约 ' + estimate.context_tokens + ' tokens' : '',
    typeof tr?.actual_cost_cny === 'number' ? '本次实际 ¥' + tr.actual_cost_cny.toFixed(4) : '',
    usage ? tokens + ' tokens' : '',
    typeof tr?.budget_limit_cny === 'number' && tr.budget_limit_cny > 0 ? '本次限额 ¥' + tr.budget_limit_cny.toFixed(4) : '',
    typeof result.queue_cost_cny === 'number' && result.queue_cost_cny !== tr?.actual_cost_cny
      ? '队列累计 ¥' + result.queue_cost_cny.toFixed(4) : '',
    cumulativeTokens > tokens ? '累计 ' + cumulativeTokens + ' tokens' : '',
  ].filter(Boolean).join(' · ')
  const hasProject = Boolean(t.project_id)
  const canRetryFailed = hasProject && ((failed ?? 0) > 0 || (failed === null && outcome === 'failed'))
  const canContinueMount =
    hasProject &&
    !pipeline.paused_by_budget && !tr?.paused_by_budget &&
    outcome !== 'cancelled' &&
    outcome !== 'failed' &&
    (mount.status === 'failed' || mount.status === 'skipped_on_failure')

  return {
    hasReport: true,
    outcome,
    outcomeLabel,
    costs,
    reused,
    translated,
    failed,
    skipped,
    mountStatus: mount.status,
    mountLabel: mount.label,
    mountError: mount.error,
    canRetryFailed,
    canContinueMount,
    detail: getTaskFailureSummary(t),
  }
}
