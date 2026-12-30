<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Copy, Eye, Loader2, Lock, MessageSquareText, ScanText, X } from 'lucide-vue-next'
import { waitForBackendReady, type ProjectSummary } from '@/api/client'
import {
  hideOverlayWindow,
  isTauriRuntime,
  listenActiveProjectChanged,
  listenOcrTrigger,
  notifyOverlayReady,
  readStoredActiveProjectId,
  runScreenOcr,
  showOverlayWindow,
  syncNativeBridgeToBackend,
} from '@/api/overlay'
import { openLogsDirectory } from '@/api/launchHelper'
import { fetchProjects, fetchRunningGames, getProjectDisplayTitle } from '@/api/projects'
import { saveOverrideEntry } from '@/api/workbench'
import { listenObservationOverlayHidden } from '@/api/runtimeObservations'
import OverlayLiveProofreadPanel from '@/components/OverlayLiveProofreadPanel.vue'
import { namedAsync } from '@/components/asyncView'

const LiveOcrOverlayPanel = namedAsync(
  'LiveOcrOverlayPanel',
  () => import('@/components/LiveOcrOverlayPanel.vue'),
)
const RuntimeObservationsPanel = namedAsync(
  'RuntimeObservationsPanel',
  () => import('@/components/RuntimeObservationsPanel.vue'),
)
type OverlayTab = 'ocr' | 'continuous' | 'live' | 'observations'

const activeTab = ref<OverlayTab>('ocr')
const opacityLevel = ref<number>(0.9)
const backendReady = ref(false)
const statusText = ref('正在连接本地后端...')

const projects = ref<ProjectSummary[]>([])
const selectedProjectId = ref('')
const selectedEngine = computed(() => projects.value.find((project) => project.id === selectedProjectId.value)?.engine)

// OCR 状态
const capturing = ref(false)
const ocrLines = ref<Array<{ src: string; dst: string }>>([])
const ocrEngine = ref('')
const ocrWarning = ref('')
const ocrError = ref('')
const busySrc = ref<string | null>(null)
const flashTip = ref('')

let unlistenTrigger: (() => void) | null = null
let unlistenProject: (() => void) | null = null
let overlayHiddenListener: Promise<(() => void) | undefined> | undefined
let activeProjectId = readStoredActiveProjectId()

watch(selectedProjectId, () => {
  ocrLines.value = []
  ocrEngine.value = ''
  ocrWarning.value = ''
  ocrError.value = ''
}, { flush: 'sync' })

const panelStyle = computed(() => ({
  backgroundColor: `rgba(9, 9, 11, ${opacityLevel.value})`,
}))

function showTip(msg: string) {
  flashTip.value = msg
  window.setTimeout(() => {
    if (flashTip.value === msg) flashTip.value = ''
  }, 2200)
}

function cycleOpacity() {
  if (opacityLevel.value >= 0.96) opacityLevel.value = 0.72
  else if (opacityLevel.value >= 0.85) opacityLevel.value = 0.98
  else opacityLevel.value = 0.9
}

function leaveObservations() {
  if (activeTab.value === 'observations') activeTab.value = 'ocr'
}

function hideCompanion() {
  leaveObservations()
  return hideOverlayWindow()
}

async function syncProjectsAndActive() {
  try {
    const [pRes, rRes] = await Promise.all([
      fetchProjects(),
      fetchRunningGames().catch(() => ({ running: [] })),
    ])
    projects.value = pRes.projects || []
    const rawRunning = rRes.running as unknown
    const runningList = Array.isArray(rawRunning)
      ? rawRunning
      : rawRunning && typeof rawRunning === 'object'
        ? Object.values(rawRunning as Record<string, { project_id?: string }>)
        : []
    const runningId = runningList[0]?.project_id || ''
    if (activeProjectId && projects.value.some((p) => p.id === activeProjectId)) {
      selectedProjectId.value = activeProjectId
    } else if (runningId && projects.value.some((p) => p.id === runningId)) {
      selectedProjectId.value = runningId
    } else if (!projects.value.some((p) => p.id === selectedProjectId.value)) {
      selectedProjectId.value = projects.value[0]?.id || ''
    }
  } catch {
    // ignore transient sync error
  }
}

