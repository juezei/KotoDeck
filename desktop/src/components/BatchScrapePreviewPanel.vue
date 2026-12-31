<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle } from 'lucide-vue-next'
import type { BatchScrapePreviewResult, ScrapeCandidate } from '@/api/batchScrape'
import { getTaskPercent, type TaskItem } from '@/api/projects'
import TitleProvenance from '@/components/TitleProvenance.vue'
import CoverProvenance from '@/components/CoverProvenance.vue'

const props = defineProps<{
  preview: BatchScrapePreviewResult | null
  pickedCandidates: Record<string, ScrapeCandidate | null>
  selectedApplyCount: number
  taskState: TaskItem | null
  running: boolean
}>()

const emit = defineEmits<{
  pick: [projectId: string, candidate: ScrapeCandidate | null]
  batchPick: [updates: Record<string, ScrapeCandidate | null>]
}>()

const filterTab = ref<'all' | 'needs_confirm' | 'ready' | 'skipped'>('all')

watch(
  () => props.preview,
  (val) => {
    if (val && val.needs_confirm > 0 && val.ready === 0) {
      filterTab.value = 'needs_confirm'
    } else {
      filterTab.value = 'all'
    }
  },
  { immediate: true }
)

const visibleItems = computed(() => {
  const list = props.preview?.items || []
  if (filterTab.value === 'all') return list
  return list.filter((it) => it.status === filterTab.value)
})

const pendingItems = computed(() =>
  (props.preview?.items || []).filter((it) => it.status === 'needs_confirm')
)

function batchPickPending(mode: 'first' | 'skip') {
  const updates: Record<string, ScrapeCandidate | null> = {}
  for (const it of pendingItems.value) {
    updates[it.project_id] = mode === 'first' ? (it.candidates?.[0] || null) : null
  }
  emit('batchPick', updates)
}

const progressObj = computed(() => (props.taskState?.progress || {}) as Record<string, unknown>)
</script>

