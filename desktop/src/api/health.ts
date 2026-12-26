import { apiRequest, type ProjectSummary } from './client'

export interface HealthCheckItem {
  key: 'executable' | 'versions' | 'mount_deps' | 'residue' | 'font' | 'backup' | string
  title: string
  status: 'ok' | 'warn' | 'error' | 'na'
  summary: string
  detail: string
  repair_action: string
  repair_label: string
}

export interface ProjectHealthReport {
  project_id: string
  project_name: string
  engine: string
  checked_at: number
  overall: 'ok' | 'warn' | 'error'
  score: number
  applicable?: number
  counts: { ok: number; warn: number; error: number; na?: number }
  checks: HealthCheckItem[]
}

export function fetchProjectHealth(projectId: string) {
  return apiRequest<{ health: ProjectHealthReport }>(
    `/api/projects/${encodeURIComponent(projectId)}/health`
  )
}

export function repairProjectHealth(projectId: string, action: string) {
  return apiRequest<{
    result: { ok: boolean; action: string; message: string; health: ProjectHealthReport }
    health: ProjectHealthReport
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/health-repair`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
}

export function exportProjectDiagnostics(projectId: string, outPath = '') {
  return apiRequest<{
    result: {
      zip_path: string
      zip_size: number
      sanitized: boolean
      excluded: string[]
      health_overall: string
    }
  }>(`/api/projects/${encodeURIComponent(projectId)}/health-export`, {
    method: 'POST',
    body: JSON.stringify(outPath ? { out_path: outPath } : {}),
  })
}