async function handleCaptureOcr() {
  if (capturing.value) return
  activeTab.value = 'ocr'
  if (!backendReady.value) {
    try {
      await waitForBackendReady(2500)
      backendReady.value = true
      statusText.value = ''
    } catch {
      ocrError.value = '本地后端未连接，无法发起截屏 OCR，请确认 KotoDeck 主程序正在运行或点击「打开日志」排查'
      return
    }
  }
  capturing.value = true
  const projectId = selectedProjectId.value
  ocrError.value = ''
  ocrWarning.value = ''
  try {
    try {
      await hideOverlayWindow()
    } catch {
      // 隐藏失败不阻断发起截屏请求
    }
    if (!isTauriRuntime()) {
      await new Promise((r) => window.setTimeout(r, 80))
    }
    const res = await runScreenOcr(projectId, 'auto', 'erase')
    if (selectedProjectId.value !== projectId) return
    if (res.cancelled) {
      const tip =
        res.warning ||
        (res.reason_code === 'box_too_small'
          ? '框选区域过小，请按住鼠标左键拖出一个矩形区域'
          : '已取消框选截屏')
      ocrWarning.value = tip
      showTip(tip)
    } else if (res.error) {
      ocrError.value = res.error
      ocrLines.value = []
    } else {
      const normalized = (res.lines || [])
        .map((ln) => ({ src: String(ln.src ?? ln.text ?? '').trim(), dst: String(ln.dst ?? '').trim() }))
        .filter((ln) => ln.src || ln.dst)
      if (normalized.length === 0 && (res.ocr_text || (res.translated && !res.warning))) {
        normalized.push({ src: String(res.ocr_text || '').trim(), dst: String(res.translated || '').trim() })
      }
      ocrLines.value = normalized
      ocrEngine.value = res.ocr_lang ? `${res.engine || 'winocr'} (${res.ocr_lang})` : (res.engine || '')
      ocrWarning.value = res.warning || ''
      if (normalized.length === 0 && !ocrWarning.value) {
        ocrWarning.value = '未识别到有效文字，请放大框选范围或确认画面清晰度'
      }
    }
  } catch (err) {
    if (selectedProjectId.value === projectId) {
      ocrError.value = err instanceof Error ? err.message : '截屏 OCR 失败'
    }
  } finally {
    capturing.value = false
    try {
      await showOverlayWindow(false)
    } catch {
      // ignore
    }
  }
}

async function handleOpenLogs() {
  try {
    await openLogsDirectory('')
  } catch {
    showTip('无法自动打开日志目录，请到安装目录 logs/ 下查看 kotodeck.log')
  }
}

async function copyText(text: string) {
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    showTip('已复制译文')
  } catch {
    showTip('复制失败')
  }
}

async function saveToDict(src: string, dst: string) {
  if (!selectedProjectId.value || !src || !dst.trim()) {
    showTip('请先选择关联游戏并确保译文非空')
    return
  }
  busySrc.value = src
  try {
    await saveOverrideEntry(selectedProjectId.value, src, dst.trim())
    showTip('已保存并锁定译文（局内热生效）')
  } catch (err) {
    showTip(err instanceof Error ? err.message : '保存失败')
  } finally {
    busySrc.value = null
  }
}

onMounted(async () => {
  document.documentElement.classList.add('dark')
  document.documentElement.style.background = 'transparent'
  document.body.style.background = 'transparent'
  overlayHiddenListener = listenObservationOverlayHidden(leaveObservations).catch(() => undefined)

  // 先注册全局热键触发监听，避免等待后端握手期间漏接事件
  unlistenTrigger = await listenOcrTrigger(() => {
    void handleCaptureOcr()
  })
  unlistenProject = await listenActiveProjectChanged((id) => {
    if (activeProjectId === id) return
    activeProjectId = id
    if (projects.value.some((p) => p.id === id)) selectedProjectId.value = id
    else if (backendReady.value) void syncProjectsAndActive()
  })
  activeProjectId = readStoredActiveProjectId()

  try {
    await waitForBackendReady(8000)
    backendReady.value = true
    statusText.value = ''
    await syncNativeBridgeToBackend().catch(() => {})
    await syncProjectsAndActive()
  } catch (err) {
    statusText.value = err instanceof Error ? err.message : '未连接到 KotoDeck 后端'
  }

  // 主动向 Tauri 原生层握手就绪并消费首次懒创建窗口积压的 Alt+Q 截屏请求
  const shouldTriggerInitialOcr = await notifyOverlayReady().catch(() => false)
  if (shouldTriggerInitialOcr) {
    void handleCaptureOcr()
  }
})

onBeforeUnmount(() => {
  unlistenTrigger?.()
  unlistenProject?.()
  void overlayHiddenListener?.then((unlisten) => unlisten?.())
})
</script>

