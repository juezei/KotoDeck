import {
  apiRequest,
  getActiveTitleDisplayMode,
  type InstallationItem,
  type ProjectSummary,
  type TitleDisplayMode,
} from './client'
import type { TrashMatch } from './projectTrash'
import { coverSearchBody } from './coverLayout'

export function getProjectDisplayTitle(p: ProjectSummary, mode?: TitleDisplayMode): string {
  const m = mode || getActiveTitleDisplayMode()
  const zh = (p.title_zh || '').trim()
  const orig = (p.original_title || '').trim() || (p.name || '').trim()
  if (m === 'orig_primary' || m === 'orig_only') {
    return orig || zh || p.id
  }
  return zh || orig || p.id
}

export function getProjectSubtitle(p: ProjectSummary, mode?: TitleDisplayMode): string {
  const m = mode || getActiveTitleDisplayMode()
  if (m === 'zh_only' || m === 'orig_only') return ''
  const main = getProjectDisplayTitle(p, m)
  const zh = (p.title_zh || '').trim()
  const orig = (p.original_title || '').trim()
  if (m === 'orig_primary') {
    return zh && zh.toLowerCase() !== main.toLowerCase() ? zh : ''
  }
  if (orig && orig.toLowerCase() !== main.toLowerCase()) return orig
  if (zh && p.name && p.name.toLowerCase() !== main.toLowerCase()) return p.name
  return ''
}

export function formatInstallLabel(inst: InstallationItem): string {
  if (inst.custom_label && inst.custom_label.trim()) return inst.custom_label.trim()
  const parts: string[] = []
  if (inst.version) parts.push(`v${inst.version.replace(/^v/i, '')}`)
  if (inst.edition) parts.push(inst.edition)
  if (inst.build_date) parts.push(`构建 ${inst.build_date}`)
  if (inst.source_hint) parts.push(inst.source_hint)
  if (inst.platform) parts.push(inst.platform)
  return parts.length > 0 ? parts.join(' · ') : inst.label || '默认版本'
}

export function formatProjectIdentity(project: ProjectSummary): string {
  const steam = project.steam_app_id ? `Steam ${project.steam_app_id}` : ''
  return [project.candidate_version, project.developer, project.rj_code, steam].filter(Boolean).join(' · ')
}