<template>
  <!-- 预览与低置信待确认队列 -->
  <div v-if="preview" class="kt-elevated kt-border space-y-3 rounded-lg border p-3">
    <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
      <span>
        预览完成：可安全应用 {{ preview.ready }} · 待确认队列 {{ preview.needs_confirm }} · 跳过 {{ preview.skipped }}
      </span>
      <span class="text-[var(--accent)]">已选 {{ selectedApplyCount }} 款</span>
    </div>

    <details v-if="preview.timing?.count" class="kt-text-muted text-[11px]">
      <summary class="cursor-pointer">查询耗时 · 共 {{ preview.timing.total_ms }} ms · 每款 P50 {{ preview.timing.p50_ms }} ms · P95 {{ preview.timing.p95_ms }} ms</summary>
      <div class="max-h-32 overflow-y-auto">
        <div v-for="item in preview.items" :key="item.project_id" class="flex gap-2">
          <span class="max-w-48 truncate" :title="item.name">{{ item.name }}</span>
          <span class="shrink-0">{{ item.elapsed_ms }} ms</span>
          <span class="min-w-0 break-all">{{ Object.entries(item.requests_by_host || {}).map(([host, count]) => host + ' × ' + count).join(' · ') || '无独立请求' }}</span>
        </div>
      </div>
    </details>

    <div v-if="preview.needs_confirm > 0" class="flex flex-wrap items-center justify-between gap-2 text-[11px]">
      <div class="flex flex-wrap items-center gap-1">
        <button
          v-for="tab in [
            { key: 'all', label: `全部 (${preview.items.length})` },
            { key: 'needs_confirm', label: `待确认队列 (${preview.needs_confirm})` },
            { key: 'ready', label: `安全匹配 (${preview.ready})` },
            { key: 'skipped', label: `跳过 (${preview.skipped})` },
          ] as const"
          :key="tab.key"
          type="button"
          class="rounded-md border px-2 py-0.5 transition-colors"
          :class="
            filterTab === tab.key
              ? 'border-[var(--accent)] bg-[var(--accent)]/15 font-medium text-[var(--accent)]'
              : 'kt-surface kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
          "
          @click="filterTab = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>
      <div class="flex items-center gap-1.5">
        <button
          type="button"
          class="kt-surface kt-border kt-text-sec rounded border px-2 py-0.5 hover:bg-[var(--bg-hover)]"
          @click="batchPickPending('skip')"
        >
          待确认全跳过
        </button>
        <button
          type="button"
          class="rounded border border-[var(--amber)]/40 bg-[var(--amber)]/10 px-2 py-0.5 text-[var(--amber)] hover:bg-[var(--amber)]/18"
          @click="batchPickPending('first')"
        >
          待确认全采首项
        </button>
      </div>
    </div>

    <div
      v-if="preview.source_errors && Object.keys(preview.source_errors).length > 0"
      class="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300"
    >
      部分数据源连接异常（可检查网络/代理或取消勾选对应源）：
      {{ Object.entries(preview.source_errors).map(([k, v]) => `${k} (${v})`).join('；') }}
    </div>

    <div class="max-h-60 space-y-2 overflow-y-auto">
      <div
        v-for="item in visibleItems"
        :key="item.project_id"
        class="kt-surface kt-border rounded-md border p-2.5"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-medium">{{ item.name }}</span>
          <span
            class="rounded px-1.5 py-0.5 text-[10px]"
            :class="
              item.status === 'ready'
                ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                : item.status === 'needs_confirm'
                  ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
                  : 'kt-elevated kt-text-sec'
            "
          >
            {{ item.status === 'ready' ? '安全匹配' : item.status === 'needs_confirm' ? '低置信待确认' : '跳过' }}
          </span>
        </div>

        <div v-if="item.status === 'ready' && item.selected" class="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-zinc-500">
          <div class="flex min-w-0 items-center gap-2">
            <img
              v-if="item.cover_url || item.selected.cover_url"
              :src="item.cover_url || item.selected.cover_url"
              :alt="item.selected.title_zh || item.selected.original_title"
              referrerpolicy="no-referrer"
              class="kt-border h-9 w-12 shrink-0 rounded border object-cover"
            />
            <span class="truncate">
              将补全：{{ Object.keys(item.proposed).concat(item.cover_url ? ['cover'] : []).join('、') }}
              （{{ item.selected.title_zh || item.selected.original_title }}）
              <TitleProvenance v-if="item.proposed.title_zh" :item="item.selected" />
              <CoverProvenance :item="item.selected" />
            </span>
          </div>
          <label class="inline-flex shrink-0 cursor-pointer items-center gap-1">
            <input
              type="checkbox"
              class="accent-[var(--accent)]"
              :checked="Boolean(pickedCandidates[item.project_id])"
              @change="(e) => emit('pick', item.project_id, (e.target as HTMLInputElement).checked ? (item.selected || null) : null)"
            />
            <span>应用</span>
          </label>
        </div>

        <div v-else-if="item.status === 'needs_confirm'" class="mt-2 space-y-1.5">
          <p class="flex items-center gap-1 text-[11px] text-amber-700 dark:text-amber-300">
            <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
            <span>{{ item.reason }}</span>
          </p>
          <div class="space-y-1">
            <label class="flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-500">
              <input
                type="radio"
                :name="`pick_${item.project_id}`"
                :checked="pickedCandidates[item.project_id] === null"
                @change="emit('pick', item.project_id, null)"
              />
              <span>跳过此游戏，保留原名留空（推荐）</span>
            </label>
            <label
              v-for="(cand, ci) in item.candidates"
              :key="`${item.project_id}_${ci}`"
              class="flex cursor-pointer items-start gap-2 text-[11px]"
            >
              <input
                type="radio"
                :name="`pick_${item.project_id}`"
                class="mt-1"
                :checked="pickedCandidates[item.project_id] === cand"
                @change="emit('pick', item.project_id, cand)"
              />
              <img
                v-if="cand.cover_url"
                :src="cand.cover_url"
                :alt="cand.title_zh || cand.original_title"
                referrerpolicy="no-referrer"
                class="kt-border h-9 w-12 shrink-0 rounded border object-cover"
              />
              <span class="min-w-0 flex-1">
                <strong>{{ cand.title_zh || cand.original_title }}</strong>
                <TitleProvenance v-if="cand.title_zh" :item="cand" />
                <CoverProvenance :item="cand" />
                <span class="text-zinc-400"> · {{ cand.source }} · 分数 {{ cand.score }}{{ cand.developer ? ` · ${cand.developer}` : '' }}</span>
                <span v-if="cand.reasons.length" class="block text-[10px] text-amber-600 dark:text-amber-400">
                  {{ cand.reasons.join('；') }}
                </span>
              </span>
            </label>
          </div>
        </div>
        <p v-else-if="item.reason" class="mt-1 text-[11px] kt-text-sec">
          {{ item.reason }}
        </p>
      </div>
    </div>
  </div>

  <!-- 实时进度 -->
  <div v-if="taskState" class="space-y-2 rounded-lg border border-[var(--accent)]/30 bg-[var(--accent)]/8 p-3">
    <div class="flex items-center justify-between font-mono text-[11px]">
      <span class="truncate text-[var(--accent)]">
        {{ running ? `正在刮削：${String(progressObj.current_name || '准备中...')}` : taskState.status === 'done' ? '批量刮削已完成' : `任务状态：${taskState.status}` }}
      </span>
      <span class="shrink-0 font-semibold">{{ getTaskPercent(taskState) }}%</span>
    </div>
    <div class="h-1.5 w-full overflow-hidden rounded-full bg-[var(--accent)]/20">
      <div class="h-full rounded-full bg-[var(--accent)] transition-all" :style="{ width: `${getTaskPercent(taskState)}%` }" />
    </div>
    <p class="font-mono text-[11px] kt-text-sec">
      进度 {{ Number(progressObj.done || 0) }} / {{ Number(progressObj.total || 0) }} ·
      更新 {{ Number(progressObj.updated || 0) }} · 待确认 {{ Number(progressObj.needs_confirm || 0) }} ·
      跳过 {{ Number(progressObj.skipped || 0) }} · 失败 {{ Number(progressObj.failed || 0) }}
    </p>
  </div>
</template>