<template>
  <div
    class="flex h-screen flex-col overflow-hidden rounded-xl border border-white/15 text-zinc-100 backdrop-blur-md select-none"
    :style="panelStyle"
  >
    <!-- 顶部可拖拽标题栏 -->
    <header
      data-tauri-drag-region
      class="flex shrink-0 items-center justify-between gap-2 border-b border-white/10 px-3 py-2"
    >
      <div data-tauri-drag-region class="flex min-w-0 items-center gap-1.5">
        <img src="/favicon.svg" alt="" class="h-4 w-4 shrink-0 rounded" />
        <span data-tauri-drag-region class="truncate text-xs font-semibold tracking-tight">
          KotoDeck 悬浮窗
        </span>
      </div>

      <div class="flex items-center gap-1">
        <button
          type="button"
          class="rounded p-1 text-zinc-400 hover:bg-white/10 hover:text-zinc-100"
          :title="`切换透明度（当前 ${Math.round(opacityLevel * 100)}%）`"
          @click="cycleOpacity"
        >
          <Eye class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          class="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
          title="隐藏悬浮窗"
          @click="hideCompanion"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </header>

    <!-- 关联游戏 + Tab 切换 -->
    <div class="flex shrink-0 flex-col gap-2 border-b border-white/10 px-3 py-2">
      <select
        v-model="selectedProjectId"
        class="w-full rounded-lg border border-white/10 bg-zinc-900/90 px-2.5 py-1 text-xs text-zinc-200 outline-none focus:border-[var(--accent)]"
      >
        <option value="">（通用模式 · 不绑定特定游戏）</option>
        <option v-for="p in projects" :key="p.id" :value="p.id">
          {{ getProjectDisplayTitle(p) }}
        </option>
      </select>

      <div class="grid grid-cols-4 gap-1 rounded-lg bg-white/5 p-0.5 text-xs">
        <button
          type="button"
          class="inline-flex items-center justify-center gap-1 rounded-md py-1 transition-colors"
          :class="activeTab === 'ocr' ? 'kt-accent-btn font-medium' : 'text-zinc-400 hover:text-zinc-200'"
          @click="activeTab = 'ocr'"
        >
          <ScanText class="h-3.5 w-3.5" />
          <span>单次截屏</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center gap-1 rounded-md py-1 transition-colors"
          :class="activeTab === 'continuous' ? 'kt-accent-btn font-medium' : 'text-zinc-400 hover:text-zinc-200'"
          @click="activeTab = 'continuous'"
        >
          <ScanText class="h-3.5 w-3.5" />
          <span>连续 OCR</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center gap-1 rounded-md py-1 transition-colors"
          :class="activeTab === 'live' ? 'kt-accent-btn font-medium' : 'text-zinc-400 hover:text-zinc-200'"
          @click="activeTab = 'live'"
        >
          <MessageSquareText class="h-3.5 w-3.5" />
          <span>局内修译</span>
        </button>
        <button type="button" class="rounded-md px-1 py-1 transition-colors"
          :class="activeTab === 'observations' ? 'kt-accent-btn font-medium' : 'text-zinc-400 hover:text-zinc-200'"
          :aria-pressed="activeTab === 'observations'" @click="activeTab = 'observations'">运行期查漏</button>
      </div>
    </div>

    <!-- 主内容区 -->
    <main class="min-h-0 flex-1 overflow-y-auto p-3 select-text">
      <div v-if="!backendReady && (activeTab !== 'ocr' || !ocrError)" class="py-10 text-center text-xs text-zinc-400">
        {{ statusText || '正在连接本地后端...' }}
      </div>

      <!-- Tab 1: 截屏 OCR -->
      <div v-else-if="activeTab === 'ocr'" class="space-y-3">
        <button
          type="button"
          :disabled="capturing"
          class="kt-accent-btn flex w-full items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium disabled:opacity-50"
          @click="handleCaptureOcr"
        >
          <Loader2 v-if="capturing" class="h-3.5 w-3.5 animate-spin" />
          <ScanText v-else class="h-3.5 w-3.5" />
          <span>{{ capturing ? '正在截屏并识别翻译...' : '框选截屏并翻译（支持全局热键 Alt+Q）' }}</span>
        </button>

        <div
          v-if="ocrError"
          role="alert"
          class="space-y-2 rounded-lg border border-rose-500/35 bg-rose-500/10 p-2.5 text-xs text-rose-300"
        >
          <p class="break-words leading-snug">{{ ocrError }}</p>
          <div class="flex items-center justify-end gap-2">
            <button
              type="button"
              class="rounded border border-rose-400/40 px-2 py-0.5 text-[11px] font-medium hover:bg-rose-500/15"
              @click="handleOpenLogs"
            >
              打开日志
            </button>
            <button
              type="button"
              class="text-[11px] opacity-75 hover:opacity-100"
              @click="ocrError = ''"
            >
              关闭
            </button>
          </div>
        </div>
        <div
          v-if="ocrWarning"
          role="status"
          class="space-y-1.5 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-xs text-amber-200"
        >
          <p class="break-words leading-snug">{{ ocrWarning }}</p>
          <div class="flex items-center justify-end gap-2">
            <button
              type="button"
              class="rounded border border-amber-400/40 px-2 py-0.5 text-[11px] font-medium hover:bg-amber-500/15"
              @click="handleOpenLogs"
            >
              打开日志
            </button>
            <button
              type="button"
              class="text-[11px] opacity-75 hover:opacity-100"
              @click="ocrWarning = ''"
            >
              关闭
            </button>
          </div>
        </div>

        <div
          v-if="capturing && ocrLines.length === 0"
          class="flex items-center justify-center gap-2 rounded-lg border border-white/10 bg-white/5 py-8 text-xs text-zinc-300"
        >
          <Loader2 class="h-4 w-4 animate-spin text-[var(--accent)]" />
          <span>正在框选并识别翻译，请稍候...</span>
        </div>

        <div v-else-if="ocrLines.length === 0 && !capturing && !ocrError && !ocrWarning" class="py-10 text-center text-xs text-zinc-500">
          按下全局热键或点击上方按钮框选游戏画面，<br />识别与译文将显示在这里
        </div>

        <div v-else class="space-y-2">
          <div v-for="(line, idx) in ocrLines" :key="idx" class="space-y-1.5 rounded-lg border border-white/10 bg-white/5 p-2.5 text-xs">
            <p v-if="line.src" class="break-words text-[11px] text-zinc-400">{{ line.src }}</p>
            <p class="break-words text-sm leading-relaxed" :class="line.dst ? 'text-zinc-100' : 'text-amber-300/80 italic'">
              {{ line.dst || '（暂无译文，请检查上方提示或大模型配置）' }}
            </p>
            <div class="flex items-center justify-end gap-1.5 pt-1">
              <button v-if="line.dst || line.src" type="button" class="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-0.5 text-[11px] text-zinc-300 hover:bg-white/10" @click="copyText(line.dst || line.src)">
                <Copy class="h-3 w-3" /><span>复制</span>
              </button>
              <button v-if="selectedProjectId && line.src && line.dst" type="button" :disabled="busySrc === line.src" class="inline-flex items-center gap-1 rounded border border-[var(--accent)]/40 bg-[var(--accent)]/15 px-2 py-0.5 text-[11px] text-[var(--accent)] hover:bg-[var(--accent)]/25 disabled:opacity-50" @click="saveToDict(line.src, line.dst)">
                <Lock class="h-3 w-3" /><span>写入词库</span>
              </button>
            </div>
          </div>
          <p v-if="ocrEngine" class="text-right font-mono text-[10px] text-zinc-500">OCR 引擎：{{ ocrEngine }}</p>
        </div>
      </div>

      <!-- Tab 1.5: 局内连续 OCR（区域记忆 / 稳定帧 / 失焦暂停 / 历史搜索 / 校对回写） -->
      <LiveOcrOverlayPanel
        v-else-if="activeTab === 'continuous'"
        :project-id="selectedProjectId"
        @tip="showTip"
      />

      <RuntimeObservationsPanel v-else-if="activeTab === 'observations'"
        :project-id="selectedProjectId" :engine="selectedEngine" />

      <!-- Tab 2: 局内最近 20 句实时修译 -->
      <OverlayLiveProofreadPanel
        v-else
        :project-id="selectedProjectId"
        :backend-ready="backendReady"
        :active="activeTab === 'live'"
        @tip="showTip"
      />
    </main>

    <!-- 底部轻提示条 -->
    <footer
      v-if="flashTip"
      class="shrink-0 border-t border-white/10 bg-[var(--accent)]/20 px-3 py-1 text-center text-[11px] text-[var(--accent)]"
    >
      {{ flashTip }}
    </footer>
  </div>
</template>
