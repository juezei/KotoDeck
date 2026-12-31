<script setup lang="ts">
import { ref, watch } from 'vue'
import { Coins, Loader2, RefreshCw } from 'lucide-vue-next'
import { fetchProjectEstimate, type ProjectEstimateResponse } from '@/api/budgetQueue'
import type { TranslationScope } from '@/api/workbench'
import { scopeLabels } from './translationScope'

const props = defineProps<{
  projectId: string
  modelValue: number
  refreshKey?: string | number
  scope?: TranslationScope
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: number): void
  (e: 'estimate', value?: ProjectEstimateResponse['estimated']): void
}>()

const loading = ref(false)
const estimate = ref<ProjectEstimateResponse | null>(null)

let requestId = 0
async function loadEstimate() {
  const request = ++requestId
  loading.value = true
  estimate.value = null
  emit('estimate')
  try {
    const result = await fetchProjectEstimate(props.projectId, props.scope ?? 'missing')
    if (request !== requestId || !result.estimated) return
    estimate.value = result
    emit('estimate', result.estimated)
  } catch {
    // 估算失败时保留预算输入和重试入口。
  } finally {
    if (request === requestId) loading.value = false
  }
}

function onBudgetInput(ev: Event) {
  const raw = Number((ev.target as HTMLInputElement).value)
  emit('update:modelValue', Number.isFinite(raw) && raw > 0 ? raw : 0)
}

function fmtTok(n?: number): string {
  const v = Number(n || 0)
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`
  return String(v)
}

watch([() => props.projectId, () => props.refreshKey, () => props.scope], loadEstimate, { immediate: true })
</script>

<template>
  <div class="kt-surface kt-border rounded-xl border p-4 text-xs">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <Coins class="h-4 w-4 text-amber-500" />
        <span class="text-sm font-semibold">费用预估、实际用量与预算控制</span>
        <span
          v-if="estimate?.price_label"
          class="kt-elevated rounded px-1.5 py-0.5 font-mono text-[11px] kt-text-sec"
        >
          {{ estimate.price_label }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <label class="inline-flex items-center gap-1.5 text-zinc-600 dark:text-zinc-300">
          <span>本次预算上限 (¥，0=不限)：</span>
          <input
            type="number"
            min="0"
            step="0.5"
            :value="modelValue"
            aria-label="预算上限"
            class="kt-elevated kt-border w-20 rounded-md border px-2 py-1 font-mono text-xs tabular-nums outline-none focus:border-[var(--accent)]"
            @input="onBudgetInput"
          />
        </label>
        <button
          type="button"
          :disabled="loading"
          class="kt-border inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="loadEstimate"
        >
          <Loader2 v-if="loading" class="h-3 w-3 animate-spin" />
          <RefreshCw v-else class="h-3 w-3" />
          <span>刷新估算</span>
        </button>
      </div>
    </div>

    <p v-if="!estimate" class="kt-text-sec mt-2" role="status">{{ loading ? '正在估价…' : '估价暂不可用，请刷新估算' }}</p>
    <div v-else class="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
      <!-- 预估用量 -->
      <div class="kt-elevated kt-border rounded-lg border px-3 py-2">
        <div class="flex items-center justify-between text-[11px] kt-text-sec">
          <span>{{ scopeLabels[scope ?? 'missing'] }}（{{ estimate.estimated.missing_lines }} 条 / {{ estimate.estimated.batches }} 批）</span>
          <span class="font-mono font-semibold text-[var(--accent)]">
            预估 ¥{{ estimate.estimated.cost_cny.toFixed(4) }}
          </span>
        </div>
        <div class="mt-1 font-mono text-[11px] tabular-nums text-zinc-500 dark:text-zinc-400">
          预估输入 {{ fmtTok(estimate.estimated.input_tokens) }} · 输出 {{ fmtTok(estimate.estimated.output_tokens) }} tokens
        </div>
      </div>

      <!-- 实际累计用量 -->
      <div class="kt-elevated kt-border rounded-lg border px-3 py-2">
        <div class="flex items-center justify-between text-[11px] kt-text-sec">
          <span>本项目历史实际用量（累计 {{ estimate.actual.runs_count }} 次任务）</span>
          <span class="font-mono font-semibold text-emerald-600 dark:text-emerald-400">
            实际 ¥{{ estimate.actual.total_cost_cny.toFixed(4) }}
          </span>
        </div>
        <div class="mt-1 font-mono text-[11px] tabular-nums text-zinc-500 dark:text-zinc-400">
          实际输入 {{ fmtTok(estimate.actual.total_prompt_tokens) }}（缓存 {{ fmtTok(estimate.actual.total_cached_tokens) }}）· 输出 {{ fmtTok(estimate.actual.total_completion_tokens) }} tokens
        </div>
      </div>
    </div>
  </div>
</template>
