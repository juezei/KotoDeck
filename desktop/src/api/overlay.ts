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

export function captureScreenRegion() {
  return apiRequest<ScreenCaptureResult>('/api/ocr/capture', {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function runImageOcr(
  imageB64: string,
  projectId = '',
  engine = 'auto',
  redrawMode = 'erase'
) {
  return apiRequest<ScreenOcrResult>('/api/ocr/image', {
    method: 'POST',
    body: JSON.stringify({
      image_b64: imageB64,
      project_id: projectId,
      engine,
      redraw_mode: redrawMode,
    }),
  })
}

/** 两段式单次截屏 OCR：先框选抓图，抓完立刻恢复悬浮窗展示进度，再调用识别与翻译。 */
export async function runScreenOcr(
  projectId = '',
  engine = 'auto',
  redrawMode = 'erase'
): Promise<ScreenOcrResult> {
  const cap = await captureScreenRegion()
  if (cap.cancelled || !cap.ok || !cap.image_b64) {
    return {
      ok: cap.ok,
      cancelled: cap.cancelled,
      reason_code: cap.reason_code,
      warning: cap.warning,
      error: cap.error,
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
  return Boolean(res?.ok && res?.active)
}
