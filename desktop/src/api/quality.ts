import { apiRequest } from './client'

export interface StylePresetItem {
  id: string
  name: string
  description: string
}

export interface SceneSummaryRecord {
  summary: string
  updated_at: number
  model: string
}

export function fetchStylePresets() {
  return apiRequest<{ presets: StylePresetItem[] }>('/api/llm/style-presets')
}

export function fetchSceneSummaries(projectId: string) {
  return apiRequest<{ summaries: Record<string, SceneSummaryRecord> }>(
    `/api/projects/${encodeURIComponent(projectId)}/scene-summaries`
  )
}

export function generateSceneSummaries(projectId: string, force = false) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/scene-summaries`,
    { method: 'POST', body: JSON.stringify({ action: 'generate', force }) }
  )
}

export function startProjectProofread(
  projectId: string,
  payload: {
    style_preset?: string
    only_issues?: boolean
    respect_locked?: boolean
    budget_limit_cny?: number
  } = {}
) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/proofread`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}
