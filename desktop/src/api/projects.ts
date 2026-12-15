import { apiRequest, type ProjectSummary } from './client'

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

export interface TaskItem {
  id: string
  status: 'running' | 'done' | 'error' | 'cancelled' | string
  progress?: number
  message?: string
  project_id?: string
  error?: string
  result?: unknown
  created_at?: number
  [key: string]: unknown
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
}) {
  return apiRequest<{
    project?: ProjectSummary
    need_confirm?: boolean
    matched_project?: ProjectSummary
    reason?: string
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
