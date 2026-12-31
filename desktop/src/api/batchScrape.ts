import { apiRequest, type TitleProvenance } from './client'
import type { CoverAsset } from './projectCovers'
import type { StoreIdentity } from './identityReview'
import { coverSearchBody } from './coverLayout'

export interface BatchCoverReportItem {
  project_id: string
  name: string
  cover_status?: 'ready' | 'applied' | 'no_result' | 'needs_review' | 'channel_unavailable' | 'download_failed' | 'invalid_image' | 'manual_protected' | 'existing'
  cover_reason?: string
  cover_source_errors?: Record<string, string>
}

export interface CatalogConflict {
  id: string
  canonical_title: string
  conflicts: Array<{ source: string; external_ids: string[]; other_work_ids: string[] }>
}

export function fetchCatalogConflicts() {
  return apiRequest<{ conflicts: CatalogConflict[] }>('/api/library/catalog/conflicts')
}

export interface ScrapeCandidate extends TitleProvenance, CoverAsset, StoreIdentity {
  source: string
  external_id: string
  steam_app_id?: string
  external_ids?: Record<string, string>
  title_zh: string
  original_title: string
  developer: string
  rj_code: string
  cover_lookup_token?: string
  aliases: string[]
  relation: 'same' | 'uncertain' | 'conflict'
  score: number
  reasons: string[]
}

export interface BatchScrapePreviewItem extends BatchCoverReportItem {
  elapsed_ms?: number
  requests_by_host?: Record<string, number>
  status: 'ready' | 'needs_confirm' | 'skipped' | 'failed'
  reason: string
  selected?: ScrapeCandidate
  proposed: Record<string, unknown>
  cover_url: string
  candidates: ScrapeCandidate[]
  conflicts: ScrapeCandidate[]
}

export interface BatchScrapePreviewResult {
  timing?: { count: number; total_ms: number; p50_ms: number | null; p95_ms: number | null }
  total: number
  ready: number
  needs_confirm: number
  skipped: number
  failed: number
  cancelled: boolean
  source_errors?: Record<string, string>
  items: BatchScrapePreviewItem[]
  title_report?: TitleBatchReport
}

export interface TitleBatchReport {
  matched: number
  needs_confirm: number
  blank: number
  items: Array<{ project_id: string; name: string; status: 'matched' | 'needs_confirm' | 'blank'; reason: string }>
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
    body: coverSearchBody(payload),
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
      details: Array<BatchCoverReportItem & { status: string; reason?: string }>
      title_report?: TitleBatchReport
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
