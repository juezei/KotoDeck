import type { WolfSummary } from './wolf'
import type { StoreIdentity } from './identityReview'

const DEFAULT_API_HOST = '127.0.0.1'
const DEFAULT_API_PORT = 8765

export const API_BASE: string =
  import.meta.env?.VITE_API_BASE || `http://${DEFAULT_API_HOST}:${DEFAULT_API_PORT}`

let cachedToken = ''

export interface HandshakeResponse {
  service: string
  version: string
  ok: boolean
  token?: string
}

export type ChineseLocalizationSource = 'official' | 'community' | 'machine' | 'unknown'

export interface ChineseLocalization {
  has_chinese: boolean | null
  source: ChineseLocalizationSource
  comparison_state?: 'present' | 'absent' | 'pending' | 'unknown'
  manual_source?: ChineseLocalizationSource | null
  manual_evidence?: string | string[]
  verified: boolean
  reviewed?: boolean
  reason: string
  evidence: string[]
}

export interface InstallationItem {
  id: string
  game_dir: string
  exe_path?: string
  engine?: string
  version?: string
  edition?: string
  platform?: string
  label?: string
  custom_label?: string
  build_ts?: number
  build_date?: string
  tech_badge?: string
  source_hint?: string
  is_newest_build?: boolean
  dir_exists?: boolean
  added_at?: number
  chinese_localization?: ChineseLocalization
}

export interface ExtractionSummary {
  retained?: boolean
  state: 'partial' | 'script' | 'dictionary' | 'ocr'
  scripts: number
  dialogues: number
  choices: number
  dictionary: number
  ui?: number
  reason: string
}

export interface TitleProvenance {
  title_zh_kind?: string
  title_zh_source?: string
  title_zh_locale?: string
  title_zh_evidence?: Array<{ source?: string; external_id?: string; locale?: string }>
}

export interface TitleUsageEvidence {
  collected?: boolean
  mirror_keys?: string[]
  category?: 'guide' | 'review' | 'translation' | 'discussion'
  locale?: string
  excerpt?: string
  url?: string
  origin_url?: string
  repost?: boolean
}

export interface TitleCandidate {
  id: string
  text: string
  original_text: string
  source: string
  language: string
  edition: string
  external_id: string
  release_id: string
  kind: string
  relation: 'same' | 'uncertain' | 'conflict'
  reason: string
  confirmed: boolean
  usage_evidence?: TitleUsageEvidence[]
  usage_revision?: string
  searched_release_id?: string
}

export interface CoverageSummary {
  by_kind?: Record<string, number>
  unity_text?: { unique: number; xunity: number; mtool: number; text_asset: number }
  total_positions?: number
  audit_missed?: number
  audit_note?: string
  gaps?: { kind: string; file?: string; reason?: string; count?: number; line?: number; sample?: string }[]
  added_characters?: number
  added_sources?: number
  dialogue: number
  narration: number
  choices: number
  system: number
  continuation: number
  messages: number
  ui: number
  unknown_speaker?: number
  unknown_samples?: {file: string; position: string; name: string}[]
  missed: number | null
  actors: Record<string, number>
  by_speaker?: Record<string, number>
  speaker_names?: Record<string, string>
  source_counts: Record<string, number>
  scripts?: number
  compiled?: number
  read?: number
  failed?: number
  failures?: {file: string; reason: string}[]
  recovered?: string[]
  unread?: {file: string; reason: string}[]
  excluded?: string[]
  differences?: {file: string; text: string; reason: string}[]
  samples?: unknown[]
  scan?: Record<string, unknown>
}

export interface ProjectSummary extends TitleProvenance, StoreIdentity {
  id: string
  work_group_id?: string
  candidate_version?: string
  candidate_revision?: string
  name: string
  title_zh?: string
  title_zh_confirmed?: boolean
  title_zh_revision?: string
  title_machine_review?: boolean
  title_candidates?: TitleCandidate[]
  search_title_zh?: string
  original_title?: string
  developer?: string
  aliases?: string[]
  rj_code?: string
  steam_app_id?: string
  installations?: InstallationItem[]
  extraction_undo_token?: string
  active_installation_id?: string
  version_count?: number
  engine: string
  game_dir: string
  total_lines?: number
  translated_lines?: number
  play_seconds?: number
  hook_installed?: boolean
  mount_block_reason?: string
  play_status?: 'unplayed' | 'playing' | 'completed' | 'dropped' | string
  translation_mode?: 'auto' | 'pack_only' | string
  chinese_detect_reason?: string
  chinese_localization?: ChineseLocalization | null
  has_external_translation?: boolean
  external_translation_hint?: string
  display_verified?: boolean
  active_pack_id?: string
  active_pack_name?: string
  launch_args?: string
  backup_on_exit?: boolean | null
  cache_size?: number
  locked_count?: number
  last_extract_at?: number
  last_extract_reason?: string
  internal_title?: string
  coverage_summary?: CoverageSummary
  extraction_summary?: ExtractionSummary
  wolf_summary?: WolfSummary
  total_unique?: number
  translated?: number
  existing_chinese?: number
  missing?: number
  has_mtool?: boolean
  mtool_excluded?: boolean
  update_added?: number
  update_changed?: number
  update_removed?: number
  note?: string
  cover?: string
  has_cover?: boolean
  cover_is_icon?: boolean
  cover_source?: string
  cover_manually_cleared?: boolean
  steamgriddb_game_id?: string
  release_id?: string
  external_ids?: Record<string, string>
  cover_contain?: boolean
  cover_evidence?: { source: string; external_id: string; release_id: string; edition?: string; role: string; language: string;
    width: number; height: number; sha256: string; reason: string; method: string; title_regions?: number[][] }
  auth_cover_checked_at?: number
  updated_at?: number
  favorite?: boolean
  tags?: string[]
  [key: string]: unknown
}

