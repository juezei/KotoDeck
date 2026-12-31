import { apiRequest, type ProjectSummary } from './client'

export type SafeDictImportMode = 'fill_blank' | 'replace_machine'

export type DictPreviewCategory =
  | 'new'
  | 'same'
  | 'conflict'
  | 'locked'
  | 'unmatched'
  | 'token_error'
  | 'empty_translation'
  | 'metadata'

export interface DictPreviewCounts {
  total_raw: number
  valid_entries: number
  matched_valid: number
  new: number
  same: number
  conflict: number
  locked: number
  unmatched: number
  token_error: number
  empty_translation: number
  metadata: number
  will_apply: number
  will_insert: number
  will_replace: number
  context_manual_protected: number
}

export interface DictPreviewRates {
  extracted: boolean
  extracted_unique_count: number
  coverage_unknown: boolean
  coverage_notice: string
  can_extract_first: boolean
  dict_hit_rate: number | null
  game_coverage_before_rate: number | null
  game_coverage_rate: number | null
  covered_before: number
  covered_after: number
}

export interface DictPreviewItem {
  raw_key: string
  src: string
  dst: string
  existing_dst: string
  existing_source: string
  existing_status: string
  category: DictPreviewCategory
  will_apply: boolean
  action: string
  reason: string
  has_context_manual: boolean
}

export interface DictImportPreview {
  path: string
  mode: SafeDictImportMode
  encoding_format: string
  file_size: number
  file_fingerprint: string
  project_fingerprint: string
  preview_token: string
  counts: DictPreviewCounts
  rates: DictPreviewRates
  total_items: number
  offset: number
  limit: number
  items: DictPreviewItem[]
}

export interface DictImportResult {
  mode: SafeDictImportMode
  imported: number
  inserted: number
  replaced: number
  skipped: number
  synced_chars: number
  synced_terms: number
  cache_size: number
  snapshot_id: string
  snapshot_path: string
  file_fingerprint: string
  project_fingerprint: string
  counts: DictPreviewCounts
  rates: DictPreviewRates
}

export interface DictSnapshotSummary {
  snapshot_id: string
  path: string
  label: string
  exported_at: number
  entries_count: number
  summary: Record<string, number>
}

export function previewDictImport(
  projectId: string,
  payload: {
    path: string
    mode?: SafeDictImportMode
    reuse_mtool?: boolean
    category?: DictPreviewCategory | ''
    offset?: number
    limit?: number
  }
) {
  return apiRequest<{ preview: DictImportPreview }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-dict-preview`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function applyDictImport(
  projectId: string,
  payload: {
    path: string
    mode?: SafeDictImportMode
    reuse_mtool?: boolean
    preview_token?: string
    file_fingerprint?: string
    project_fingerprint?: string
    sync_names?: boolean
    create_snapshot?: boolean
    pack_only?: boolean
  }
) {
  return apiRequest<{ result: DictImportResult; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-dict`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function fetchDictSnapshots(projectId: string) {
  return apiRequest<{ snapshots: DictSnapshotSummary[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/dict-snapshots`
  )
}

export interface DictRollbackResult {
  ok: boolean
  snapshot_id: string
  snapshot_path?: string
  imported_entries?: number
  preserved_locks?: number
  preserved_context_locks?: number
  snapshot_consumed?: boolean
  remaining_snapshots?: number
  mount_sync?: {
    action?: string
    synced?: boolean
    entries?: number
    error?: string
    reason?: string
  }
  [key: string]: unknown
}

export function rollbackDictImport(
  projectId: string,
  payload: { snapshot_id?: string; snapshot_path?: string; preserve_current_locks?: boolean } = {}
) {
  return apiRequest<{ result: DictRollbackResult; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-dict-rollback`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}
