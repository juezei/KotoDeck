import { apiRequest, type InstallationItem, type ProjectSummary } from './client'

export function getProjectDisplayTitle(p: ProjectSummary): string {
  return (p.title_zh || '').trim() || p.name || p.id
}

export function getProjectSubtitle(p: ProjectSummary): string {
  const main = getProjectDisplayTitle(p)
  const orig = (p.original_title || '').trim()
  if (orig && orig.toLowerCase() !== main.toLowerCase()) return orig
  if (p.title_zh && p.name && p.name.toLowerCase() !== main.toLowerCase()) return p.name
  return ''
}

export function formatInstallLabel(inst: InstallationItem): string {
  const parts: string[] = []
  if (inst.version) parts.push(`v${inst.version}`)
  if (inst.edition) parts.push(inst.edition)
  if (inst.platform) parts.push(inst.platform)
  return parts.length > 0 ? parts.join(' · ') : inst.label || '未知版本'
}

export interface ScannedGameItem {
  game_dir: string
  name: string
  engine: string
  engine_display?: string
  matched?: boolean
  match_type?: string
  matched_project?: ProjectSummary | null
  [key: string]: unknown
}

export interface RunningGameItem {
  project_id: string
  name?: string
  pid: number
  elapsed_sec: number
  [key: string]: unknown
}

export interface TaskProgress {
  phase?: string
  percent?: number
  total_items?: number
  translated?: number
  failed?: number
  total_jobs?: number
  done_jobs?: number
  worker_errors?: number
  message?: string
  [key: string]: unknown
}

export interface TaskItem {
  id: string
  type?: string
  title?: string
  status: 'queued' | 'running' | 'done' | 'error' | 'cancelled' | string
  progress?: TaskProgress | number
  message?: string
  project_id?: string
  error?: string
  result?: Record<string, unknown> | null
  created_at?: number
  finished_at?: number
  [key: string]: unknown
}

export const TERMINAL_TASK_STATUSES = ['done', 'error', 'cancelled', 'stopped'] as const

export function isTerminalTaskStatus(status?: string): boolean {
  if (!status) return false
  return (TERMINAL_TASK_STATUSES as readonly string[]).includes(status)
}

export function isTaskPartialFailure(t?: TaskItem | null): boolean {
  if (!t || t.status !== 'done') return false
  const res = t.result
  if (!res || typeof res !== 'object') return false
  if (Boolean((res as Record<string, unknown>).partial_failure)) return true
  const stages = (res as Record<string, unknown>).stages
  if (stages && typeof stages === 'object') {
    const st = stages as Record<string, unknown>
    if (typeof st.mount_error === 'string' && st.mount_error.trim().length > 0) {
      return true
    }
    const tr = st.translate
    if (tr && typeof tr === 'object') {
      const trObj = tr as Record<string, unknown>
      if (Boolean(trObj.partial_failure)) return true
      if (typeof trObj.failed === 'number' && trObj.failed > 0 && typeof trObj.translated === 'number' && trObj.translated > 0) {
        return true
      }
    }
  }
  return false
}

export function getTaskStatusLabel(t?: TaskItem | null): string {
  if (!t) return ''
  if (t.status === 'done') {
    return isTaskPartialFailure(t) ? '部分完成' : '已完成'
  }
  if (t.status === 'cancelled' || t.status === 'stopped') return '已取消'
  if (t.status === 'error') return '失败'
  if (t.status === 'running') return '运行中'
  if (t.status === 'queued') return '排队中'
  return t.status
}

export function getTaskFailureSummary(t?: TaskItem | null): string {
  if (!t) return ''
  if (typeof t.error === 'string' && t.error.trim()) return t.error.trim()
  const res = t.result
  if (res && typeof res === 'object') {
    const stages = (res as Record<string, unknown>).stages
    if (stages && typeof stages === 'object') {
      const st = stages as Record<string, unknown>
      if (typeof st.mount_error === 'string' && st.mount_error.trim()) {
        return `自动挂载失败：${st.mount_error.trim()}`
      }
      const tr = st.translate
      if (tr && typeof tr === 'object') {
        const failed = Number((tr as Record<string, unknown>).failed || 0)
        if (failed > 0) {
          return `部分文本未完成翻译（失败 ${failed} 句）`
        }
      }
    }
  }
  return ''
}

export function getTaskPercent(t?: TaskItem | null): number {
  if (!t) return 0
  if (t.status === 'done') return 100
  const p = t.progress
  if (typeof p === 'number') {
    const v = p > 1 ? p : p * 100
    return Math.min(100, Math.max(0, Math.round(v)))
  }
  if (p && typeof p === 'object') {
    if (typeof p.percent === 'number') {
      return Math.min(100, Math.max(0, Math.round(p.percent)))
    }
    if (typeof p.total_jobs === 'number' && p.total_jobs > 0 && typeof p.done_jobs === 'number') {
      return Math.min(100, Math.max(0, Math.round((p.done_jobs / p.total_jobs) * 100)))
    }
    if (typeof p.total_items === 'number' && p.total_items > 0 && typeof p.translated === 'number') {
      return Math.min(100, Math.max(0, Math.round((p.translated / p.total_items) * 100)))
    }
  }
  return 0
}

