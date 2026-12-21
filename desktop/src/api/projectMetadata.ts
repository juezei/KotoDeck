import { apiRequest, type ProjectSummary } from './client'

export interface MetadataCandidate {
  source: 'local' | 'dlsite' | 'bangumi' | 'vndb' | string
  external_id: string
  rj_code?: string
  title_zh?: string
  original_title?: string
  canonical_title?: string
  developer?: string
  aliases?: string[]
  cover_url?: string
  relation?: 'same' | 'uncertain' | 'conflict' | string
  match_score?: number
}

export function searchProjectMetadata(
  projectId: string,
  payload: { query?: string; rj_code?: string; sources?: string[] }
) {
  return apiRequest<{
    results: MetadataCandidate[]
    errors: Record<string, string>
    query: string
    rj_code: string
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-search`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function applyProjectMetadata(
  projectId: string,
  payload: MetadataCandidate & { apply_cover?: boolean }
) {
  return apiRequest<{
    result: { ok: boolean; cover?: string; cover_error?: string }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-apply`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface LibraryAnalytics {
  year: number
  available_years: number[]
  overview: {
    total_games: number
    total_play_seconds: number
    total_launches: number
    translated_games: number
    covered_games: number
    missing_meta_games: number
    active_days: number
    longest_streak: number
    peak_day: string
    peak_day_seconds: number
  }
  status_counts: Record<string, number>
  engine_counts: Record<string, number>
  top_played: Array<{
    id: string
    title: string
    original_title: string
    engine: string
    play_seconds: number
    launch_count: number
    play_status: string
    last_played_at: number
    has_cover: boolean
    cover_url: string
  }>
  heatmap: Array<{
    date: string
    seconds: number
    level: number
  }>
}

export function fetchLibraryAnalytics(year?: number) {
  const qs = year ? `?year=${encodeURIComponent(String(year))}` : ''
  return apiRequest<LibraryAnalytics>(`/api/library/analytics${qs}`)
}

export function startBatchScrape(payload: {
  only_missing?: boolean
  apply_cover?: boolean
  sources?: string[]
  project_ids?: string[]
} = {}) {
  return apiRequest<{ task_id: string }>('/api/library/batch-scrape', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
