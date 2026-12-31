import { apiRequest, type ProjectSummary } from './client'
import type { ScrapeCandidate } from './batchScrape'
import { coverSearchBody } from './coverLayout'
import type { SaveBackupItem } from './system'
import type { TrashMatch } from './projectTrash'

export interface SmartCollectionItem {
  id: string
  name: string
  builtin: boolean
  rules: Record<string, unknown>
  count: number
  project_ids: string[]
}

export interface SaveTimelineItem extends SaveBackupItem {
  kind: 'manual' | 'auto_launch' | 'auto_exit' | 'safety' | 'upgrade' | 'auto' | string
  date: string
  time_str: string
  delta_bytes: number
}

export interface SaveTimelineGroup {
  date: string
  count: number
  items: SaveTimelineItem[]
}

export function fetchSmartCollections() {
  return apiRequest<{ collections: SmartCollectionItem[] }>('/api/library/collections')
}

export function saveSmartCollection(name: string, rules: Record<string, unknown>, id = '') {
  return apiRequest<{ collection: SmartCollectionItem; collections: SmartCollectionItem[] }>(
    '/api/library/collections',
    { method: 'POST', body: JSON.stringify({ action: 'save', id, name, rules }) }
  )
}

export function deleteSmartCollection(id: string) {
  return apiRequest<{ result: { ok: boolean; deleted: string }; collections: SmartCollectionItem[] }>(
    '/api/library/collections',
    { method: 'POST', body: JSON.stringify({ action: 'delete', id }) }
  )
}

export function batchOrganizeLibrary(payload: {
  project_ids: string[]
  add_tags?: string[]
  remove_tags?: string[]
  favorite?: boolean
  play_status?: string
  translation_mode?: string
}) {
  return apiRequest<{ result: { ok: boolean; updated: number; projects: ProjectSummary[] } }>(
    '/api/library/batch-organize',
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function migrateProjectDir(payload: {
  project_id: string
  new_game_dir: string
  mode: 'relocate' | 'move'
  install_id?: string
}) {
  return apiRequest<{
    result: { ok: boolean; mode: string; old_dir: string; new_dir: string; exe_path: string }
    project: ProjectSummary
  }>('/api/library/migrate-dir', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function fetchSaveTimeline(projectId = '') {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
  return apiRequest<{ vault_dir: string; total: number; groups: SaveTimelineGroup[] }>(`/api/saves/timeline${qs}`)
}

export function autoFillLibraryCovers() {
  return apiRequest<{
    result: { filled: number; zh_detected?: number; titles_fixed?: number }
    projects: ProjectSummary[]
  }>('/api/library/auto-fill-covers', { method: 'POST', body: JSON.stringify({}) })
}

export function setProjectCoverData(projectId: string, payload: Partial<import('./projectCovers').CoverAsset> & {
  data_b64?: string; cover_url?: string; source?: string; external_id?: string; cover_lookup_token?: string
}) {
  return apiRequest<{ result: { cover: string }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/cover`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function captureProjectCover(projectId: string) {
  return apiRequest<{ result: { cover?: string; cancelled?: boolean }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/capture-cover`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function openProjectDirectory(projectId: string) {
  return apiRequest<{ ok: boolean }>(`/api/projects/${encodeURIComponent(projectId)}/open-dir`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function openProjectSaveDir(projectId: string, path = '') {
  return apiRequest<{ result: { opened: string; exact: boolean } }>('/api/saves/open-dir', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, path }),
  })
}

export interface TranslateTitlesResult {
  total: number
  updated: number
  covers_updated?: number
  search_titles_updated?: number
  needs_confirm?: number
  needs_confirm_items?: Array<{
    project_id: string
    name: string
    status: 'needs_confirm'
    reason: string
    proposed: Record<string, unknown>
    cover_url: string
    candidates: ScrapeCandidate[]
    conflicts: ScrapeCandidate[]
  }>
  skipped: number
  failed: number
  retryable_ids?: string[]
  outcomes?: Record<string, number>
  timing?: import('./batchScrape').BatchTiming
  details?: import('./batchScrape').BatchCoverReportItem[]
  title_report?: import('./batchScrape').TitleBatchReport
  dlsite_bg_upgrade_scheduled?: boolean
  items: Array<{ project_id: string; title_zh: string; source: string }>
}

export interface BatchOpenItem {
  game_dir: string
  engine?: string
  attach_to_project_id?: string
  candidate_revision?: string
  force_new?: boolean
  allow_generic?: boolean
}

export interface PendingMergeConfirmation {
  game_dir: string
  name: string
  engine: string
  match_type: string
  confidence: number
  title_similarity: number
  reason: string
  matched_project_id: string
  matched_project_name: string
  matched_project?: ProjectSummary | null
  candidate_projects?: ProjectSummary[]
}

export interface BatchOpenResult {
  imported: number
  merged: number
  skipped?: number
  failed: number
  errors: Array<{ game_dir: string; error: string; trashed_project_id?: string }>
  trash_hints?: Array<TrashMatch & { game_dir: string }>
  pending_confirmations?: PendingMergeConfirmation[]
  touched_ids?: string[]
  projects: ProjectSummary[]
}

export function batchOpenProjects(payload: {
  items: BatchOpenItem[]
  auto_group_versions?: boolean
  allow_generic?: boolean
}) {
  return apiRequest<BatchOpenResult>('/api/library/batch-open', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function translateLibraryTitles(payload: {
  project_ids?: string[]
  only_requested_projects?: boolean
  force?: boolean
  use_online_db?: boolean
  allow_machine_translate?: boolean
  bing_cover_fallback?: boolean
  fill_search_title_zh?: boolean
} = {}) {
  return apiRequest<{ result: TranslateTitlesResult; projects: ProjectSummary[] }>(
    '/api/library/translate-titles',
    { method: 'POST', body: coverSearchBody(payload) }
  )
}

const REAL_ZH_RE = /[\u4e00-\u9fff]/
const KANA_RE = /[\u3040-\u30ff]/

export function hasRealChineseTitle(title?: string | null): boolean {
  const s = (title || '').trim()
  return Boolean(s && REAL_ZH_RE.test(s) && !KANA_RE.test(s))
}
