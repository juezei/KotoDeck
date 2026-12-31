import { getCurrentWindow } from '@tauri-apps/api/window'
import { listen } from '@tauri-apps/api/event'
import type { ProjectEstimateResponse } from './budgetQueue'
import { apiRequest, type ProjectSummary } from './client'
import { captureScreenRegion, isTauriRuntime, syncNativeBridgeToBackend } from './overlay'
import { startTranslate } from './workbench'

export type ObservationStatus = 'untranslated' | 'missing_static' | 'ocr_review' | 'confirmed' | 'check_mount'

export interface RuntimeObservation {
  installation: string
  source: string
  region: string
  text: string
  first: number
  last: number
  count: number
  status: ObservationStatus
  action: string
  similar: string
  review: boolean
}

interface ObservationExport {
  version: number
  project_id: string
  installation: string
  items: RuntimeObservation[]
}

export interface ObservationPage {
  installation: string
  items: RuntimeObservation[]
  total: number
  paused: boolean
  renpy_refresh_available: boolean
  loopback_available: boolean
  pending_count: number
  pending_characters: number
  project: ProjectSummary | null
  result?: { status: 'refreshed' | 'paused' | 'empty'; imported: number; repeated: number; note?: string }
  export?: ObservationExport
}

export interface ObservationTarget {
  projectId: string
  installation: string
}

type PageOperation =
  | { op: 'list'; offset: number; confirm?: string; source?: string; region?: string }
  | { op: 'refresh' | 'export'; offset: number }
  | { op: 'pause'; paused: boolean; offset: number }
  | { op: 'clear'; confirm: true; offset: number }

type ScreenBox = [number, number, number, number]
export type ObservationSession = ObservationTarget & { session: string }
type OcrTickStatus = 'stabilizing' | 'unchanged' | 'recorded' | 'empty' | 'busy' |
  'paused_unfocused' | 'native_unavailable' | 'error'

function request<T>(target: ObservationTarget, payload: object, signal?: AbortSignal) {
  return apiRequest<T>(
    `/api/projects/${encodeURIComponent(target.projectId)}/runtime-observations`,
    { method: 'POST', signal, body: JSON.stringify({ ...payload, installation: target.installation || undefined }) },
  )
}

export function readRuntimeObservations(target: ObservationTarget, payload: PageOperation, signal?: AbortSignal) {
  return request<ObservationPage>(target, payload, signal)
}

export function estimateRuntimeSelection(target: ObservationTarget, texts: string[], signal: AbortSignal) {
  return request<ProjectEstimateResponse>(target, { op: 'estimate', texts }, signal)
}

export function submitRuntimeSelection(target: ObservationTarget, texts: string[], signal: AbortSignal, token?: string) {
  return startTranslate(target.projectId, {
    runtime_selection: { installation: target.installation, texts, confirmed: true, selection_token: token },
  }, signal)
}

export function startObservationOcr(target: ObservationTarget, box: ScreenBox) {
  return request<{ session: string }>(target, { op: 'ocr-start', box })
}

export function tickObservationOcr(target: ObservationSession, signal: AbortSignal) {
  return request<{ status: OcrTickStatus; warning?: string }>(target, { op: 'ocr-tick', session: target.session }, signal)
}

export function stopObservationOcr(target: ObservationSession) {
  return request(target, { op: 'ocr-stop', session: target.session })
}

let overlayHideCount = 0
let pickingBox = false

export async function listenObservationOverlayHidden(handler: () => void) {
  if (!isTauriRuntime()) return
  return listen('kotodeck://overlay-hidden', () => {
    overlayHideCount += 1
    handler()
  }, { target: getCurrentWindow().label })
}

export async function pickObservationBox(projectId: string, signal: AbortSignal): Promise<ScreenBox | null> {
  if (pickingBox) throw new Error('已有框选正在进行，请先完成或取消框选')
  pickingBox = true
  try {
    if (!isTauriRuntime() || !await syncNativeBridgeToBackend()) {
      throw new Error('原生框选不可用，请检查 KotoDeck 桌面端连接')
    }
    if (signal.aborted) return null
    const win = getCurrentWindow()
    const hideCount = overlayHideCount
    await win.hide()
    try {
      if (signal.aborted) return null
      const result = await captureScreenRegion(projectId, 120)
      if (result.reason_code === 'box_too_small') throw new Error(result.warning || '框选区域过小')
      if (result.cancelled) return null
      const box = result.box
      if (!result.ok || !box || box.length !== 4 || !box.every(Number.isInteger)) {
        throw new Error(result.error || '未取得有效的框选区域')
      }
      return [box[0], box[1], box[2], box[3]]
    } finally {
      if (hideCount === overlayHideCount) await win.show().catch(() => {})
    }
  } finally {
    pickingBox = false
  }
}

export function observationWindowVisible() {
  return isTauriRuntime() ? getCurrentWindow().isVisible() : Promise.resolve(true)
}

export function downloadObservations(data: ObservationExport) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.download = `runtime-observations-${data.installation}.json`
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
