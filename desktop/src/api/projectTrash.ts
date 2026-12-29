import { API_BASE, apiRequest, getApiToken, type ProjectSummary } from './client'

export interface TrashedProject extends ProjectSummary {
  trashed_at: number
}

export interface TrashMatch {
  trash_match?: 'exact' | 'similar'
  trash_projects?: Array<{ id: string; title: string; title_zh?: string; game_dir: string }>
}

export function fetchTrashedProjects() {
  return apiRequest<{ projects: TrashedProject[] }>('/api/projects/trash')
}

export function restoreTrashedProject(id: string, confirmSimilar = false) {
  return apiRequest<{ project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(id)}/restore`,
    { method: 'POST', body: JSON.stringify({ confirm_similar: confirmSimilar }) },
  )
}

export function getTrashCoverUrl(id: string, trashedAt: number) {
  const query = new URLSearchParams({ token: getApiToken(), v: String(trashedAt) })
  return `${API_BASE}/api/projects/${encodeURIComponent(id)}/trash-cover?${query}`
}
