<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Check,
  Copy,
  Eye,
  Loader2,
  Lock,
  MessageSquareText,
  RefreshCw,
  RotateCw,
  ScanText,
  X,
} from 'lucide-vue-next'
import { waitForBackendReady, type ProjectSummary } from '@/api/client'
import {
  fetchLiveRecent,
  hideOverlayWindow,
  listenOcrTrigger,
  notifyOverlayReady,
  runScreenOcr,
  showOverlayWindow,
  syncNativeBridgeToBackend,
  type LiveRecentItem,
} from '@/api/overlay'
import { fetchProjects, fetchRunningGames, getProjectDisplayTitle } from '@/api/projects'
import { retranslateSingleLine, saveOverrideEntry } from '@/api/workbench'
import { namedAsync } from '@/components/asyncView'

const LiveOcrOverlayPanel = namedAsync(
  'LiveOcrOverlayPanel',
  () => import('@/components/LiveOcrOverlayPanel.vue'),
)
type OverlayTab = 'ocr' | 'continuous' | 'live'

const activeTab = ref<OverlayTab>('ocr')
const opacityLevel = ref<number>(0.9)
const backendReady = ref(false)
const statusText = ref('正在连接本地后端...')

const projects = ref<ProjectSummary[]>([])
const selectedProjectId = ref('')

// OCR 状态
const capturing = ref(false)
const ocrLines = ref<Array<{ src: string; dst: string }>>([])
const ocrEngine = ref('')
const ocrWarning = ref('')
const ocrError = ref('')

// 局内实时最近 20 句
const liveItems = ref<LiveRecentItem[]>([])
const loadingLive = ref(false)
const editingSrc = ref<string | null>(null)
const editingDst = ref('')
const busySrc = ref<string | null>(null)
const flashTip = ref('')

let pollTimer: number | null = null
let unlistenTrigger: (() => void) | null = null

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
    if (runningId && projects.value.some((p) => p.id === runningId)) {
      selectedProjectId.value = runningId
    } else if (!selectedProjectId.value && projects.value.length > 0) {
      selectedProjectId.value = projects.value[0].id
    }
  } catch {
    // ignore transient sync error
  }
}

async function refreshLiveRecent() {
  if (!backendReady.value || !selectedProjectId.value) return
  loadingLive.value = true
  try {
    const res = await fetchLiveRecent(selectedProjectId.value)
    liveItems.value = (res.items || []).slice(0, 20)
  } catch {
    // ignore polling error
  } finally {
    loadingLive.value = false
  }
}

async function handleCaptureOcr() {
  if (!backendReady.value || capturing.value) return
  activeTab.value = 'ocr'
  capturing.value = true
  ocrError.value = ''
  ocrWarning.value = ''
  try {
    await hideOverlayWindow()
    await new Promise((r) => window.setTimeout(r, 120))
    const res = await runScreenOcr(selectedProjectId.value, 'auto', 'erase')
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
    ocrError.value = err instanceof Error ? err.message : '截屏 OCR 失败'
  } finally {
    capturing.value = false
    try {
      await showOverlayWindow(false)
    } catch {
      // ignore
    }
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
    const res = await saveOverrideEntry(selectedProjectId.value, src, dst.trim())
    const found = liveItems.value.find((x) => x.src === src)
    if (found) {
      found.dst = res.dst
      found.locked = res.locked
    }
    editingSrc.value = null
    showTip('已保存并锁定译文（局内热生效）')
  } catch (err) {
    showTip(err instanceof Error ? err.message : '保存失败')
  } finally {
    busySrc.value = null
  }
}

async function retranslateItem(src: string, oldDst: string, target: { dst: string }) {
  if (!selectedProjectId.value || !src) {
    showTip('请先选择关联游戏')
    return
  }
  busySrc.value = src
  try {
    const res = await retranslateSingleLine(selectedProjectId.value, src, oldDst)
    target.dst = res.dst
    showTip('AI 重翻完成')
  } catch (err) {
    showTip(err instanceof Error ? err.message : '重翻失败')
  } finally {
    busySrc.value = null
  }
}

function startEdit(it: LiveRecentItem) {
  editingSrc.value = it.src
  editingDst.value = it.dst || ''
}

watch(selectedProjectId, () => {
  if (activeTab.value === 'live') refreshLiveRecent()
})

watch(activeTab, (tab) => {
  if (tab === 'live') refreshLiveRecent()
})