export interface ScannedGameItem extends TrashMatch {
  game_dir: string
  name: string
  engine: string
  engine_display?: string
  matched?: boolean
  status?: 'new' | 'installed' | 'upgrade_candidate' | 'trashed' | string
  match_type?: string
  confidence?: number
  title_similarity?: number
  auto_merge?: boolean
  needs_confirm?: boolean
  reason?: string
  matched_project_id?: string
  matched_project_name?: string
  matched_project?: ProjectSummary | null
  candidate_projects?: ProjectSummary[]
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

function taskOutcome(t: TaskItem) {
  const result = (t.result ?? {}) as Record<string, unknown>
  const pipeline = (result.pipeline ?? result) as Record<string, unknown>
  const stages = pipeline.stages as Record<string, unknown> | undefined
  const translation = (stages?.translate ?? (typeof result.failed === 'number' ? result : undefined)) as
    | Record<string, unknown>
    | undefined
  const saves = result.migrated_saves as Record<string, unknown> | undefined
  const errors: string[] = []
  if (saves?.error) errors.push(`存档迁移失败：${saves.error}`)
  if (typeof stages?.mount_error === 'string' && stages.mount_error.trim()) {
    errors.push(`自动挂载失败：${stages.mount_error.trim()}`)
  }
  const failed = Number(translation?.failed || 0)
  if (failed > 0) errors.push(`部分文本未完成翻译（失败 ${failed} 句）`)
  return {
    partial: Boolean(result.partial_failure || pipeline.partial_failure || translation?.partial_failure || errors.length),
    detail: errors.join('；'),
  }
}

export function isTaskPartialFailure(t?: TaskItem | null): boolean {
  return t?.status === 'done' && taskOutcome(t).partial
}

function isTaskPausedByBudget(t?: TaskItem | null): boolean {
  if (!t) return false
  const res = (t.result ?? {}) as Record<string, unknown>
  const pipe = (res.pipeline ?? res) as Record<string, unknown>
  const stages = pipe.stages as Record<string, unknown> | undefined
  const trStage = stages?.translate as Record<string, unknown> | undefined
  return Boolean(res.paused_by_budget || pipe.paused_by_budget || trStage?.paused_by_budget)
}

export function getTaskStatusLabel(t?: TaskItem | null): string {
  if (!t) return ''
  if (t.status === 'done') {
    if (isTaskPausedByBudget(t)) return '预算暂停'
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
  return taskOutcome(t).detail
}

export function getTaskPercent(t?: TaskItem | null): number {
  if (!t) return 0
  const pausedBudget = isTaskPausedByBudget(t)
  const p = t.progress
  if (p && typeof p === 'object') {
    if (typeof p.total_items === 'number' && p.total_items > 0 && typeof p.translated === 'number') {
      const done = p.translated + (typeof p.failed === 'number' ? p.failed : 0)
      if (done >= p.total_items) return 100
      return Math.min(99, Math.max(0, Math.round((done / p.total_items) * 100)))
    }
    if (typeof p.percent === 'number') {
      if (t.status === 'done' && !pausedBudget) return 100
      return Math.min(100, Math.max(0, Math.round(p.percent)))
    }
    if (typeof p.total_jobs === 'number' && p.total_jobs > 0 && typeof p.done_jobs === 'number') {
      return Math.min(100, Math.max(0, Math.round((p.done_jobs / p.total_jobs) * 100)))
    }
  }
  if (t.status === 'done' && !pausedBudget) return 100
  if (typeof p === 'number') {
    const v = p > 1 ? p : p * 100
    return Math.min(100, Math.max(0, Math.round(v)))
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
  if (typeof p.message === 'string' && p.message) return p.message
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
  candidate_revision?: string
  auto_scrape?: boolean
}) {
  return apiRequest<TrashMatch & {
    project?: ProjectSummary
    attached?: boolean
    relocated?: boolean
    need_confirm?: boolean
    matched_project?: ProjectSummary | null
    candidate_projects?: ProjectSummary[]
    match_type?: string
    confidence?: number
    reason?: string
    parsed?: { canonical_name?: string; version?: string; edition?: string; platform?: string }
    new_game_dir?: string
    new_exe_path?: string
    engine?: string
  }>('/api/projects/open', {
    method: 'POST',
    body: coverSearchBody(payload),
  })
}

export function scanGamesRoot(rootDir: string, maxDepth = 5) {
  return apiRequest<{
    root_dir: string
    count: number
    games: ScannedGameItem[]
    skipped?: Array<{ path: string; reason: string }>
    warning?: string
  }>(
    '/api/projects/scan',
    {
      method: 'POST',
      body: JSON.stringify({ root_dir: rootDir, max_depth: maxDepth }),
    }
  )
}

export function launchMessage(result: { mount_block_reason?: string } | undefined, message: string) {
  return result?.mount_block_reason ? '已原版启动。' + result.mount_block_reason : message
}

export function launchProject(
  projectId: string,
  installIdOrOpts: string | { install_id?: string; vanilla?: boolean; launch_args?: string; backup_on_exit?: boolean } = ''
) {
  const body = typeof installIdOrOpts === 'string'
    ? (installIdOrOpts ? { install_id: installIdOrOpts } : {})
    : installIdOrOpts
  return apiRequest<{
    result: { launched: string; pid: number; auto_mounted: boolean; vanilla?: boolean; args?: string[]; mount_block_reason?: string }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/launch`, {
    method: 'POST',
    body: JSON.stringify(body),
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

export interface RecentLaunchFailure {
  project_id: string
  name?: string
  exit_code?: number
  log_path?: string
  stderr?: string
  message: string
  ts: number
}

export function fetchRunningGames() {
  return apiRequest<{ running: RunningGameItem[]; recent_failures?: RecentLaunchFailure[] }>('/api/games/running')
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

export async function browsePath(kind: 'folder' | 'exe' | 'image' | 'file'): Promise<{ path: string }> {
  const isTauriEnv =
    typeof window !== 'undefined' &&
    ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
  if (isTauriEnv) {
    try {
      const mod = await import('@tauri-apps/plugin-dialog')
      let options: Parameters<typeof mod.open>[0]
      if (kind === 'folder') {
        options = { directory: true, multiple: false, title: '选择游戏目录' }
      } else if (kind === 'exe') {
        options = {
          multiple: false,
          title: '选择游戏主程序文件（例如 Game.exe）',
          filters: [
            { name: '游戏主程序', extensions: ['exe'] },
            { name: '所有文件', extensions: ['*'] },
          ],
        }
      } else if (kind === 'image') {
        options = {
          multiple: false,
          title: '选择游戏封面图片',
          filters: [
            { name: '图片文件', extensions: ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif'] },
            { name: '所有文件', extensions: ['*'] },
          ],
        }
      } else {
        options = {
          multiple: false,
          title: '选择词库或 MTool 模板文件',
          filters: [
            { name: 'JSON / 词库', extensions: ['json', 'zlib', 'mp3'] },
            { name: '所有文件', extensions: ['*'] },
          ],
        }
      }
      const picked = await mod.open(options)
      if (typeof picked === 'string') return { path: picked }
      if (picked === null) return { path: '' }
    } catch (err) {
      // 桌面端原生对话框异常时直接抛出中文错误，避免静默回退到后端隐藏 PowerShell 对话框导致按钮卡死
      const detail = err instanceof Error ? err.message : String(err)
      throw new Error(`无法打开系统文件选择对话框：${detail}`)
    }
  }
  return apiRequest<{ path: string }>(`/api/browse-${kind}`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function updateProjectMeta(
  projectId: string,
  patch: {
    cover_contain?: boolean
    name?: string
    title_zh?: string
    search_title_zh?: string
    original_title?: string
    developer?: string
    aliases?: string[]
    rj_code?: string
    steam_app_id?: string
    note?: string
    tags?: string[]
    engine?: string
    favorite?: boolean
    translation_mode?: 'auto' | 'pack_only'
    display_verified?: boolean
    launch_args?: string
    backup_on_exit?: boolean | null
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
    | { action: 'rename'; install_id: string; custom_label: string }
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
    translate_only_added?: boolean
    auto_extract?: boolean
    auto_mount?: boolean
  }
) {
  return apiRequest<{ task_id: string; warning?: string }>(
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

export * from './projectMetadata'
