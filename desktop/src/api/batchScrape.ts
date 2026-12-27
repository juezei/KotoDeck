import { apiRequest, type TitleProvenance } from './client'

export interface CatalogConflict {
  id: string
  canonical_title: string
  conflicts: Array<{ source: string; external_ids: string[]; other_work_ids: string[] }>
}

export function fetchCatalogConflicts() {
  return apiRequest<{ conflicts: CatalogConflict[] }>('/api/library/catalog/conflicts')
}

export interface ScrapeCandidate extends TitleProvenance {
  source: string
  external_id: string
  steam_app_id?: string
  external_ids?: Record<string, string>
  title_zh: string
  original_title: string
  developer: string
  rj_code: string
  cover_url: string
  aliases: string[]
  relation: 'same' | 'uncertain' | 'conflict'
  score: number
  reasons: string[]
}

export interface BatchScrapePreviewItem {
  project_id: string
  name: string
  status: 'ready' | 'needs_confirm' | 'skipped' | 'failed'
  reason: string
  selected?: ScrapeCandidate
  proposed: Record<string, unknown>
  cover_url: string
  candidates: ScrapeCandidate[]
  conflicts: ScrapeCandidate[]
}

export interface BatchScrapePreviewResult {
  total: number
  ready: number
  needs_confirm: number
  skipped: number
  failed: number
  cancelled: boolean
  source_errors?: Record<string, string>
  items: BatchScrapePreviewItem[]
}

export interface BatchScrapeHistoryItem {
  batch_id: string
  created_at: number
  count: number
  undone: boolean
  undone_at: number
}

export function previewBatchScrape(payload: {
  only_missing?: boolean
  apply_cover?: boolean
  sources?: string[]
  project_ids?: string[]
} = {}) {
  return apiRequest<{ preview: BatchScrapePreviewResult }>('/api/library/batch-scrape/preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function applyBatchScrape(payload: {
  items: Array<{ project_id: string; candidate: ScrapeCandidate }>
  apply_cover?: boolean
}) {
  return apiRequest<{
    result: {
      batch_id: string
      total: number
      updated: number
      skipped: number
      failed: number
      details: Array<Record<string, unknown>>
    }
  }>('/api/library/batch-scrape/apply', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function fetchBatchScrapeHistory() {
  return apiRequest<{ history: BatchScrapeHistoryItem[] }>('/api/library/batch-scrape/history')
}

export function undoBatchScrape(batchId = '') {
  return apiRequest<{ result: { ok: boolean; batch_id: string; restored: number; reason?: string } }>(
    '/api/library/batch-scrape/undo',
    {
      method: 'POST',
      body: JSON.stringify({ batch_id: batchId }),
    }
  )
}
