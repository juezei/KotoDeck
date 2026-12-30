import { apiRequest } from './client'

export interface SaveBackupItem {
  id: string
  project_id: string
  project_name?: string
  created_at?: number | string
  note?: string
  file_count?: number
  size_bytes?: number
  zip_size?: number
  raw_size?: number
  auto?: boolean
  [key: string]: unknown
}

interface SaveScope {
  files_only?: boolean
  root_patterns?: string[]
}

export interface SaveDirCandidateItem extends SaveScope {
  path: string
  label?: string
  source?: string
  exists?: boolean
  file_count?: number
  size?: number
}

export interface SaveDirsInfo {
  primary?: string
  candidates?: Array<SaveDirCandidateItem | string>
  custom?: string
  [key: string]: unknown
}

export interface LlmProfile {
  id: string
  name: string
  protocol: string
  api_base: string
  api_key: string
  model: string
  temperature?: number
  batch_size?: number
  workers?: number
  timeout?: number
  custom_prompt?: string
}

export interface AppSettings {
  steamgriddb_api_key?: string
  engine: string
  protocol: string
  api_base: string
  api_key: string
  model: string
  temperature: number
  batch_size: number
  workers: number
  timeout: number
  custom_prompt: string
  llm_profiles: LlmProfile[]
  active_profile_id: string
  fallback_profile_id: string
  auto_font: boolean
  auto_mount_on_launch: boolean
  capture_missed: boolean
  font_family: string
  font_size: number
  save_backup_dir: string
  default_save_backup_dir?: string
  auto_backup_on_launch: boolean
  cloud_provider: string
  webdav_url: string
  webdav_user: string
  webdav_pass: string
  webdav_dir: string
  minimize_to_tray: boolean
  hotkey_ocr: string
  title_display_mode: 'zh_primary' | 'zh_only' | 'orig_primary' | 'orig_only' | string
  ui_language?: 'auto' | 'zh-CN' | 'en' | string
  auto_translate_titles: boolean
  update_repo: string
  update_channel: 'stable' | 'beta' | string
  update_proxy_prefix: string
  auto_check_update: boolean
  [key: string]: unknown
}

export interface ProviderPreset {
  id?: string
  label?: string
  name?: string
  protocol?: string
  api_base: string
  model?: string
  default_model?: string
  need_key?: boolean
  [key: string]: unknown
}

export interface LocalLlmService {
  name: string
  protocol: string
  api_base: string
  models?: string[]
  [key: string]: unknown
}

// --- 存档相关 ---

export function fetchSaves(projectId = '') {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
  return apiRequest<{ vault_dir: string; backups: SaveBackupItem[] }>(`/api/saves${qs}`)
}

export function fetchProjectSaveDirs(projectId: string) {
  return apiRequest<SaveDirsInfo>(`/api/projects/${encodeURIComponent(projectId)}/save-dirs`)
}

export function updateProjectSaveDir(projectId: string, saveDir: string) {
  return apiRequest<{ result: SaveDirsInfo }>(
    `/api/projects/${encodeURIComponent(projectId)}/save-dir`,
    { method: 'POST', body: JSON.stringify({ save_dir: saveDir }) }
  )
}

export function createSaveBackup(projectId: string, note = '', saveDir = '') {
  return apiRequest<{ backup: SaveBackupItem }>('/api/saves/backup', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, note, save_dir: saveDir }),
  })
}

export interface SaveRestorePreview extends SaveScope {
  preview_token?: string
  mode: 'merge' | 'replace'
  target_dir: string
  total_files: number
  total_bytes: number
  unsafe_skipped: number
  existing_files: number
  will_add: string[]
  will_overwrite: string[]
  will_delete: string[]
  requires_confirm: boolean
}

export function previewSaveRestore(
  snapId: string,
  targetProjectId: string,
  mode: 'merge' | 'replace' = 'merge',
  targetDir = ''
) {
  return apiRequest<{ preview: SaveRestorePreview }>('/api/saves/restore-preview', {
    method: 'POST',
    body: JSON.stringify({
      snap_id: snapId,
      target_project_id: targetProjectId,
      target_dir: targetDir,
      mode,
    }),
  })
}

export function restoreSaveBackup(
  snapId: string,
  targetProjectId: string,
  options: {
    mode?: 'merge' | 'replace'
    confirm_replace?: boolean
    preview_token?: string
    target_dir?: string
    safety_backup?: boolean
  } = {}
) {
  return apiRequest<{ result: Record<string, unknown> }>('/api/saves/restore', {
    method: 'POST',
    body: JSON.stringify({
      snap_id: snapId,
      target_project_id: targetProjectId,
      target_dir: options.target_dir || '',
      safety_backup: options.safety_backup ?? true,
      mode: options.mode || 'merge',
      confirm_replace: options.confirm_replace === true,
      preview_token: options.preview_token,
    }),
  })
}