onMounted(async () => {
  document.documentElement.classList.add('dark')
  document.documentElement.style.background = 'transparent'
  document.body.style.background = 'transparent'

  // 先注册全局热键触发监听，避免等待后端握手期间漏接事件
  unlistenTrigger = await listenOcrTrigger(() => {
    void handleCaptureOcr()
  })

  try {
    await waitForBackendReady(8000)
    backendReady.value = true
    statusText.value = ''
    syncNativeBridgeToBackend().catch(() => {})
    await syncProjectsAndActive()
  } catch (err) {
    statusText.value = err instanceof Error ? err.message : '未连接到 KotoDeck 后端'
  }

  // 主动向 Tauri 原生层握手就绪并消费首次懒创建窗口积压的 Alt+Q 截屏请求
  const shouldTriggerInitialOcr = await notifyOverlayReady().catch(() => false)
  if (shouldTriggerInitialOcr && backendReady.value) {
    void handleCaptureOcr()
  }

  pollTimer = window.setInterval(() => {
    if (activeTab.value === 'live' && backendReady.value && selectedProjectId.value && !editingSrc.value) {
      refreshLiveRecent()
    }
  }, 2500)
})

onBeforeUnmount(() => {
  if (pollTimer !== null) window.clearInterval(pollTimer)
  unlistenTrigger?.()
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
          @click="hideOverlayWindow"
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

      <div class="grid grid-cols-3 gap-1 rounded-lg bg-white/5 p-0.5 text-xs">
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
      </div>
    </div>

    <!-- 主内容区 -->
    <main class="min-h-0 flex-1 overflow-y-auto p-3 select-text">
      <div v-if="!backendReady" class="py-10 text-center text-xs text-zinc-400">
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

        <div v-if="ocrError" class="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">{{ ocrError }}</div>
        <div v-if="ocrWarning" class="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">{{ ocrWarning }}</div>

        <div v-if="ocrLines.length === 0 && !capturing && !ocrError && !ocrWarning" class="py-10 text-center text-xs text-zinc-500">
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

      <!-- Tab 2: 局内最近 20 句实时修译 -->
      <div v-else class="space-y-2.5">
        <div class="flex items-center justify-between text-[11px] text-zinc-400">
          <span>最近游戏内出现的对白（自动刷新）</span>
          <button
            type="button"
            :disabled="loadingLive"
            class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-white/10"
            @click="refreshLiveRecent"
          >
            <RefreshCw class="h-3 w-3" :class="{ 'animate-spin': loadingLive }" />
            <span>刷新</span>
          </button>
        </div>

        <div v-if="!selectedProjectId" class="py-10 text-center text-xs text-zinc-500">
          请在上方先选择当前游玩的游戏
        </div>
        <div v-else-if="liveItems.length === 0" class="py-10 text-center text-xs text-zinc-500">
          暂无局内捕获记录（挂载补丁并进入游戏推进对白后自动出现）
        </div>
        <div v-else class="space-y-2">
          <div
            v-for="it in liveItems"
            :key="it.src"
            class="space-y-1.5 rounded-lg border border-white/10 bg-white/5 p-2.5 text-xs"
          >
            <p class="break-words text-[11px] text-zinc-400">{{ it.src }}</p>

            <div v-if="editingSrc === it.src" class="space-y-1.5">
              <textarea
                v-model="editingDst"
                rows="2"
                class="w-full rounded border border-[var(--accent)] bg-zinc-950/90 p-1.5 text-xs text-zinc-100 outline-none"
                @keydown.esc="editingSrc = null"
              />
              <div class="flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  :disabled="busySrc === it.src"
                  class="kt-accent-btn inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium"
                  @click="saveToDict(it.src, editingDst)"
                >
                  <Check class="h-3 w-3" />
                  <span>保存锁定</span>
                </button>
                <button
                  type="button"
                  class="rounded border border-white/10 px-2 py-0.5 text-[11px] text-zinc-400 hover:bg-white/10"
                  @click="editingSrc = null"
                >
                  取消
                </button>
              </div>
            </div>

            <div v-else class="flex items-start justify-between gap-2">
              <p
                class="flex-1 cursor-text break-words text-xs leading-relaxed text-zinc-100 hover:text-[var(--accent)]"
                title="点击编辑并锁定"
                @click="startEdit(it)"
              >
                {{ it.dst || '（未翻译，点击录入）' }}
              </p>
              <div class="flex shrink-0 items-center gap-1">
                <Lock v-if="it.locked" class="h-3 w-3 text-emerald-400" />
                <button
                  type="button"
                  :disabled="busySrc === it.src"
                  title="AI 单句重翻"
                  class="rounded p-1 text-zinc-400 hover:bg-white/10 hover:text-[var(--accent)]"
                  @click="retranslateItem(it.src, it.dst, it)"
                >
                  <Loader2 v-if="busySrc === it.src" class="h-3 w-3 animate-spin" />
                  <RotateCw v-else class="h-3 w-3" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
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