export function getProjectTotalLines(p?: ProjectSummary | null): number {
  return Number(p?.total_unique ?? p?.total_lines ?? 0)
}

export function getProjectTranslatedLines(p?: ProjectSummary | null): number {
  return Number(p?.existing_chinese ?? p?.translated ?? p?.translated_lines ?? 0)
}

export function comparisonLabel(p: ProjectSummary) {
  if (p.wolf_summary?.retained || p.existing_chinese == null || p.missing == null) return ''
  if (!p.existing_chinese && !p.missing && !getProjectTotalLines(p) && !p.update_removed) return ''
  const added = p.update_added == null ? '' : '更新新增 ' + p.update_added + ' 条 · '
  return '已有中文 ' + p.existing_chinese + ' 条 · ' + added + '待补 ' + p.missing + ' 条'
}

/** 提取和导出按全部原文计数，翻译进度只统计可送翻原文。 */
export function getTranslationProgress(p: ProjectSummary, liveDone = 0) {
  const wolf = p.engine === 'wolf' ? p.wolf_summary : undefined
  const extracted = getProjectTotalLines(p)
  const total = wolf?.retained ? 0 : wolf?.translation_total ?? Math.max(0, extracted - (wolf?.skipped_localized ?? 0))
  const covered = wolf?.translation_covered ?? getProjectTranslatedLines(p)
  const done = Math.min(total, Math.max(covered, liveDone))
  const ratio = total ? done / total : -1
  const pct = ratio === 1 ? 100 : Math.min(99, Math.round(Math.max(0, ratio) * 100))
  let status = ''
  if (wolf?.retained) status = '旧快照'
  else if (wolf && !extracted) status = '0 句'
  else if (wolf && !total) status = '无需翻译'
  return { total, done, ratio, pct, status }
}

export function getApiToken(): string {
  return cachedToken
}

/** 轮询等待本地 Python 后端就绪并完成回环 Token 握手 */
export async function waitForBackendReady(timeoutMs = 10000): Promise<HandshakeResponse> {
  const deadline = Date.now() + timeoutMs
  let lastError: unknown = null
  let attempt = 0

  while (Date.now() < deadline) {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
    const perAttemptMs = attempt < 15 ? 350 : 800
    const timer = controller ? setTimeout(() => controller.abort(), perAttemptMs) : null
    try {
      const res = await fetch(
        `${API_BASE}/api/auth/handshake`,
        controller ? { signal: controller.signal } : undefined
      )
      if (res.ok) {
        const data = (await res.json()) as HandshakeResponse
        if (data.token) {
          cachedToken = data.token
        }
        return data
      }
    } catch (err) {
      lastError = err
    } finally {
      if (timer !== null) clearTimeout(timer)
    }
    const delayMs = attempt < 15 ? 60 : 180
    attempt += 1
    await new Promise((resolve) => setTimeout(resolve, delayMs))
  }

  throw new Error(
    lastError instanceof Error
      ? `无法连接本地后端服务（${lastError.message}）`
      : '连接本地后端服务超时，请确认已运行 python run_server.py'
  )
}

export class ApiError extends Error {
  status: number
  data: Record<string, unknown>

  constructor(message: string, status: number, data: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  if (!cachedToken) {
    await waitForBackendReady(4000)
  }

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string>),
  }
  if (cachedToken) {
    headers['X-NT-Token'] = cachedToken
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }))
    throw new ApiError(err.error || `HTTP ${res.status}`, res.status, err)
  }
  return (await res.json()) as T
}

export function getCoverUrl(project: string | ProjectSummary, rev?: string | number): string {
  if (typeof project !== 'string') {
    if (project.cover_manually_cleared || project.cover_source === 'manual_cleared' || !(project.cover || project.has_cover)) return ''
    // updated_at only has second precision. Keep measured regions and cached bytes together.
    rev = `${project.cover_evidence?.sha256 || project.updated_at || 0}_${rev ?? 0}`
  }
  const projectId = typeof project === 'string' ? project : project.id
  const base = `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/cover`
  return rev ? `${base}?v=${encodeURIComponent(String(rev))}` : base
}

export function fetchProjects() {
  return apiRequest<{ projects: ProjectSummary[] }>('/api/projects')
}

export function pingBackend() {
  return apiRequest<{ ok: boolean; version?: string }>('/api/ping')
}

export type TitleDisplayMode = 'zh_primary' | 'zh_only' | 'orig_primary' | 'orig_only'

let _titleModeGetter: () => TitleDisplayMode = () => 'zh_primary'

export function registerTitleDisplayModeGetter(fn: () => TitleDisplayMode) {
  _titleModeGetter = fn
}

export function getActiveTitleDisplayMode(): TitleDisplayMode {
  return _titleModeGetter()
}