export function getTaskDisplayTitle(t?: TaskItem | null): string {
  if (!t) return '后台任务'
  if (t.title) return t.title
  if (t.message) return t.message
  if (t.progress && typeof t.progress === 'object' && typeof t.progress.message === 'string' && t.progress.message) {
    return t.progress.message
  }
  return t.type || '后台任务'
}

export function getTaskProgressDetail(t?: TaskItem | null): string {
  if (!t || !t.progress || typeof t.progress !== 'object') return ''
  const p = t.progress
  const parts: string[] = []
  if (typeof p.phase === 'string' && p.phase) parts.push(p.phase)
  if (typeof p.translated === 'number' && typeof p.total_items === 'number' && p.total_items > 0) {
    parts.push(`${p.translated}/${p.total_items} 句`)
  } else if (typeof p.done_jobs === 'number' && typeof p.total_jobs === 'number' && p.total_jobs > 0) {
    parts.push(`${p.done_jobs}/${p.total_jobs} 批`)
  }
  if (typeof p.failed === 'number' && p.failed > 0) {
    parts.push(`失败 ${p.failed}`)
  }
  return parts.join(' · ')
}

export function fetchProjects() {
  return apiRequest<{ projects: ProjectSummary[] }>('/api/projects')
}

export function openProject(payload: {
  game_dir?: string
  path?: string
  engine?: string
  force_new?: boolean
  relocate_project_id?: string
  attach_to_project_id?: string
}) {
  return apiRequest<{
    project?: ProjectSummary
    attached?: boolean
    relocated?: boolean
    need_confirm?: boolean
    matched_project?: ProjectSummary
    reason?: string
    parsed?: { canonical_name?: string; version?: string; edition?: string; platform?: string }
    new_game_dir?: string
    new_exe_path?: string
    engine?: string
  }>('/api/projects/open', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function scanGamesRoot(rootDir: string, maxDepth = 3) {
  return apiRequest<{ root_dir: string; count: number; games: ScannedGameItem[] }>(
    '/api/projects/scan',
    {
      method: 'POST',
      body: JSON.stringify({ root_dir: rootDir, max_depth: maxDepth }),
    }
  )
}

export function launchProject(projectId: string) {
  return apiRequest<{
    result: { launched: string; pid: number; auto_mounted: boolean }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/launch`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function mountProject(projectId: string) {
  return apiRequest<{ result: unknown; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/mount`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function unmountProject(projectId: string) {
  return apiRequest<{ result: unknown; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/unmount`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function deleteProject(projectId: string) {
  return apiRequest<{ result: { deleted: string } }>(
    `/api/projects/${encodeURIComponent(projectId)}/delete`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function fetchRunningGames() {
  return apiRequest<{ running: RunningGameItem[] }>('/api/games/running')
}

export function fetchTasks(projectId = '', limit = 50) {
  const qs = new URLSearchParams({ limit: String(limit) })
  if (projectId) qs.set('project_id', projectId)
  return apiRequest<{ tasks: TaskItem[] }>(`/api/tasks?${qs.toString()}`)
}

export function cancelTask(taskId: string) {
  return apiRequest<{ ok: boolean }>(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function browsePath(kind: 'folder' | 'exe' | 'image' | 'file') {
  return apiRequest<{ path: string }>(`/api/browse-${kind}`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function updateProjectMeta(
  projectId: string,
  patch: {
    name?: string
    title_zh?: string
    original_title?: string
    aliases?: string[]
    rj_code?: string
    note?: string
    tags?: string[]
    engine?: string
    favorite?: boolean
    translation_mode?: 'auto' | 'official_zh'
    play_status?: 'unplayed' | 'playing' | 'completed' | 'dropped'
  }
) {
  return apiRequest<{ result: { ok: boolean }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/update-meta`,
    {
      method: 'POST',
      body: JSON.stringify(patch),
    }
  )
}

export function manageProjectInstallations(
  projectId: string,
  payload:
    | { action: 'add'; game_dir: string; version?: string; edition?: string; platform?: string; activate?: boolean }
    | { action: 'activate'; install_id: string }
    | { action: 'remove'; install_id: string }
) {
  return apiRequest<{ result: Record<string, unknown>; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/installations`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  )
}

export function setProjectCover(projectId: string, path: string) {
  return apiRequest<{ result: { cover: string }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/cover`,
    {
      method: 'POST',
      body: JSON.stringify({ path }),
    }
  )
}

export function deleteProjectCover(projectId: string) {
  return apiRequest<{ result: { deleted: boolean }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/cover`,
    {
      method: 'POST',
      body: JSON.stringify({ action: 'delete' }),
    }
  )
}

export function autoFindProjectCover(projectId: string) {
  return apiRequest<{ result: { cover: string; source: string }; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/auto-cover`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  )
}

export function upgradeProjectVersion(
  projectId: string,
  payload: {
    new_game_dir: string
    migrate_saves?: boolean
    auto_translate?: boolean
    auto_mount?: boolean
  }
) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/upgrade-version`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  )
}

export function importMissedTexts(projectId: string) {
  return apiRequest<{ result: { imported: number; note?: string }; project?: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-missed`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  )
}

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
