<script setup lang="ts">
import { computed } from 'vue'
import { ShieldCheck } from 'lucide-vue-next'
import type { QaReport } from '@/api/workbench'

const props = defineProps<{
  report: QaReport | null
}>()

const emit = defineEmits<{
  filterQa: []
}>()

const summary = computed(() => props.report?.summary || null)

const gradeClass = computed(() => {
  const g = summary.value?.grade || '-'
  if (g === 'S' || g === 'A') return 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
  if (g === 'B') return 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border-indigo-500/30'
  if (g === 'C') return 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30'
  return 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30'
})

const CATEGORY_LABELS: Record<string, string> = {
  validate_error: '占位符损坏',
  newline_mismatch: '换行不一致',
  residual_english: '残留英文',
  residual_kana: '残留假名',
  name_mismatch: '人名不一致',
  term_mismatch: '术语不一致',
  length_anomaly: '长度异常',
  repetition_degeneration: '重复退化',
  refusal_detected: '拒答残留',
  punctuation_mismatch: '问句错位',
  adjacent_duplicate: '相邻重复',
}

const activeCounts = computed(() =>
  Object.entries(props.report?.counts || {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
)
</script>

<template>
  <div
    v-if="summary"
    class="rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900"
  >
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div class="flex items-center gap-3">
        <div
          class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border font-mono text-lg font-bold"
          :class="gradeClass"
        >
          {{ summary.grade }}
        </div>
        <div>
          <div class="flex items-center gap-2">
            <ShieldCheck class="h-4 w-4 text-indigo-500" />
            <span class="text-sm font-semibold">翻译质量体检</span>
            <span class="font-mono text-sm font-bold text-indigo-600 dark:text-indigo-400">
              {{ summary.score }} / 100
            </span>
          </div>
          <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
            已检 {{ summary.total_checked }} / {{ summary.total_unique }} 句（覆盖率 {{ summary.coverage_pct }}%） ·
            人工锁定 {{ summary.manual_locked_count }} 句（{{ summary.manual_locked_pct }}%） ·
            待修问题 {{ summary.total_issues }} 处
          </p>
        </div>
      </div>

      <div class="grid grid-cols-2 gap-x-5 gap-y-1 font-mono text-[11px] text-zinc-500 sm:grid-cols-4 dark:text-zinc-400">
        <div>
          <span class="text-zinc-400">占位符异常</span>
          <div class="font-semibold text-zinc-800 dark:text-zinc-200">{{ summary.validate_error_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">残留外文</span>
          <div class="font-semibold text-zinc-800 dark:text-zinc-200">{{ summary.residual_foreign_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">人名/术语</span>
          <div class="font-semibold text-zinc-800 dark:text-zinc-200">{{ summary.consistency_issue_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">错位/退化</span>
          <div class="font-semibold text-zinc-800 dark:text-zinc-200">{{ summary.anomaly_pct }}%</div>
        </div>
      </div>
    </div>

    <div v-if="activeCounts.length > 0" class="mt-3 flex flex-wrap items-center gap-1.5 border-t border-zinc-200 pt-2.5 dark:border-white/10">
      <button
        v-for="[cat, cnt] in activeCounts"
        :key="cat"
        type="button"
        class="rounded-md bg-amber-500/12 px-2 py-0.5 text-[11px] text-amber-700 hover:bg-amber-500/20 dark:text-amber-300"
        @click="emit('filterQa')"
      >
        {{ CATEGORY_LABELS[cat] || cat }}: {{ cnt }}
      </button>
    </div>
  </div>
</template>
