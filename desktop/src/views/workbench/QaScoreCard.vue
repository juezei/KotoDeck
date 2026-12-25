<script setup lang="ts">
import { computed } from 'vue'
import { ShieldCheck } from 'lucide-vue-next'
import type { QaReport } from '@/api/workbench'

const props = defineProps<{
  report: QaReport | null
  liveLockedCount?: number
  translatedLines?: number
}>()

const emit = defineEmits<{
  filterQa: []
}>()

const summary = computed(() => props.report?.summary || null)

const effectiveLockedCount = computed(() => {
  if (typeof props.liveLockedCount === 'number' && props.liveLockedCount >= 0) {
    return props.liveLockedCount
  }
  return summary.value?.manual_locked_count ?? 0
})

const effectiveLockedPct = computed(() => {
  const denom = Math.max(
    summary.value?.total_checked ?? 0,
    typeof props.translatedLines === 'number' ? props.translatedLines : 0,
  )
  if (denom <= 0) return 0
  return Number((Math.min(denom, effectiveLockedCount.value) / denom * 100).toFixed(2))
})

const qaStaleHint = computed(() => {
  if (!summary.value || typeof props.translatedLines !== 'number') return ''
  if (props.translatedLines !== summary.value.total_checked) {
    return `当前已翻 ${props.translatedLines} 句，上次质检仅覆盖 ${summary.value.total_checked} 句，建议重新运行质检`
  }
  return ''
})
const gradeClass = computed(() => {
  const g = summary.value?.grade || 'F'
  if (g === 'A') return 'bg-emerald-500/15 text-emerald-600 border-emerald-500/30'
  if (g === 'B') return 'bg-[var(--accent)]/15 text-[var(--accent)] border-[var(--accent)]/30'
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
    class="kt-surface kt-border rounded-xl border p-4"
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
            <ShieldCheck class="h-4 w-4 text-[var(--accent)]" />
            <span class="text-sm font-semibold">翻译质量体检</span>
            <span class="font-mono text-sm font-bold text-[var(--accent)]">
              {{ summary.score }} / 100
            </span>
          </div>
          <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
            质检已检 {{ summary.total_checked }} / {{ summary.total_unique }} 句（覆盖率 {{ summary.coverage_pct }}%） ·
            人工锁定 {{ effectiveLockedCount }} 句（{{ effectiveLockedPct }}%） ·
            待修问题 {{ summary.total_issues }} 处
          </p>
          <p v-if="qaStaleHint" class="mt-0.5 text-[11px] text-amber-600 dark:text-amber-400">
            {{ qaStaleHint }}
          </p>
          <div class="font-semibold text-[var(--text-primary)]">{{ summary.validate_error_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">残留外文</span>
          <div class="font-semibold text-[var(--text-primary)]">{{ summary.residual_foreign_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">人名/术语</span>
          <div class="font-semibold text-[var(--text-primary)]">{{ summary.consistency_issue_pct }}%</div>
        </div>
        <div>
          <span class="text-zinc-400">错位/退化</span>
          <div class="font-semibold text-[var(--text-primary)]">{{ summary.anomaly_pct }}%</div>
        </div>
      </div>
    </div>

    <div v-if="activeCounts.length > 0" class="kt-border mt-3 flex flex-wrap items-center gap-1.5 border-t pt-2.5">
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
