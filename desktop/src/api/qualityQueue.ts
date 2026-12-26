import { apiRequest } from './client'
import type { DictEntry } from './workbench'

export type QualityKind = 'failed' | 'qa' | 'memory' | 'untranslated' | 'locked' | 'google' | 'translated'
export type Decision = 'pending' | 'ignored' | 'done'
export interface QueueRow extends DictEntry {
  version: string
  state: Decision
  tags: QualityKind[]
  note: string
  memory_dst?: string
}
export interface QueueFilter {
  kind: QualityKind | 'all'
  state: Decision | 'all'
  query: string
  page: number
  size: number
}
export interface QualityPage {
  items: QueueRow[]
  page: number
  total: number
  states: Record<Decision, number>
  warnings?: string[]
  summary: {
    total: number
    translated: number
    coverage_pct: number
    counts: Record<QualityKind, number>
    qa_checked_at: number | null
    qa_stale: boolean
    can_mount: boolean
    mount_ready: boolean
    mounted: boolean
    ocr_only: boolean
    ocr_fallback: boolean
  }
}

function endpoint(projectId: string) {
  return '/api/projects/' + encodeURIComponent(projectId) + '/quality-queue'
}

export function fetchQualityQueue(projectId: string, filters: QueueFilter) {
  return apiRequest<QualityPage>(endpoint(projectId), { method: 'POST', body: JSON.stringify(filters) })
}

export function setQueueDecision(projectId: string, filters: QueueFilter, row: QueueRow, state: Decision) {
  const change = { src: row.src, previous: row.state, version: row.version, state }
  return apiRequest<{ ok: boolean }>(endpoint(projectId), {
    method: 'POST', body: JSON.stringify({ ...filters, change }),
  })
}
