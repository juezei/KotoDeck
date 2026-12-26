<script setup lang="ts">
import { computed, onBeforeUnmount, ref, toRef, watch } from 'vue'
import {
  Check,
  Crosshair,
  History,
  Languages,
  Loader2,
  Lock,
  Pause,
  Play,
  Search,
  Trash2,
} from 'lucide-vue-next'
import {
  activateOcrRegion,
  correctOcrEntry,
  deleteOcrRegion,
  fetchOcrRegions,
  pickAndSaveOcrRegion,
  type LiveOcrTickResponse,
  type OcrHistoryItem,
  type OcrRegionItem,
} from '@/api/liveOcr'
import { hideOverlayWindow, showOverlayWindow } from '@/api/overlay'

import { useLiveOcrLoop } from '@/composables/useLiveOcrLoop'

const props = defineProps<{ projectId: string }>()
const emit = defineEmits<{ tip: [msg: string] }>()

const regions = ref<OcrRegionItem[]>([])
const activeRegionId = ref('')
const regionNameInput = ref('')
const picking = ref(false)

const showBilingual = ref(true)
const {
  running, requireFocus, currentResult, tickWarning, tickError, statusBadge, startLoop, stopLoop,
  showHistory, historyQuery, historyItems, loadingHistory, loadHistory,
} = useLiveOcrLoop(toRef(props, 'projectId'), activeRegionId)

const editingSrc = ref<string | null>(null)
const editingDst = ref('')
const savingCorrection = ref(false)

let projectGeneration = 0
let regionRequest = 0

function cacheLabel(item: LiveOcrTickResponse | OcrHistoryItem) {
  const source = item.cache_source || item.source
  if (source === 'manual') return '人工锁定'
  if (source === 'ocr') return 'OCR 缓存'
  if (source === 'project' || (source && source !== 'cache')) return '项目词库'
  return '来源未知'
}

const activeRegion = computed(
  () => regions.value.find((r) => r.id === activeRegionId.value) || null
)

async function loadRegions() {
  if (!props.projectId) return
  const request = ++regionRequest
  try {
    const res = await fetchOcrRegions(props.projectId)
    if (request !== regionRequest) return
    regions.value = res.regions || []
    activeRegionId.value = res.active_region_id || ''
  } catch (err) {
    if (request === regionRequest) emit('tip', err instanceof Error ? err.message : '加载区域失败')
  }
}

async function handlePickRegion() {
  if (!props.projectId || picking.value) return
  stopLoop()
  const project = props.projectId
  const request = ++regionRequest
  picking.value = true
  try {
    await hideOverlayWindow()
    await new Promise((r) => window.setTimeout(r, 120))
    if (request !== regionRequest) return
    const res = await pickAndSaveOcrRegion(project, regionNameInput.value.trim())
    if (request !== regionRequest) return
    if (res.cancelled) {
      emit('tip', '已取消框选区域')
    } else if (res.regions) {
      regions.value = res.regions
      activeRegionId.value = res.active_region_id || ''
      regionNameInput.value = ''
      emit('tip', `已记住区域：${res.region?.name || '新区域'}`)
    }
  } catch (err) {
    if (request === regionRequest) emit('tip', err instanceof Error ? err.message : '框选区域失败')
  } finally {
    picking.value = false
    try {
      await showOverlayWindow(false)
    } catch {
      // ignore in browser mode
    }
  }
}

async function handleSelectRegion(ev: Event) {
  const rid = (ev.target as HTMLSelectElement).value
  if (!rid || !props.projectId) return
  const request = ++regionRequest
  try {
    const res = await activateOcrRegion(props.projectId, rid)
    if (request !== regionRequest) return
    activeRegionId.value = res.active_region_id || rid
    emit('tip', '已切换默认识别区域')
  } catch (err) {
    if (request === regionRequest) emit('tip', err instanceof Error ? err.message : '切换区域失败')
  }
}

async function handleDeleteRegion() {
  if (!props.projectId || !activeRegionId.value) return
  stopLoop()
  const request = ++regionRequest
  try {
    const res = await deleteOcrRegion(props.projectId, activeRegionId.value)
    if (request !== regionRequest) return
    regions.value = res.regions || []
    activeRegionId.value = res.active_region_id || ''
    emit('tip', '已删除该记忆区域')
  } catch (err) {
    if (request === regionRequest) emit('tip', err instanceof Error ? err.message : '删除区域失败')
  }
}

function startCorrect(src: string, dst: string) {
  editingSrc.value = src
  editingDst.value = dst || ''
}

