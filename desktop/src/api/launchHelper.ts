import { ApiError, apiRequest, type ProjectSummary } from './client'
import type { ToastAction } from '@/stores/toast'

export interface LaunchFailureNotice {
  projectId: string
  name?: string
  message: string
  logPath?: string
  ts: number
}

export function openLogsDirectory(logPath = '') {
  return apiRequest<{ ok: boolean; opened: string; logs_dir: string }>('/api/diagnostics/open-logs', {
    method: 'POST',
    body: JSON.stringify(logPath ? { log_path: logPath } : {}),
  })
}

export function reportLaunchFailure(
  err: unknown,
  toast: { error: (message: string, opts?: { durationMs?: number; action?: ToastAction }) => void },
  app?: {
    upsertProject: (p: ProjectSummary) => void
    refreshStatus?: () => void
    setLastLaunchError?: (notice: LaunchFailureNotice | null) => void
  },
  fallbackMsg = '启动游戏失败',
  projectId = ''
) {
  let msg = err instanceof Error ? err.message : fallbackMsg
  let logPath = ''
  let pid = projectId
  let name = ''
  if (err instanceof ApiError) {
    const data = err.data || {}
    if (data.project && typeof data.project === 'object') {
      const proj = data.project as ProjectSummary
      app?.upsertProject(proj)
      if (!pid && proj.id) pid = proj.id
      name = proj.title_zh || proj.name || ''
    }
    if (typeof data.log_path === 'string' && data.log_path.trim()) {
      logPath = data.log_path.trim()
    }
  }
  if (!msg) msg = fallbackMsg
  if (pid && app?.setLastLaunchError) {
    app.setLastLaunchError({ projectId: pid, name, message: msg, logPath, ts: Date.now() / 1000 })
  }
  toast.error(msg, {
    durationMs: 9500,
    action: {
      label: '打开日志',
      onClick: () => {
        void openLogsDirectory(logPath).catch(() => {})
      },
    },
  })
  app?.refreshStatus?.()
}
