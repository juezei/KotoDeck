import { apiRequest, type ProjectSummary } from './client'

export type TmScope = 'project' | 'series' | 'global'

export interface TmCandidate {
  scope: TmScope
  scope_key: string
  dst: string
  source: string
  source_project_id: string
  source_project_name: string
  scene_id: string
  speaker: string
  scene_match: boolean
  speaker_match: boolean
  hit_count: number
  updated_at: number
}

export interface TmPreviewRow {
  src: string
  scene_id: string
  speaker: string
  best: TmCandidate
  candidates: TmCandidate[]
  is_short: boolean
  is_polysemous: boolean
  needs_confirm: boolean
  confirm_reason: string
}

export interface TmFilters {
  page?: number
  limit?: number
  query?: string
  exact_src?: string
}

export interface TmPreviewResult {
  preview_token?: string
  page?: number
  limit?: number
  remaining?: { auto_reusable: number; needs_confirm: number }
  series_key: string
  missing_total: number
  counts: {
    matched: number
    auto_reusable: number
    needs_confirm: number
    by_scope: Record<string, number>
  }
  auto_reusable: TmPreviewRow[]
  needs_confirm: TmPreviewRow[]
}

export interface HistoryRevision {
  rev_id: number
  batch_id: string
  old_dst: string | null
  new_dst: string
  old_source: string
  new_source: string
  old_status: string
  new_status: string
  created_at: number
  action: string
  batch_label: string
  batch_undone: boolean
}

export interface EntryHistoryResponse {
  src: string
  current: { dst: string; source: string; status: string; updated_at: number } | null
  revisions: HistoryRevision[]
}

export interface HistoryBatchItem {
  batch_id: string
  action: string
  label: string
  source: string
  created_at: number
  entry_count: number
  undone: boolean
  undone_at: number
}

export interface EntryDiffResponse {
  src: string
  from: { rev_id: number | null; source: string; created_at: number }
  to: { rev_id: number | null; source: string; created_at: number }
  from_dst: string
  to_dst: string
  changed: boolean
  ops: Array<{ op: string; old: string; new: string }>
}

export function syncProjectToTm(projectId: string, seriesKey = '') {
  return apiRequest<{ result: { ok: boolean; series_key: string; entries_synced: number; records_written: number } }>(
    `/api/projects/${encodeURIComponent(projectId)}/tm-sync`,
    { method: 'POST', body: JSON.stringify({ series_key: seriesKey }) }
  )
}

export function previewTmReuse(projectId: string, scopes: TmScope[] = ['project', 'series', 'global'], filters: TmFilters = {}) {
  return apiRequest<{ preview: TmPreviewResult }>(
    `/api/projects/${encodeURIComponent(projectId)}/tm-preview`,
    { method: 'POST', body: JSON.stringify({ scopes, ...filters }) }
  )
}

export function applyTmReuse(
  projectId: string,
  items: Array<{ src: string; dst: string; scope?: string }>,
  label = '翻译记忆分层复用',
  preview?: TmFilters & { scopes: TmScope[]; preview_token: string }
) {
  return apiRequest<{ result: { ok: boolean; applied: number; skipped: number; batch_id: string }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/tm-apply`,
    { method: 'POST', body: JSON.stringify({ items, label, ...preview }) }
  )
}

export function fetchEntryHistory(projectId: string, src: string) {
  const qs = new URLSearchParams({ src })
  return apiRequest<EntryHistoryResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/history-entry?${qs.toString()}`
  )
}

export function fetchEntryDiff(projectId: string, src: string, fromRevId?: number, toRevId?: number) {
  return apiRequest<{ diff: EntryDiffResponse }>(
    `/api/projects/${encodeURIComponent(projectId)}/history-diff`,
    { method: 'POST', body: JSON.stringify({ src, from_rev_id: fromRevId, to_rev_id: toRevId }) }
  )
}

export function fetchHistoryBatches(projectId: string, limit = 50) {
  return apiRequest<{ batches: HistoryBatchItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/history-batches?limit=${limit}`
  )
}

export function undoEntryRevision(projectId: string, src: string, toRevId?: number) {
  return apiRequest<{ result: { ok: boolean; src: string; restored_dst: string; removed: boolean }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/history-undo-entry`,
    { method: 'POST', body: JSON.stringify({ src, to_rev_id: toRevId }) }
  )
}

export function undoHistoryBatch(projectId: string, batchId: string) {
  return apiRequest<{ result: { ok: boolean; batch_id: string; restored: number; removed: number }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/history-undo-batch`,
    { method: 'POST', body: JSON.stringify({ batch_id: batchId }) }
  )
}
