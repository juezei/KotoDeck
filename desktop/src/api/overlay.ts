import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { apiRequest } from './client'

export interface ScreenOcrLine {
  src?: string
  text?: string
  dst: string
  box?: number[]
  bbox?: number[]
  [key: string]: unknown
}

export interface ScreenOcrResult {
  ok?: boolean
  cancelled?: boolean
  reason_code?: string
  engine?: string
  ocr_lang?: string
  ocr_text?: string
  translated?: string
  lines?: ScreenOcrLine[]
  full_src?: string
  full_dst?: string
  redrawn_b64?: string
  warning?: string
  error?: string
  [key: string]: unknown
}

export interface LiveRecentItem {
  src: string
  dst: string
  locked: boolean
  ts: number
}

export function isTauriRuntime(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export interface ScreenCaptureResult {
  ok?: boolean
  cancelled?: boolean
  reason_code?: string
  box?: number[]
  image_b64?: string
  warning?: string
  error?: string
}

export function captureScreenRegion(projectId = '', delayMs = 0) {
  return apiRequest<ScreenCaptureResult>('/api/ocr/capture', {
    method: 'POST',
    body: JSON.stringify({
      project_id: projectId,
      delay_ms: delayMs,
    }),
  })
}

export async function runImageOcr(
  imageB64: string,
  projectId = '',
  engine = 'auto',
  redrawMode = 'erase'
) {
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
  const timer = controller ? window.setTimeout(() => controller.abort(), 95000) : null
  try {
    return await apiRequest<ScreenOcrResult>('/api/ocr/image', {
      method: 'POST',
      signal: controller?.signal,
      body: JSON.stringify({
        image_b64: imageB64,
        project_id: projectId,
        engine,
        redraw_mode: redrawMode,
      }),
    })
  } catch (err) {
    if (controller?.signal.aborted) {
      throw new Error('截屏识别与翻译超时（超过 95 秒），请点击「打开日志」检查模型或网络状态')
    }
    throw err
  } finally {
    if (timer !== null) window.clearTimeout(timer)
  }
}

let nativeBridgeSynced = false

/** 两段式单次截屏 OCR：先框选抓图，抓完立刻恢复悬浮窗展示进度，再调用识别与翻译。 */
export async function runScreenOcr(
  projectId = '',
  engine = 'auto',
  redrawMode = 'erase'
): Promise<ScreenOcrResult> {
  if (isTauriRuntime() && !nativeBridgeSynced) {
    await syncNativeBridgeToBackend().catch(() => false)
  }
  const cap = await captureScreenRegion(projectId, isTauriRuntime() ? 120 : 0)
  if (cap.cancelled) {
    return {
      ok: cap.ok,
      cancelled: true,
      reason_code: cap.reason_code,
      warning: cap.warning,
      lines: [],
    }
  }
  if (!cap.ok || !cap.image_b64) {
    return {
      ok: false,
      cancelled: false,
      reason_code: cap.reason_code || 'capture_failed',
      error: cap.error || '截屏未能返回有效图片，请点击「打开日志」排查问题',
      lines: [],
    }
  }
  await showOverlayWindow(false).catch(() => {})
  return runImageOcr(cap.image_b64, projectId, engine, redrawMode)
}

export function fetchLiveRecent(projectId: string) {
  return apiRequest<{ items: LiveRecentItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/live-recent`
  )
}

export async function toggleOverlayWindow(): Promise<boolean> {
  if (!isTauriRuntime()) return false
  return invoke<boolean>('toggle_overlay')
}

export async function showOverlayWindow(triggerOcr = false): Promise<void> {
  if (!isTauriRuntime()) return
  await invoke('show_overlay', { triggerOcr })
}

export async function hideOverlayWindow(): Promise<void> {
  if (!isTauriRuntime()) return
  await invoke('hide_overlay')
}

export async function registerGlobalOcrHotkey(shortcut: string): Promise<void> {
  if (!isTauriRuntime()) return
  await invoke('register_ocr_hotkey', { shortcut })
}

export async function listenOcrTrigger(handler: () => void): Promise<() => void> {
  if (!isTauriRuntime()) return () => {}
  const unlisten = await listen('kotodeck://trigger-ocr', () => {
    handler()
  })
  return unlisten
}

export async function syncMinimizeToTray(enabled: boolean): Promise<void> {
  if (!isTauriRuntime()) return
  await invoke('set_minimize_to_tray', { enabled })
}

export async function quitDesktopApp(): Promise<void> {
  if (!isTauriRuntime()) return
  await invoke('quit_app')
}

export const ACTIVE_PROJECT_STORAGE_KEY = 'kotodeck_active_project_id'

export function readStoredActiveProjectId(): string {
  try {
    return (localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY) || '').trim()
  } catch {
    return ''
  }
}

export async function broadcastActiveProject(projectId: string): Promise<void> {
  const pid = (projectId || '').trim()
  try {
    localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, pid)
  } catch {
    // ignore storage errors
  }
  if (!isTauriRuntime()) return
  await invoke('set_overlay_active_project', { projectId: pid }).catch(() => {})
}

export async function listenActiveProjectChanged(
  handler: (projectId: string) => void
): Promise<() => void> {
  const onStorage = (ev: StorageEvent) => {
    if (ev.key === ACTIVE_PROJECT_STORAGE_KEY && typeof ev.newValue === 'string') {
      handler(ev.newValue.trim())
    }
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('storage', onStorage)
  }
  let unlistenTauri: (() => void) | null = null
  if (isTauriRuntime()) {
    try {
      unlistenTauri = await listen<string>('kotodeck://active-project-changed', (ev) => {
        if (typeof ev.payload === 'string') handler(ev.payload.trim())
      })
    } catch {
      unlistenTauri = null
    }
  }
  return () => {
    if (typeof window !== 'undefined') {
      window.removeEventListener('storage', onStorage)
    }
    unlistenTauri?.()
  }
}

export interface NativeBridgeInfo {
  port: number
  token: string
}

export async function notifyOverlayReady(): Promise<boolean> {
  if (!isTauriRuntime()) return false
  return invoke<boolean>('notify_overlay_ready')
}

export async function syncNativeBridgeToBackend(): Promise<boolean> {
  if (!isTauriRuntime()) return false
  const info = await invoke<NativeBridgeInfo | null>('get_native_bridge_info')
  if (!info || !info.port || !info.token) return false
  const res = await apiRequest<{ ok: boolean; active?: boolean }>('/api/ocr/native-bridge', {
    method: 'POST',
    body: JSON.stringify({ port: info.port, token: info.token }),
  })
  const ok = Boolean(res?.ok && res?.active)
  if (ok) nativeBridgeSynced = true
  return ok
}
