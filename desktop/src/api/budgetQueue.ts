import { apiRequest } from './client'
import type { TaskItem } from './projects'
import type { TranslationScope } from './workbench'

export interface ModelPricingInfo {
  input_cny_per_m: number
  output_cny_per_m: number
  cached_cny_per_m: number
  label: string
  pricing_source: 'custom' | 'builtin' | 'free' | string
  model: string
}

export interface ProjectEstimateResponse {
  selection_token?: string
  missing_lines: number
  total_chars: number
  est_input_tokens: number
  est_output_tokens: number
  est_total_tokens: number
  est_batches: number
  est_cost_cny: number
  price_label: string
  pricing: ModelPricingInfo
  model: string
  engine: string
  protocol: string
  estimated: {
    missing_lines: number
    total_chars: number
    context_lines?: number
    context_tokens?: number
    context_cost_cny?: number
    input_tokens: number
    output_tokens: number
    total_tokens: number
    batches: number
    cost_cny: number
  }
  actual: {
    total_prompt_tokens: number
    total_completion_tokens: number
    total_cached_tokens: number
    total_tokens: number
    total_cost_cny: number
    runs_count: number
    recent_runs: Array<Record<string, unknown>>
  }
}

export interface PersistedQueueItem {
  id: string
  project_id: string
  action: string
  title: string
  status: 'queued' | 'running' | 'paused_budget' | 'interrupted' | 'done' | 'error' | 'cancelled' | string
  task_id: string
  failed_count?: number
  report?: Record<string, unknown>
  budget_limit_cny: number
  actual_cost_cny: number
  actual_usage: { prompt_tokens?: number; completion_tokens?: number; cached_tokens?: number }
  pause_reason: string
  error: string
  created_at: number
  updated_at: number
}

export function restoredRetryTasks(items: PersistedQueueItem[], tasks: TaskItem[]): TaskItem[] {
  const known = new Set(tasks.map(task => task.id))
  return items
    .filter(item => item.task_id && !known.has(item.task_id) && (
      (item.status === 'paused_budget' && item.report) ||
      (item.failed_count && ['done', 'error', 'cancelled'].includes(item.status))
    ))
    .map(item => ({
      id: item.task_id,
      type: 'translate',
      project_id: item.project_id,
      title: item.title,
      created_at: item.created_at,
      status: item.status === 'paused_budget' ? 'done' : item.status,
      error: item.error,
      result: {
        ...item.report,
        paused_by_budget: item.status === 'paused_budget',
        queue_id: item.id,
        failed: item.failed_count ?? item.report?.failed,
        queue_cost_cny: item.actual_cost_cny,
        queue_usage: item.actual_usage,
      },
    }))
}

export function fetchProjectEstimate(projectId: string, scope: TranslationScope = 'missing') {
  return apiRequest<ProjectEstimateResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/estimate?translation_scope=${scope}`
  )
}

export function fetchTaskQueue(projectId = '', includeFinished = false) {
  const qs = new URLSearchParams({ summary: '1' })
  if (projectId) qs.set('project_id', projectId)
  if (includeFinished) qs.set('include_finished', '1')
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiRequest<{ items: PersistedQueueItem[] }>(`/api/queue${suffix}`)
}

export function resumeQueueTask(queueId: string, budgetLimitCny?: number) {
  const body: Record<string, unknown> = { queue_id: queueId }
  if (budgetLimitCny !== undefined) body.budget_limit_cny = budgetLimitCny
  return apiRequest<{ task_id: string; queue_id: string }>('/api/queue/resume', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function removeQueueTask(queueId: string) {
  return apiRequest<{ ok: boolean; queue_id: string }>('/api/queue/remove', {
    method: 'POST',
    body: JSON.stringify({ queue_id: queueId }),
  })
}
