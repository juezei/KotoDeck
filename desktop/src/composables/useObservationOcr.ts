import { onScopeDispose, ref } from 'vue'
import {
  observationWindowVisible, pickObservationBox, startObservationOcr, stopObservationOcr, tickObservationOcr,
  type ObservationSession, type ObservationTarget,
} from '@/api/runtimeObservations'

const tickLabels = {
  stabilizing: '等待画面稳定…',
  unchanged: '正在观察 · 画面未变化',
  recorded: '已记录 · 请在下方审查',
  empty: '当前画面未识别到文字',
  busy: '正在处理画面…',
  paused_unfocused: '等待游戏回到前台…',
}

export function useObservationOcr(onError: (error: unknown) => void) {
  const picking = ref(false)
  const active = ref(false)
  const status = ref('')
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let session: ObservationSession | undefined

  async function stop() {
    const old = session
    controller?.abort()
    clearTimeout(timer)
    controller = undefined
    session = undefined
    picking.value = false
    active.value = false
    status.value = ''
    if (old) await stopObservationOcr(old).catch(() => {})
  }

  async function tick(current: ObservationSession, signal: AbortSignal) {
    try {
      if (!await observationWindowVisible()) {
        if (!signal.aborted) await stop()
        return
      }
      if (signal.aborted) return
      const response = await tickObservationOcr(current, signal)
      if (signal.aborted) return
      if (response.status === 'native_unavailable' || response.status === 'error') {
        throw new Error(response.warning || '本地 WinRT OCR 采集失败')
      }
      status.value = tickLabels[response.status]
      timer = setTimeout(() => void tick(current, signal), 950)
    } catch (error) {
      if (!signal.aborted) {
        void stop()
        onError(error)
      }
    }
  }

  async function start(target: ObservationTarget) {
    if (controller) return
    const attempt = new AbortController()
    const { signal } = attempt
    controller = attempt
    picking.value = true
    try {
      const box = await pickObservationBox(target.projectId, signal)
      if (signal.aborted || !box) return
      // Keep the start response so the session can be stopped even if the panel closes meanwhile.
      const result = await startObservationOcr(target, box)
      const started = { ...target, session: result.session }
      if (signal.aborted) {
        await stopObservationOcr(started).catch(() => {})
        return
      }
      session = started
      active.value = true
      status.value = '等待游戏回到前台…'
      timer = setTimeout(() => void tick(started, signal), 950)
    } catch (error) {
      if (!signal.aborted) onError(error)
    } finally {
      if (controller === attempt) {
        picking.value = false
        if (!session) controller = undefined
      }
    }
  }

  onScopeDispose(stop)
  return { picking, active, status, start, stop }
}
