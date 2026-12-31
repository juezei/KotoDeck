<script setup lang="ts">
import { textOrigins, textTypes } from './textTypes'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, History, Loader2, Lock, RotateCw } from 'lucide-vue-next'
import type { DictEntry } from '@/api/workbench'
import { onDictionaryShown } from '@/stores/firstGuide'

const props = withDefaults(
  defineProps<{
    items: DictEntry[]
    total: number
    loading: boolean
    loadingMore?: boolean
    savingSrc: string | null
    retranslatingSrc: string | null
    retranslationBlock?: string
  }>(),
  { loadingMore: false },
)

const emit = defineEmits<{
  commit: [entry: DictEntry, nextDst: string]
  retranslate: [entry: DictEntry]
  inspectHistory: [src: string]
  loadMore: []
  locate: [scene: number, entry: number, sceneId?: string, positionId?: string]
}>()

const rowKey = (entry: DictEntry) => entry.position_id ?? entry.src

const EST_ROW_HEIGHT = 52
const OVERSCAN = 8

const scrollerRef = ref<HTMLElement | null>(null)
const notifyShown = inject(onDictionaryShown, null)
// 只有非空词典渲染后才会挂载滚动区，加载中或失败的空表不计入查看。
watch(scrollerRef, el => {
  if (el) notifyShown?.()
}, { flush: 'post' })
const scrollTop = ref(0)
const viewportHeight = ref(540)
const heightRev = ref(0)
const measuredHeights = new Map<string, number>()

const editingSrc = ref<string | null>(null)
const editingDst = ref('')
const editTextareaRef = ref<HTMLTextAreaElement | null>(null)

// 引擎控制符无状态匹配与缓存拆分
const TOKEN_PART_RE = /^(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|\[[^\[\]]*\]|\{[^{}]*\}|<\/?[A-Za-z][^>]*>)$/
const TOKEN_SPLIT_RE = /(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|\[[^\[\]]*\]|\{[^{}]*\}|<\/?[A-Za-z][^>]*>)/g
const tokenCache = new Map<string, Array<{ text: string; isToken: boolean }>>()

function splitTokens(text: string): Array<{ text: string; isToken: boolean }> {
  if (!text) return []
  const hit = tokenCache.get(text)
  if (hit) return hit
  const segs = text
    .split(TOKEN_SPLIT_RE)
    .filter(Boolean)
    .map((part) => ({ text: part, isToken: TOKEN_PART_RE.test(part) }))
  if (tokenCache.size >= 1500) tokenCache.clear()
  tokenCache.set(text, segs)
  return segs
}

function measureRow(src: string, el: unknown) {
  const dom = el instanceof HTMLElement ? el : null
  if (!dom) return
  const h = dom.offsetHeight
  if (h > 0 && measuredHeights.get(src) !== h) {
    measuredHeights.set(src, h)
    heightRev.value += 1
  }
}

const offsets = computed(() => {
  // 依赖 heightRev 使动态测量或展开 textarea 后立即更新虚拟高度
  void heightRev.value
  const list = props.items
  const arr = new Array<number>(list.length + 1)
  arr[0] = 0
  for (let i = 0; i < list.length; i++) {
    arr[i + 1] = arr[i] + (measuredHeights.get(rowKey(list[i])) || EST_ROW_HEIGHT)
  }
  return arr
})

const totalHeight = computed(() => offsets.value[props.items.length] || 0)

function findIndexAtOffset(targetY: number): number {
  const arr = offsets.value
  let lo = 0
  let hi = props.items.length - 1
  if (hi <= 0 || targetY <= 0) return 0
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1
    if (arr[mid + 1] <= targetY) lo = mid + 1
    else if (arr[mid] > targetY) hi = mid - 1
    else return mid
  }
  return Math.min(props.items.length - 1, Math.max(0, lo))
}

const visibleWindow = computed(() => {
  const count = props.items.length
  if (count === 0) return { start: 0, end: 0, offsetY: 0, rows: [] as DictEntry[] }
  const top = Math.max(0, scrollTop.value)
  const vh = Math.max(240, viewportHeight.value)
  const rawStart = findIndexAtOffset(top)
  const rawEnd = findIndexAtOffset(top + vh)
  const start = Math.max(0, rawStart - OVERSCAN)
  const end = Math.min(count, rawEnd + 1 + OVERSCAN)
  return {
    start,
    end,
    offsetY: offsets.value[start] || 0,
    rows: props.items.slice(start, end),
  }
})

