import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { runLiveOcrTick, searchOcrHistory, type LiveOcrTickResponse, type OcrHistoryItem } from '@/api/liveOcr'

export function useLiveOcrLoop(projectId: Ref<string>, activeRegionId: Ref<string>) {
  const running = ref(false)
  const requireFocus = ref(true)
  const tickStatus = ref<string>('idle')
  const currentResult = ref<LiveOcrTickResponse | null>(null)
  const tickWarning = ref('')
  const tickError = ref('')

  const showHistory = ref(false)
  const historyQuery = ref('')
  const historyItems = ref<OcrHistoryItem[]>([])
  const loadingHistory = ref(false)
  let historyRequest = 0
  let timer: number | undefined
  let generation = 0

  async function loadHistory() {
    if (!projectId.value) return
    const request = ++historyRequest
    loadingHistory.value = true
    try {
      const res = await searchOcrHistory(projectId.value, historyQuery.value, '', 50)
      if (request === historyRequest) historyItems.value = res.items || []
    } catch {
      if (request === historyRequest) historyItems.value = []
    } finally {
      if (request === historyRequest) loadingHistory.value = false
    }
  }

  function stopLoop() {
    generation++
    running.value = false
    window.clearInterval(timer)
    timer = undefined
  }

  function clearResult() {
    currentResult.value = null
    tickStatus.value = 'idle'
    tickError.value = ''
    tickWarning.value = ''
  }

  function startLoop() {
    const project = projectId.value
    const region = activeRegionId.value
    if (!project || !region) return
    stopLoop()
    clearResult()
    running.value = true
    // 每轮独享在途标记，旧请求的 finally 只能释放自己的标记。
    const session = generation
    const isCurrent = () => session === generation && project === projectId.value && region === activeRegionId.value
    let inFlight = false
    async function tick(reset: boolean) {
      if (!isCurrent() || inFlight) return
      inFlight = true
      tickError.value = ''
      try {
        const res = await runLiveOcrTick(project, {
          region_id: region,
          require_focus: requireFocus.value,
          stable_frames: 2,
          reset,
        })
        if (!isCurrent()) return
        tickStatus.value = res.status
        if (res.error) tickError.value = res.error
        if (res.warning) {
          tickWarning.value = res.warning
        } else if (res.status === 'empty') {
          tickWarning.value = '当前区域未识别到文字，请确认框选位置包含游戏对话框'
        } else if (res.status === 'translated') {
          tickWarning.value = ''
        }
        if (res.status === 'translated') {
          currentResult.value = res
          if (showHistory.value) void loadHistory()
        } else if (res.status === 'unchanged' && res.last) {
          currentResult.value = res.last
        }
      } catch (err) {
        if (isCurrent()) tickError.value = err instanceof Error ? err.message : '连续识别失败'
      } finally {
        inFlight = false
      }
    }
    void tick(true)
    timer = window.setInterval(() => void tick(false), 650)
  }

  watch(projectId, () => {
    stopLoop()
    clearResult()
    historyRequest++
    historyItems.value = []
    historyQuery.value = ''
    loadingHistory.value = false
    if (showHistory.value) void loadHistory()
  }, { flush: 'sync' })

  watch(activeRegionId, () => {
    if (running.value && activeRegionId.value) startLoop()
    else {
      stopLoop()
      clearResult()
    }
  }, { flush: 'sync' })

  watch(showHistory, (visible) => {
    if (visible) void loadHistory()
  })

  onBeforeUnmount(() => {
    stopLoop()
    historyRequest++
  })

  const statusBadge = computed(() => {
    if (!running.value) return '未启动'
    if (tickStatus.value === 'paused_unfocused') return '失焦已暂停'
    if (tickStatus.value === 'stabilizing') return '等待画面稳定...'
    if (tickStatus.value === 'translated') return currentResult.value?.cache_hit ? '缓存命中' : '已实时翻译'
    if (tickStatus.value === 'unchanged') return '画面静止（已去重）'
    if (tickStatus.value === 'empty') return '未识别到文字'
    if (tickStatus.value === 'error') return '识别异常'
    return '监听中'
  })

  return {
    running, requireFocus, currentResult, tickWarning, tickError, statusBadge, startLoop, stopLoop,
    showHistory, historyQuery, historyItems, loadingHistory, loadHistory,
  }
}
