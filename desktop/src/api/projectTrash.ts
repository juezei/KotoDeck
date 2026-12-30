import { API_BASE, apiRequest, getApiToken, type ProjectSummary } from './client'

export interface TrashedProject extends ProjectSummary {
  trashed_at: number
  trash_revision: string
  purge_started?: boolean
}

export interface TrashBatchItem {
  project_id: string
  trash_revision: string
  confirm_similar?: boolean
}

export type TrashBatchAction = 'batch-restore' | 'permanent-delete'

export type TrashBatchResult = {
  project_id: string
} & ({ ok: true; project?: ProjectSummary } | {
  ok: false
  error: string
  code: string
  retryable: boolean
  purge_started?: boolean
  conflicting_project_id?: string
  conflicting_projects?: Array<{ id: string; name: string; game_dir: string }>
})

export interface TrashMatch {
  trash_match?: 'exact' | 'similar'
  trash_projects?: Array<{ id: string; title: string; title_zh?: string; game_dir: string }>
}

export function fetchTrashedProjects() {
  return apiRequest<{ projects: TrashedProject[] }>('/api/projects/trash')
}

export function restoreTrashedProject(id: string, confirmSimilar = false, revision?: string) {
  return apiRequest<{ project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(id)}/restore`,
    { method: 'POST', body: JSON.stringify({ confirm_similar: confirmSimilar, trash_revision: revision }) },
  )
}

export function applyTrashBatch(action: TrashBatchAction, items: TrashBatchItem[]) {
  return apiRequest<{ results: TrashBatchResult[]; succeeded: number; failed: number }>(
    `/api/projects/trash/${action}`,
    { method: 'POST', body: JSON.stringify({ items, confirm_permanent_delete: action === 'permanent-delete' }) },
  )
}

export function getTrashCoverUrl(id: string, trashedAt: number) {
  const query = new URLSearchParams({ token: getApiToken(), v: String(trashedAt) })
  return `${API_BASE}/api/projects/${encodeURIComponent(id)}/trash-cover?${query}`
}