export function deleteSaveBackup(snapId: string, syncDelete = false) {
  return apiRequest<{ result: unknown }>('/api/saves/delete', {
    method: 'POST',
    body: JSON.stringify({ snap_id: snapId, sync_delete: syncDelete }),
  })
}

export function openSavesVault() {
  return apiRequest<{ result: { opened: string } }>('/api/saves/open-vault', {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export interface SaveSyncResult {
  uploaded: string[]
  downloaded: string[]
  warnings?: string[]
  local_total?: number
  remote_total?: number
}

export interface CloudSaveFile {
  path: string
  filename: string
  size: number
  etag?: string | null
}

export function fetchCloudSaves(projectId: string) {
  return apiRequest<{ files: CloudSaveFile[] }>('/api/saves/cloud/list', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId }),
  })
}

export function deleteCloudSave(projectId: string, file: CloudSaveFile) {
  return apiRequest<{ result: { deleted: string } }>('/api/saves/cloud/delete', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, filename: file.path, etag: file.etag || undefined }),
  })
}

export function syncSavesCloud(projectId = '', direction: 'both' | 'upload' | 'download' = 'both') {
  return apiRequest<{ result: SaveSyncResult }>('/api/saves/cloud/sync', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, direction }),
  })
}

export function testCloudConnection(cfg: Partial<AppSettings> = {}) {
  return apiRequest<{ ok?: boolean; message?: string; error?: string }>('/api/saves/cloud/test', {
    method: 'POST',
    body: JSON.stringify(cfg),
  })
}

// --- 设置、大模型与更新 ---

export function fetchSettings() {
  return apiRequest<{ settings: AppSettings }>('/api/settings')
}

export function saveSettings(patch: Partial<AppSettings>) {
  return apiRequest<{ settings: AppSettings }>('/api/settings', {
    method: 'POST',
    body: JSON.stringify(patch),
  })
}

export function fetchLlmPresets() {
  return apiRequest<{ presets: Record<string, ProviderPreset> | ProviderPreset[] }>('/api/llm/presets')
}

export function detectLocalLlm() {
  return apiRequest<{ services: LocalLlmService[] }>('/api/llm/detect-local')
}

export function fetchLlmModels(cfg: { protocol?: string; api_base?: string; api_key?: string }) {
  return apiRequest<{ models: string[] }>('/api/llm/models', {
    method: 'POST',
    body: JSON.stringify(cfg),
  })
}

export function testLlmConnection(cfg: {
  protocol?: string
  api_base?: string
  api_key?: string
  model?: string
  timeout?: number
}) {
  return apiRequest<{ ok?: boolean; ms?: number; latency_ms?: number; reply?: string; error?: string }>(
    '/api/test-llm',
    { method: 'POST', body: JSON.stringify(cfg) }
  )
}

export function saveLlmProfile(profile: Partial<LlmProfile>, activate = false) {
  return apiRequest<{ profile: LlmProfile; settings: AppSettings }>('/api/llm/profiles', {
    method: 'POST',
    body: JSON.stringify({ action: 'save', profile, activate }),
  })
}

export function activateLlmProfile(id: string) {
  return apiRequest<{ settings: AppSettings }>('/api/llm/profiles', {
    method: 'POST',
    body: JSON.stringify({ action: 'activate', id }),
  })
}

export function deleteLlmProfile(id: string) {
  return apiRequest<{ settings: AppSettings }>('/api/llm/profiles', {
    method: 'POST',
    body: JSON.stringify({ action: 'delete', id }),
  })
}

export interface UpdateCheckResult {
  has_update?: boolean
  current_version?: string
  latest_version?: string
  channel?: string
  notes?: string
  release_notes?: string
  download_url?: string
  asset_name?: string
  asset_kind?: string
  sha256?: string
  release_url?: string
  published_at?: string
  is_frozen?: boolean
  error?: string
}

export function fetchUpdateInfo() {
  return apiRequest<{ version: string; is_frozen: boolean }>('/api/update/info')
}

export function checkUpdate(payload: {
  current_version?: string
  update_channel?: string
  update_proxy_prefix?: string
  update_repo?: string
} = {}) {
  return apiRequest<UpdateCheckResult>('/api/update/check', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function applyUpdate(payload: { download_url: string; sha256?: string }) {
  return apiRequest<{ task_id: string }>('/api/update/apply', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
