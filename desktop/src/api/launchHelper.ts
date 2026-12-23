import { ApiError, apiRequest, type ProjectSummary } from './client'
import type { ToastAction } from '@/stores/toast'

export function openLogsDirectory(logPath = '') {
  return apiRequest<{ ok: boolean; opened: string; logs_dir: string }>('/api/diagnostics/open-logs', {
    method: 'POST',
    body: JSON.stringify(logPath ? { log_path: logPath } : {}),
  })
}

export function reportLaunchFailure(
  err: unknown,
  toast: { error: (message: string, opts?: { durationMs?: number; action?: ToastAction }) => void },
  app?: { upsertProject: (p: ProjectSummary) => void; refreshStatus?: () => void },
  fallbackMsg = '启动游戏失败'
) {
  let msg = err instanceof Error ? err.message : fallbackMsg
  let logPath = ''
  if (err instanceof ApiError) {
    const data = err.data || {}
    if (data.project && typeof data.project === 'object' && app) {
      app.upsertProject(data.project as ProjectSummary)
    }
    if (typeof data.log_path === 'string' && data.log_path.trim()) {
      logPath = data.log_path.trim()
    }
  }
  if (!msg) msg = fallbackMsg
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