function handleScroll(ev: Event) {
  const el = ev.target as HTMLElement | null
  if (!el) return
  scrollTop.value = el.scrollTop
  if (el.clientHeight > 0) viewportHeight.value = el.clientHeight
  const distanceToBottom = el.scrollHeight - (el.scrollTop + el.clientHeight)
  if (distanceToBottom < 320 && props.items.length < props.total && !props.loading && !props.loadingMore) {
    emit('loadMore')
  }
}

function startEdit(entry: DictEntry) {
  editingSrc.value = rowKey(entry)
  editingDst.value = entry.dst || ''
  heightRev.value += 1
  void nextTick(() => {
    const el = Array.isArray(editTextareaRef.value) ? editTextareaRef.value[0] : editTextareaRef.value
    el?.focus()
    el?.select()
  })
}

function submitEdit(entry: DictEntry) {
  if (editingSrc.value !== rowKey(entry)) return
  emit('commit', entry, editingDst.value)
  editingSrc.value = null
  heightRev.value += 1
}

function resetScrollTop() {
  scrollTop.value = 0
  if (scrollerRef.value) scrollerRef.value.scrollTop = 0
}

defineExpose({ resetScrollTop })

let resizeObs: ResizeObserver | null = null

watch(
  () => props.savingSrc,
  (val) => {
    if (!val) heightRev.value += 1
  },
)

onMounted(() => {
  if (scrollerRef.value && scrollerRef.value.clientHeight > 0) {
    viewportHeight.value = scrollerRef.value.clientHeight
  }
  if (typeof ResizeObserver !== 'undefined' && scrollerRef.value) {
    resizeObs = new ResizeObserver((entries) => {
      const cr = entries[0]?.contentRect
      if (cr && cr.height > 0) viewportHeight.value = cr.height
    })
    resizeObs.observe(scrollerRef.value)
  }
})

onBeforeUnmount(() => {
  resizeObs?.disconnect()
})
</script>

