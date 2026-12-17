import { apiRequest, type ProjectSummary } from './client'

export type NameLockKind = 'full_name' | 'short_name' | 'nickname' | 'honorific' | 'alias'

export interface NameLockItem {
  src: string
  dst: string
  kind: NameLockKind
  character: string
  locked: boolean
  source: string
  ambiguous_word?: boolean
  avoid_common_words?: string[]
  note?: string
  updated_at?: number
}

export interface NameConflictItem {
  src: string
  src_name: string
  expected: string
  actual: string
  kind: string
  speaker: string
  reason: string
}

export interface NameCandidateVariant {
  dst: string
  count: number
  source: string
  examples: Array<{ src: string; dst: string }>
}

export interface NameCandidateItem {
  src: string
  character: string
  kind: NameLockKind
  status: 'ready' | 'conflict' | 'needs_confirm' | 'pending_manual'
  source: string
  suggested_dst: string
  variants: NameCandidateVariant[]
  examples: Array<{ src: string; dst: string }>
  existing_lock: NameLockItem | null
}

export interface NameCandidateExtraction {
  path: string
  file_fingerprint: string
  encoding_format: string
  total_dict_entries: number
  known_names_count: number
  candidates: NameCandidateItem[]
  summary: {
    total: number
    ready: number
    conflict: number
    needs_confirm: number
    pending_manual: number
  }
}

export interface RetranslateSnapshotSummary {
  snapshot_id: string
  path: string
  label: string
  exported_at: number
  entries_count: number
  summary: Record<string, number>
}

export function fetchNameLocks(projectId: string) {
  return apiRequest<{ locks: NameLockItem[]; conflicts: NameConflictItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/name-locks`
  )
}

export function extractNameCandidates(projectId: string, path: string) {
  return apiRequest<{ extraction: NameCandidateExtraction }>(
    `/api/projects/${encodeURIComponent(projectId)}/name-locks-extract`,
    { method: 'POST', body: JSON.stringify({ path }) }
  )
}

export function confirmNameLocks(
  projectId: string,
  items: Array<Partial<NameLockItem> & { src: string; dst: string; unlock?: boolean }>,
  unlock = false
) {
  return apiRequest<{
    result: {
      confirmed: number
      locked_rejected: Array<{ src: string; current_dst: string; requested_dst: string; reason: string }>
      synced_chars: number
      synced_terms: number
      locks: NameLockItem[]
    }
  }>(`/api/projects/${encodeURIComponent(projectId)}/name-locks-confirm`, {
    method: 'POST',
    body: JSON.stringify({ items, unlock }),
  })
}

export function unlockNameLock(projectId: string, src: string, remove = false) {
  return apiRequest<{ result: { ok: boolean; src: string; removed: boolean; locks: NameLockItem[] } }>(
    `/api/projects/${encodeURIComponent(projectId)}/name-locks-unlock`,
    { method: 'POST', body: JSON.stringify({ src, remove }) }
  )
}

export function startPreserveNamesRetranslate(
  projectId: string,
  payload: {
    old_dict_path?: string
    keep_old_style?: boolean
    incremental?: boolean
    scope_scenes?: string[]
    scope_sources?: string[]
    reset_progress?: boolean
  } = {}
) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/retranslate-preserve-names`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function fetchRetranslateSnapshots(projectId: string) {
  return apiRequest<{ snapshots: RetranslateSnapshotSummary[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/retranslate-snapshots`
  )
}

export function rollbackRetranslateSnapshot(
  projectId: string,
  payload: { snapshot_id?: string; snapshot_path?: string } = {}
) {
  return apiRequest<{ result: Record<string, unknown>; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/retranslate-rollback`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}
