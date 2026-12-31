<script setup lang="ts">
import { computed } from 'vue'
import { Loader2, Plug, RotateCcw } from 'lucide-vue-next'
import type { TaskCompletionReport } from '@/api/taskReport'

const props = defineProps<{
  report: TaskCompletionReport
  retrying?: boolean
  mounting?: boolean
  compact?: boolean
}>()

const emit = defineEmits<{
  (e: 'retryFailed'): void
  (e: 'continueMount'): void
}>()

const badgeClass = computed(() => {
  if (props.report.outcome === 'success') {
    return 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
  }
  if (props.report.outcome === 'partial') {
    return 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
  }
  if (props.report.outcome === 'failed') {
    return 'bg-rose-500/15 text-rose-700 dark:text-rose-300'
  }
  return 'bg-zinc-200 text-zinc-700 dark:bg-white/10 dark:text-zinc-300'
})

const mountClass = computed(() => {
  if (props.report.mountStatus === 'mounted') return 'text-emerald-600 dark:text-emerald-400'
  if (props.report.mountStatus === 'failed') return 'text-rose-600 dark:text-rose-400'
  if (props.report.mountStatus === 'skipped_on_failure') return 'text-amber-600 dark:text-amber-400'
  return 'text-zinc-500 dark:text-zinc-400'
})

function fmt(v: number | null): string {
  return v === null ? '--' : String(v)
}
</script>

<template>
  <div
    v-if="report.hasReport"
    class="kt-elevated kt-border rounded-lg border"
    :class="compact ? 'mt-2.5 p-2.5 text-xs' : 'mt-4 p-3.5 text-xs'"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          v-if="!(compact && report.outcome === 'cancelled')"
          class="rounded px-1.5 py-0.5 font-medium"
          :class="badgeClass"
        >
          {{ report.outcomeLabel }}
        </span>
        <span class="font-mono tabular-nums kt-text-sec">
          复用 {{ fmt(report.reused) }}
        </span>
        <span class="font-mono tabular-nums text-emerald-700 dark:text-emerald-300">
          新增 {{ fmt(report.translated) }}
        </span>
        <span
          class="font-mono tabular-nums"
          :class="(report.failed ?? 0) > 0 ? 'font-semibold text-rose-600 dark:text-rose-400' : 'text-zinc-500'"
        >
          失败 {{ fmt(report.failed) }}
        </span>
        <span class="font-mono tabular-nums text-zinc-500 dark:text-zinc-400">
          跳过 {{ fmt(report.skipped) }}
        </span>
        <span class="font-medium" :class="mountClass">
          挂载：{{ report.mountLabel }}
        </span>
      </div>

      <p v-if="report.costs" class="kt-text-sec text-xs tabular-nums">{{ report.costs }}</p>
      <div v-if="report.canRetryFailed || report.canContinueMount" class="flex flex-wrap items-center gap-2">
        <button
          v-if="report.canRetryFailed"
          type="button"
          :disabled="retrying"
          class="inline-flex items-center gap-1 rounded-md bg-amber-600 px-2.5 py-1 font-medium text-white hover:bg-amber-500 disabled:opacity-50"
          @click="emit('retryFailed')"
        >
          <Loader2 v-if="retrying" class="h-3 w-3 animate-spin" />
          <RotateCcw v-else class="h-3 w-3" />
          <span>仅重试失败项</span>
        </button>

        <button
          v-if="report.canContinueMount"
          type="button"
          :disabled="mounting"
          class="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 px-2.5 py-1 font-medium text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300"
          @click="emit('continueMount')"
        >
          <Loader2 v-if="mounting" class="h-3 w-3 animate-spin" />
          <Plug v-else class="h-3 w-3" />
          <span>{{ report.mountStatus === 'failed' ? '重试挂载' : '继续挂载' }}</span>
        </button>
      </div>
    </div>

    <p v-if="report.mountError && !compact" class="mt-1.5 text-[11px] text-rose-600 dark:text-rose-400">
      挂载错误：{{ report.mountError }}
    </p>
  </div>
</template>