async function commitCorrection(src: string) {
  if (!props.projectId || !src || !editingDst.value.trim()) return
  const generation = projectGeneration
  savingCorrection.value = true
  try {
    const res = await correctOcrEntry(props.projectId, src, editingDst.value.trim(), activeRegionId.value)
    if (generation !== projectGeneration) return
    if (currentResult.value && currentResult.value.src === src) {
      currentResult.value = { ...currentResult.value, dst: res.dst, source: 'manual', cache_source: 'manual', cache_hit: true }
    }
    for (const h of historyItems.value) {
      if (h.src === src) {
        h.dst = res.dst
        h.corrected = true
        h.source = 'manual'
        h.cache_source = 'manual'
      }
    }
    editingSrc.value = null
    emit('tip', '已回写词库并锁定（下次识别直接命中缓存）')
  } catch (err) {
    if (generation === projectGeneration) emit('tip', err instanceof Error ? err.message : '回写校对失败')
  } finally {
    if (generation === projectGeneration) savingCorrection.value = false
  }
}

watch(() => props.projectId, () => {
  projectGeneration++
  regionRequest++
  regions.value = []
  activeRegionId.value = ''
  regionNameInput.value = ''
  editingSrc.value = null
  editingDst.value = ''
  savingCorrection.value = false
  void loadRegions()
}, { immediate: true, flush: 'sync' })

onBeforeUnmount(() => {
  projectGeneration++
  regionRequest++
})
</script>

