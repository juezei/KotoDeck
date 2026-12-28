import { apiRequest, type ProjectSummary } from './client'

export interface IdentityReview {
  installation: string
  old: string
  proposed: string
  can_repair: boolean
  can_undo: boolean
  file: string
  reason: string
  evidence: { site: string; value: string; file: string }[]
  project?: ProjectSummary
}

export function reviewIdentity(id: string, body: object = {}) {
  return apiRequest<IdentityReview>('/api/projects/' + encodeURIComponent(id) + '/review-identity', {
    method: 'POST', body: JSON.stringify(body),
  })
}
