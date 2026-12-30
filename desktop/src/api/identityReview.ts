import { apiRequest, type ProjectSummary } from './client'

export interface StoreOrigin {
  site?: string
  value?: string
  kind?: string
  method?: string
  file?: string
  installation_id?: string
  source?: string
  external_id?: string
  release_id?: string
  url?: string
}

export interface ReleaseLink {
  relation?: 'same_release' | 'related'
  release_id?: string
  site?: string
  external_id?: string
  title?: string
  languages?: string[]
  url?: string
}

export interface StoreIdentity {
  id_sources?: Partial<Record<'rj_code' | 'steam_app_id', StoreOrigin>>
  release_links?: ReleaseLink[]
}

export interface IdentityReview extends StoreIdentity {
  installation: string
  old: string
  proposed: string
  can_repair: boolean
  can_undo: boolean
  file: string
  reason: string
  evidence: { site: string; value: string; file: string; kind?: string }[]
  project?: ProjectSummary
}

export function reviewIdentity(id: string, body: object = {}) {
  return apiRequest<IdentityReview>('/api/projects/' + encodeURIComponent(id) + '/review-identity', {
    method: 'POST', body: JSON.stringify(body),
  })
}
