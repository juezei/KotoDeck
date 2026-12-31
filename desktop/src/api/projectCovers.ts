import { apiRequest, type ProjectSummary } from './client'
import { coverSearchBody } from './coverLayout'

export interface CoverAsset {
  cover_url: string
  cover_source?: string
  cover_external_id?: string
  cover_role?: string
  cover_release_id?: string
  cover_edition_title?: string
  cover_language?: string
  cover_title_visible?: boolean
  cover_width?: number | null
  cover_height?: number | null
  cover_reason?: string
}

export function updateCover(projectId: string, payload: { action: 'restore_auto' | 'bind_steamgriddb'; game_id?: string }) {
  return apiRequest<{ project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/cover`,
    { method: 'POST', body: payload.action === 'restore_auto' ? coverSearchBody(payload) : JSON.stringify(payload) },
  )
}
