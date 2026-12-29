import { apiRequest, type ChineseLocalization } from './client'

interface InstallationReview {
  installation_id: string
  game_dir: string
  before?: ChineseLocalization
  after: ChineseLocalization
}

export interface ChineseMigrationPreview {
  preview_token: string
  project_count: number
  legacy_official_count: number
  changed_count: number
  projects: Array<{ project_id: string; name: string; legacy_mode: string; needs_review: boolean; installations: InstallationReview[] }>
  errors: Array<{ project_id: string; reason: string }>
}

export interface ChineseMigrationResult {
  migration_id: string
  updated: number
  conflicts: number
  items: Array<{ project_id: string; status: string; reason?: string }>
}

function request<T>(body: object) {
  return apiRequest<T>('/api/library/chinese-localization-migration', {
    method: 'POST', body: JSON.stringify(body),
  })
}

export const previewChineseMigration = () => request<ChineseMigrationPreview>({ action: 'preview' })
export const applyChineseMigration = (preview_token: string) => request<ChineseMigrationResult>({ action: 'apply', preview_token })
export const rollbackChineseMigration = (migration_id: string) => request<ChineseMigrationResult>({ action: 'rollback', migration_id })
