import { apiRequest } from './client'

export interface OcrBox {
  x1: number
  y1: number
  x2: number
  y2: number
}

export interface OcrRegionItem {
  id: string
  name: string
  box: OcrBox
  created_at?: number
  updated_at?: number
}

type CacheSource = 'manual' | 'project' | 'ocr'

export interface LiveOcrTickResponse {
  ok: boolean
  status: 'translated' | 'unchanged' | 'stabilizing' | 'paused_unfocused' | 'empty' | 'error' | string
  reason_code?: string
  paused_unfocused?: boolean
  stable_count?: number
  required_stable?: number
  region_id?: string
  region_name?: string
  engine?: string
  src?: string
  dst?: string
  cache_hit?: boolean
  cache_source?: CacheSource
  source?: string
  history_id?: string
  ts?: number
  warning?: string
  error?: string
  last?: LiveOcrTickResponse
}

export interface OcrHistoryItem {
  id: string
  ts: number
  region_id: string
  region_name: string
  src: string
  dst: string
  cache_hit: boolean
  cache_source?: CacheSource
  source: string
  corrected?: boolean
}

export function fetchOcrRegions(projectId: string) {
  return apiRequest<{ active_region_id: string; regions: OcrRegionItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-regions`
  )
}

export function pickAndSaveOcrRegion(projectId: string, name = '') {
  return apiRequest<{
    ok: boolean
    cancelled?: boolean
    region?: OcrRegionItem
    active_region_id?: string
    regions?: OcrRegionItem[]
  }>(`/api/projects/${encodeURIComponent(projectId)}/ocr-regions`, {
    method: 'POST',
    body: JSON.stringify({ action: 'pick', name, activate: true }),
  })
}

export function activateOcrRegion(projectId: string, regionId: string) {
  return apiRequest<{ ok: boolean; active_region_id: string; regions: OcrRegionItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-regions`,
    { method: 'POST', body: JSON.stringify({ action: 'activate', id: regionId }) }
  )
}

export function deleteOcrRegion(projectId: string, regionId: string) {
  return apiRequest<{ ok: boolean; active_region_id: string; regions: OcrRegionItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-regions`,
    { method: 'POST', body: JSON.stringify({ action: 'delete', id: regionId }) }
  )
}

export function runLiveOcrTick(
  projectId: string,
  payload: {
    region_id?: string
    require_focus?: boolean
    stable_frames?: number
    engine?: string
    reset?: boolean
  } = {}
) {
  return apiRequest<LiveOcrTickResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-tick`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function searchOcrHistory(projectId: string, query = '', regionId = '', limit = 60) {
  const qs = new URLSearchParams({ limit: String(limit) })
  if (query.trim()) qs.set('q', query.trim())
  if (regionId) qs.set('region_id', regionId)
  return apiRequest<{ total: number; items: OcrHistoryItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-history?${qs.toString()}`
  )
}

export function correctOcrEntry(projectId: string, src: string, dst: string, regionId = '') {
  return apiRequest<{ ok: boolean; src: string; dst: string; locked: boolean; history_updated: number }>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr-correct`,
    { method: 'POST', body: JSON.stringify({ src, dst, region_id: regionId }) }
  )
}