<template>
  <div class="kt-surface kt-border overflow-hidden rounded-xl border">
    <div class="kt-bar kt-border kt-text-sec grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_88px] border-b px-4 py-2 text-xs font-medium">
      <span>原文（控制符高亮）</span>
      <span>译文（双击直接编辑并锁定）</span>
      <span class="text-right">操作</span>
    </div>

    <div v-if="loading" class="kt-text-sec flex items-center justify-center py-14 text-sm">
      <Loader2 class="mr-2 h-4 w-4 animate-spin text-[var(--accent)]" />
      <span>加载词典条目...</span>
    </div>

    <div v-else-if="items.length === 0" class="kt-text-muted py-14 text-center text-sm">
      当前筛选条件下没有词典条目
    </div>

    <div
      v-else
      ref="scrollerRef"
      data-test="dict-virtual-scroller"
      class="relative h-[calc(100vh-300px)] min-h-[380px] max-h-[680px] overflow-y-auto"
      @scroll.passive="handleScroll"
    >
      <div class="relative w-full" :style="{ height: `${totalHeight}px` }">
        <div
          class="divide-y divide-[var(--border-subtle)]"
          :style="{ transform: `translateY(${visibleWindow.offsetY}px)` }"
        >
          <div
            v-for="entry in visibleWindow.rows"
            :key="rowKey(entry)"
            :ref="(el) => measureRow(rowKey(entry), el)"
            data-test="dict-virtual-row"
            class="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_88px] items-start gap-3 px-4 py-2.5 text-xs leading-relaxed hover:bg-[var(--bg-hover)]"
          >
            <!-- 原文 -->
            <div class="kt-text-sec min-w-0 break-words whitespace-pre-wrap" :title="entry.dialogue_text ? entry.src : undefined">
              <div class="kt-text-muted mb-1 flex flex-wrap gap-x-2 text-[11px]" :title="entry.file">
                <strong v-if="entry.update_status" class="text-[var(--accent)]">{{ entry.update_status === 'added' ? '更新新增' : '更新改句' }}</strong>
                <span v-if="entry.file" class="max-w-full truncate font-mono">{{ entry.file }}{{ entry.line ? ' · ' + entry.line : '' }}</span>
                <span>{{ textTypes[entry.kind || 'unlabeled'] }}</span><span>{{ entry.speaker || '未标注' }}</span>
                <span>{{ entry.scene_label }}</span>
                <button v-if="entry.scene_index != null && entry.entry_index != null" class="text-[var(--accent)]"
                  @click="emit('locate', entry.scene_index, entry.entry_index, entry.scene_id, entry.position_id)">定位 {{ entry.position }}</button>
                <span v-if="entry.origin">{{ textOrigins[entry.origin] }}</span>
                <span v-if="entry.ocr_region" class="font-mono">框选 {{ entry.ocr_region }}</span>
              </div>
              <p v-if="entry.previous_src" class="kt-text-muted mb-1 line-clamp-3 break-words" :title="entry.previous_src">旧原文 · {{ entry.previous_src }}</p>
              <template v-for="(seg, idx) in splitTokens(entry.dialogue_text ?? entry.src)" :key="idx">
                <span
                  v-if="seg.isToken"
                  class="mx-0.5 inline-block rounded bg-[var(--amber)]/15 px-1 font-mono text-[11px] text-[var(--amber)]"
                >
                  {{ seg.text }}
                </span>
                <span v-else>{{ seg.text }}</span>
              </template>
            </div>

            <!-- 译文（双击编辑） -->
            <div class="min-w-0" data-test="dict-translation" @dblclick="startEdit(entry)">
              <p v-if="entry.previous_dst" class="kt-text-muted mb-1 line-clamp-3 whitespace-pre-wrap break-words" :title="entry.previous_dst">旧译文 · {{ entry.previous_dst }}</p>
              <div v-if="editingSrc === rowKey(entry)" class="space-y-1">
                <div class="flex items-start gap-1.5">
                  <textarea
                    ref="editTextareaRef"
                    v-model="editingDst"
                    rows="2"
                    class="min-w-0 flex-1 rounded-lg border border-[var(--accent)] bg-transparent p-1.5 text-xs outline-none"
                    @keydown.ctrl.enter="submitEdit(entry)"
                    @keydown.esc="editingSrc = null; heightRev++"
                  />
                  <button
                    type="button"
                    :disabled="savingSrc === entry.src"
                    class="kt-accent-btn rounded-lg p-1.5 disabled:opacity-50"
                    title="保存并锁定 (Ctrl+Enter)"
                    @click="submitEdit(entry)"
                  >
                    <Check class="h-3.5 w-3.5" />
                  </button>
                </div>
                <p class="kt-text-muted text-[10px]">Ctrl+Enter 保存锁定 · Esc 取消</p>
              </div>
              <div v-else class="cursor-text break-words whitespace-pre-wrap">
                <span v-if="entry.dst">{{ entry.dst }}</span>
                <span v-else class="kt-text-muted italic">（未翻译，双击输入）</span>
              </div>
            </div>

            <!-- 操作 -->
            <div class="flex items-center justify-end gap-1">
              <span
                v-if="entry.locked"
                class="rounded p-1 text-[var(--emerald)]"
                title="已人工锁定"
              >
                <Lock class="h-3.5 w-3.5" />
              </span>
              <button
                type="button"
                class="kt-border kt-text-muted rounded-md border px-1.5 py-1 text-[11px] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                title="查看该句来源与版本历史"
                @click="emit('inspectHistory', entry.src)"
              >
                <History class="h-3 w-3" />
              </button>
              <button
                type="button"
                :disabled="!!entry.locked || retranslatingSrc === entry.src || !!retranslationBlock"
                class="kt-border kt-text-sec rounded-md border px-2 py-1 text-[11px] hover:bg-[var(--bg-hover)] disabled:opacity-50"
                :title="entry.locked ? '已人工锁定' : retranslationBlock || 'AI 定向重翻本句'"
                @click="emit('retranslate', entry)"
              >
                <Loader2 v-if="retranslatingSrc === entry.src" class="h-3 w-3 animate-spin" />
                <RotateCw v-else class="h-3 w-3" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <div v-if="loadingMore" class="kt-text-muted flex items-center justify-center gap-1.5 py-2.5 text-xs">
        <Loader2 class="h-3.5 w-3.5 animate-spin text-[var(--accent)]" />
        <span>正在继续加载后续条目...</span>
      </div>
    </div>
  </div>
</template>
