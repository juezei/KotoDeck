import { apiRequest, type ProjectSummary } from './client'

export interface MountSyncResult {
  action: 'not_mounted' | 'remounted' | 'unmounted' | 'up_to_date' | 'skipped' | 'failed' | string
  synced: boolean
  entries?: number
  removed?: string[]
  error?: string
  reason?: string
  operation?: 'remount' | 'unmount' | string
  game_dir?: string
  installation_id?: string
}

export interface TranslationPackItem {
  id: string
  name: string
  author: string
  source: string
  target_version: string
  file_digest: string
  file_name: string
  kind: 'dict_json' | 'ntpack' | 'workspace_snapshot' | string
  entries_count: number
  matched_extracted_count?: number
  extra_entries_count?: number
  skipped_invalid?: number
  note?: string
  created_at: number
  updated_at: number
  active: boolean
}

export function fetchTranslationPacks(projectId: string) {
  return apiRequest<{ active_pack_id: string; packs: TranslationPackItem[]; has_baseline?: boolean }>(
    `/api/projects/${encodeURIComponent(projectId)}/packs`
  )
}

export function addTranslationPack(
  projectId: string,
  payload: {
    mode?: 'file' | 'workspace'
    path?: string
    name?: string
    author?: string
    source?: string
    target_version?: string
    note?: string
    activate?: boolean
  }
) {
  return apiRequest<{
    result: { pack: TranslationPackItem; activated?: { mount_sync?: MountSyncResult } | null }
    project: ProjectSummary
  }>(
    `/api/projects/${encodeURIComponent(projectId)}/packs-add`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function activateTranslationPack(projectId: string, packId: string) {
  return apiRequest<{
    result: {
      ok: boolean
      pack_id: string
      pack_name: string
      previous_pack_id: string
      applied_entries: number
      preserved_manual: number
      cache_size: number
      mount_sync?: MountSyncResult
    }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/packs-activate`, {
    method: 'POST',
    body: JSON.stringify({ pack_id: packId }),
  })
}

export function deactivateTranslationPack(projectId: string, packId: string) {
  return apiRequest<{
    result: {
      ok: boolean
      previous_pack_id: string
      baseline_restored?: boolean
      preserved_manual: number
      cache_size: number
      mount_sync?: MountSyncResult
    }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/packs-deactivate`, {
    method: 'POST',
    body: JSON.stringify({ pack_id: packId }),
  })
}

export function updateTranslationPack(
  projectId: string,
  payload: {
    pack_id: string
    name?: string
    author?: string
    source?: string
    target_version?: string
    note?: string
  }
) {
  return apiRequest<{ pack: TranslationPackItem; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/packs-update`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function deleteTranslationPack(projectId: string, packId: string) {
  return apiRequest<{
    result: { ok: boolean; deleted: string; was_active: boolean; baseline_restored?: boolean; cache_size?: number; mount_sync?: MountSyncResult }
    project: ProjectSummary
  }>(
    `/api/projects/${encodeURIComponent(projectId)}/packs-delete`,
    { method: 'POST', body: JSON.stringify({ pack_id: packId }) }
  )
}