<template>
  <div class="space-y-2.5 text-xs">
    <div v-if="!projectId" class="py-8 text-center text-zinc-500">
      请在上方先选择当前游玩的游戏
    </div>

    <template v-else>
      <!-- 1. 区域记忆与控制栏 -->
      <div class="space-y-2 rounded-lg border border-white/10 bg-white/5 p-2.5">
        <div class="flex items-center gap-1.5">
          <select
            :value="activeRegionId"
            aria-label="选择记忆区域"
            class="min-w-0 flex-1 rounded border border-white/10 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-[var(--accent)]"
            @change="handleSelectRegion"
          >
            <option v-if="regions.length === 0" value="">尚未记住识别区域</option>
            <option v-for="r in regions" :key="r.id" :value="r.id">
              {{ r.name }} ({{ r.box.x2 - r.box.x1 }}×{{ r.box.y2 - r.box.y1 }})
            </option>
          </select>

          <button
            v-if="activeRegion"
            type="button"
            title="删除当前记忆区域"
            class="rounded border border-white/10 p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
            @click="handleDeleteRegion"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>

        <div class="flex items-center gap-1.5">
          <input
            v-model="regionNameInput"
            type="text"
            placeholder="区域名（如：对话框）"
            class="min-w-0 flex-1 rounded border border-white/10 bg-zinc-950/80 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-[var(--accent)]"
          />
          <button
            type="button"
            :disabled="picking"
            class="inline-flex shrink-0 items-center gap-1 rounded border border-[var(--accent)]/40 bg-[var(--accent)]/15 px-2.5 py-1 text-[11px] text-[var(--accent)] hover:bg-[var(--accent)]/25 disabled:opacity-50"
            @click="handlePickRegion"
          >
            <Loader2 v-if="picking" class="h-3 w-3 animate-spin" />
            <Crosshair v-else class="h-3 w-3" />
            <span>框选记住区域</span>
          </button>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-0.5">
          <div class="flex flex-wrap items-center gap-2.5 text-[11px] text-zinc-300">
            <label class="inline-flex cursor-pointer items-center gap-1">
              <input v-model="requireFocus" type="checkbox" />
              <span>失焦暂停</span>
            </label>
            <label class="inline-flex cursor-pointer items-center gap-1">
              <input v-model="showBilingual" type="checkbox" />
              <span>双语显示</span>
            </label>
          </div>

          <div class="flex items-center gap-1.5">
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded border border-white/10 px-2 py-1 text-[11px] text-zinc-300 hover:bg-white/10"
              @click="showHistory = !showHistory"
            >
              <History class="h-3 w-3" />
              <span>{{ showHistory ? '隐藏历史' : '历史搜索' }}</span>
            </button>

            <button
              type="button"
              :disabled="!activeRegion"
              class="inline-flex items-center gap-1 rounded px-2.5 py-1 text-[11px] font-medium text-white disabled:opacity-40"
              :class="running ? 'bg-amber-600 hover:bg-amber-500' : 'bg-emerald-600 hover:bg-emerald-500'"
              @click="running ? stopLoop() : startLoop()"
            >
              <Pause v-if="running" class="h-3 w-3" />
              <Play v-else class="h-3 w-3" />
              <span>{{ running ? '暂停连续识别' : '开始连续识别' }}</span>
            </button>
          </div>
        </div>
      </div>

      <!-- 状态与错误提示 -->
      <div class="flex items-center justify-between px-0.5 text-[11px] text-zinc-400">
        <span class="inline-flex items-center gap-1">
          <Languages class="h-3 w-3 text-[var(--accent)]" />
          <span>状态：{{ statusBadge }}</span>
        </span>
        <span v-if="currentResult?.cache_hit" class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
          {{ cacheLabel(currentResult) }} · 缓存零费用命中
        </span>
      </div>

      <div v-if="tickError" class="rounded border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] text-rose-300">
        {{ tickError }}
      </div>
      <div v-if="tickWarning" class="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200">
        {{ tickWarning }}
      </div>

      <!-- 2. 当前双语识别展示与局内校对回写 -->
      <div
        v-if="currentResult?.src"
        class="space-y-1.5 rounded-lg border border-[var(--accent)]/30 bg-white/5 p-2.5"
      >
        <p v-if="showBilingual" class="break-words text-[11px] text-zinc-400">
          {{ currentResult.src }}
        </p>

        <div v-if="editingSrc === currentResult.src" class="space-y-1.5">
          <textarea
            v-model="editingDst"
            rows="2"
            aria-label="校对译文"
            class="w-full rounded border border-[var(--accent)] bg-zinc-950/90 p-1.5 text-xs text-zinc-100 outline-none"
            @keydown.esc="editingSrc = null"
          />
          <div class="flex justify-end gap-1.5">
            <button
              type="button"
              :disabled="savingCorrection"
              class="kt-accent-btn inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium"
              @click="commitCorrection(currentResult.src!)"
            >
              <Check class="h-3 w-3" />
              <span>回写锁定</span>
            </button>
            <button
              type="button"
              class="rounded border border-white/10 px-2 py-0.5 text-[11px] text-zinc-400"
              @click="editingSrc = null"
            >
              取消
            </button>
          </div>
        </div>

        <div v-else class="flex items-start justify-between gap-2">
          <p
            class="flex-1 cursor-text break-words text-sm leading-relaxed hover:text-[var(--accent)]"
            :class="currentResult.dst ? 'text-zinc-100' : 'text-amber-300/80 italic'"
            title="点击进行局内校对并回写词库"
            @click="startCorrect(currentResult.src!, currentResult.dst || '')"
          >
            {{ currentResult.dst || '（暂无译文，请检查上方提示或大模型配置）' }}
          </p>
          <button
            type="button"
            title="校对并锁定回写词库"
            class="shrink-0 rounded border border-white/10 px-1.5 py-0.5 text-[10px] text-zinc-300 hover:bg-white/10"
            @click="startCorrect(currentResult.src!, currentResult.dst || '')"
          >
            <Lock class="h-3 w-3" />
          </button>
        </div>
      </div>

      <!-- 3. OCR 历史搜索 -->
      <div v-if="showHistory" class="space-y-2 rounded-lg border border-white/10 bg-zinc-950/70 p-2.5">
        <form class="flex items-center gap-1.5" @submit.prevent="loadHistory">
          <div class="relative flex-1">
            <Search class="pointer-events-none absolute top-1/2 left-2 h-3 w-3 -translate-y-1/2 text-zinc-500" />
            <input
              v-model="historyQuery"
              type="text"
              placeholder="搜索 OCR 历史原文或译文..."
              class="w-full rounded border border-white/10 bg-zinc-900 py-1 pr-2 pl-6 text-[11px] text-zinc-200 outline-none focus:border-[var(--accent)]"
            />
          </div>
          <button
            type="submit"
            :disabled="loadingHistory"
            class="rounded border border-white/10 px-2 py-1 text-[11px] text-zinc-300 hover:bg-white/10"
          >
            搜索
          </button>
        </form>

        <div v-if="historyItems.length === 0" class="py-3 text-center text-[11px] text-zinc-500">
          暂无匹配的 OCR 历史记录
        </div>
        <div v-else class="max-h-40 space-y-1.5 overflow-y-auto">
          <div
            v-for="h in historyItems"
            :key="h.id"
            class="rounded border border-white/10 bg-white/5 p-2 text-[11px]"
          >
            <div class="flex items-center justify-between gap-2 text-zinc-400">
              <span class="truncate">{{ h.src }}</span>
              <span v-if="h.cache_hit && !h.corrected" class="shrink-0 text-[10px]">{{ cacheLabel(h) }}</span>
              <span v-if="h.corrected" class="shrink-0 text-[10px] text-emerald-400">已校对</span>
            </div>
            <div class="mt-0.5 flex items-center justify-between gap-2 text-zinc-100">
              <span class="break-words">{{ h.dst }}</span>
              <button
                type="button"
                class="shrink-0 text-[10px] text-[var(--accent)] hover:underline"
                @click="startCorrect(h.src, h.dst); currentResult = { ok: true, status: 'translated', src: h.src, dst: h.dst }"
              >
                校对
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
