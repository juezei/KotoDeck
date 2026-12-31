import { computed, onScopeDispose, ref, watch } from 'vue'
import type { ProjectEstimateResponse } from '@/api/budgetQueue'
import { ApiError, type ProjectSummary } from '@/api/client'
import {
  downloadObservations, estimateRuntimeSelection, observationWindowVisible, readRuntimeObservations,
  submitRuntimeSelection, type ObservationPage, type ObservationTarget, type RuntimeObservation,
} from '@/api/runtimeObservations'
import { useObservationOcr } from './useObservationOcr'

export const OBSERVATION_PAGE_SIZE = 50
export const isPendingObservation = (row: RuntimeObservation) =>
  row.status === 'untranslated' || row.status === 'confirmed'

export function useRuntimeObservations(
  getTarget: () => ObservationTarget,
  events: { project: (project: ProjectSummary) => void; task: (id: string) => void },
) {
  const page = ref<ObservationPage | null>(null)
  const offset = ref(0)
  const busy = ref(false)
  const error = ref('')
  const notice = ref('')
  const selected = ref(new Set<string>())
  const review = ref<RuntimeObservation | null>(null)
  const clearing = ref(false)
  const quote = ref<{ texts: string[]; estimate: ProjectEstimateResponse } | null>(null)
  let scope = new AbortController()
  let background: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined

  function invalidate() {
    page.value = null
    offset.value = 0
    selected.value = new Set()
    review.value = null
    clearing.value = false
    quote.value = null
    notice.value = ''
    void ocr.stop()
  }

  function reportError(reason: unknown) {
    if (reason instanceof ApiError && (reason.status === 404 || reason.status === 409)) invalidate()
    error.value = reason instanceof Error ? reason.message : '运行期观察操作失败，请重试'
  }

  const ocr = useObservationOcr((reason) => {
    // An expired OCR session can also mean another panel started capture for the same installation.
    error.value = reason instanceof Error ? reason.message : '本地 WinRT OCR 采集失败'
  })
  const locked = computed(() => busy.value || ocr.picking.value)

  function acceptPage(next: ObservationPage, nextOffset: number, target: ObservationTarget) {
    if (target.installation && target.installation !== next.installation) {
      throw new ApiError('安装已切换，请重新读取观察记录', 409)
    }
    page.value = next
    offset.value = nextOffset
    if (next.paused && ocr.active.value) void ocr.stop()
    for (const row of next.items) {
      if (row.status === 'check_mount' && selected.value.delete(row.text)) quote.value = null
    }
  }

  function boundTarget(requirePage: boolean) {
    const target = getTarget()
    if (!target.projectId || (requirePage && !page.value)) return null
    return { ...target, installation: page.value?.installation || target.installation }
  }

  async function operation(
    run: (target: ObservationTarget, signal: AbortSignal) => Promise<void>,
    requirePage = true,
  ) {
    const target = boundTarget(requirePage)
    if (locked.value || !target) return
    background?.abort()
    const { signal } = scope
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      await run(target, signal)
    } catch (reason) {
      if (!signal.aborted) reportError(reason)
    } finally {
      if (!signal.aborted) busy.value = false
    }
  }

  type ReadOperation = Parameters<typeof readRuntimeObservations>[1]

  function read(payload: ReadOperation) {
    return operation(async (target, signal) => {
      if (payload.op === 'pause' || payload.op === 'clear') await ocr.stop()
      if (signal.aborted) return
      const next = await readRuntimeObservations(target, payload, signal)
      if (signal.aborted) return
      acceptPage(next, payload.offset, target)
      if (next.project) events.project(next.project)
      if (next.result) {
        const result = next.result
        notice.value = result.status === 'paused' ? '当前安装已暂停观察' :
          result.note || '新增 ' + result.imported + ' 条 · 已读 ' + result.repeated + ' 条'
      }
      if (payload.op === 'clear') {
        selected.value = new Set()
        review.value = null
        quote.value = null
        clearing.value = false
        notice.value = '已清空观察记录'
      }
      if (payload.op === 'list' && payload.confirm !== undefined) {
        review.value = null
        notice.value = '已核对收录结果'
      }
      if (payload.op === 'pause' && payload.paused) notice.value = '已暂停当前安装的观察'
      if (payload.op === 'export' && next.export) downloadObservations(next.export)
    }, payload.op !== 'list' || payload.confirm !== undefined)
  }

  async function poll() {
    const target = boundTarget(true)
    if (!target || locked.value) return
    const nextPoll = new AbortController()
    background = nextPoll
    const { signal } = nextPoll
    const currentOffset = offset.value
    try {
      if (!await observationWindowVisible() || signal.aborted) return
      const next = await readRuntimeObservations(target, { op: 'list', offset: currentOffset }, signal)
      if (!signal.aborted) acceptPage(next, currentOffset, target)
    } catch (reason) {
      if (!signal.aborted && reason instanceof ApiError && [404, 409].includes(reason.status)) reportError(reason)
    } finally {
      if (background === nextPoll) background = undefined
    }
  }

  function schedulePoll(signal: AbortSignal) {
    timer = setTimeout(async () => {
      if (signal.aborted) return
      await poll()
      if (!signal.aborted) schedulePoll(signal)
    }, 3000)
  }

  function endScope() {
    scope.abort()
    background?.abort()
    clearTimeout(timer)
  }

  watch(() => [getTarget().projectId, getTarget().installation], ([projectId]) => {
    endScope()
    scope = new AbortController()
    invalidate()
    busy.value = false
    error.value = ''
    if (!projectId) return
    void read({ op: 'list', offset: 0 })
    schedulePoll(scope.signal)
  }, { immediate: true, flush: 'sync' })
  onScopeDispose(endScope)

  async function startOcr() {
    const target = boundTarget(true)
    if (!target || locked.value || page.value?.paused) return
    error.value = ''
    background?.abort()
    await ocr.start(target)
  }

  function toggleSelection(row: RuntimeObservation, checked: boolean) {
    if (locked.value || row.installation !== page.value?.installation || !isPendingObservation(row)) return
    if (checked) selected.value.add(row.text)
    else selected.value.delete(row.text)
    quote.value = null
  }

  function estimate() {
    const texts = [...selected.value]
    if (!texts.length) return
    quote.value = null
    return operation(async (target, signal) => {
      const estimate = await estimateRuntimeSelection(target, texts, signal)
      if (!signal.aborted) quote.value = { texts, estimate }
    })
  }

  function submit() {
    const confirmed = quote.value
    if (!confirmed?.estimate.estimated.missing_lines) return
    return operation(async (target, signal) => {
      // A retry requires a new estimate and a separate confirmation click.
      quote.value = null
      const task = await submitRuntimeSelection(target, confirmed.texts, signal, confirmed.estimate.selection_token)
      if (signal.aborted) return
      selected.value = new Set()
      notice.value = '翻译任务已提交，可在任务中心查看进度'
      events.task(task.task_id)
    })
  }

  function confirmReview() {
    const row = review.value
    if (!row?.review || row.installation !== page.value?.installation) return
    return read({ op: 'list', offset: offset.value, confirm: row.text, source: row.source, region: row.region })
  }

  return {
    page, offset, busy, locked, error, notice, selected, quote, review, clearing, ocr,
    read, startOcr, toggleSelection, estimate, submit, confirmReview,
  }
}
