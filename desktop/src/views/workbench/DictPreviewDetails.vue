<script setup lang="ts">
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-vue-next'
import type { DictImportPreview, DictPreviewCategory } from '@/api/dictImport'

defineProps<{
  preview: DictImportPreview
  selectedCategory: DictPreviewCategory | ''
  extracting: boolean
  loadingCategory: boolean
}>()

const emit = defineEmits<{
  (e: 'selectCategory', cat: DictPreviewCategory | ''): void
  (e: 'extractFirst'): void
}>()

const categoryTabs: Array<{ key: DictPreviewCategory | ''; label: string; countKey?: keyof DictImportPreview['counts'] }> = [
  { key: '', label: '全部' },
  { key: 'new', label: '新增', countKey: 'new' },
  { key: 'conflict', label: '冲突', countKey: 'conflict' },
  { key: 'locked', label: '锁定保护', countKey: 'locked' },
  { key: 'same', label: '同译文', countKey: 'same' },
  { key: 'unmatched', label: '未匹配', countKey: 'unmatched' },
  { key: 'token_error', label: '控制符异常', countKey: 'token_error' },
  { key: 'empty_translation', label: '空译文', countKey: 'empty_translation' },
  { key: 'metadata', label: '元数据', countKey: 'metadata' },
]

function formatRate(val: number | null): string {
  return val === null ? '—' : `${val.toFixed(1)}%`
}
</script>

<template>
  <div class="space-y-4 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
    <!-- 未提取提示 -->
    <div
      v-if="preview.rates.coverage_unknown"
      class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-300"
    >
      <div class="flex items-center gap-2">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>{{ preview.rates.coverage_notice || '尚未提取游戏原文，覆盖率未知；建议先提取再比对。' }}</span>
      </div>
      <button
        type="button"
        :disabled="extracting"
        class="inline-flex items-center gap-1.5 rounded-md bg-amber-600 px-3 py-1 font-medium text-white hover:bg-amber-500 disabled:opacity-50"
        @click="emit('extractFirst')"
      >
        <Loader2 v-if="extracting" class="h-3.5 w-3.5 animate-spin" />
        <RefreshCw v-else class="h-3.5 w-3.5" />
        <span>先提取再比对</span>
      </button>
    </div>

    <!-- 双口径比率 + 核心汇总 -->
    <div class="grid grid-cols-2 gap-3 md:grid-cols-4">
      <div class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
        <div class="text-[11px] text-zinc-500">有效词条</div>
        <div class="mt-1 font-mono text-base font-semibold tabular-nums">
          {{ preview.counts.valid_entries.toLocaleString() }}
        </div>
        <div class="mt-0.5 text-[11px] text-zinc-400">
          预计写入 {{ preview.counts.will_apply }} 条
        </div>
      </div>

      <div class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
        <div class="text-[11px] text-zinc-500">词典命中率</div>
        <div class="mt-1 font-mono text-base font-semibold tabular-nums">
          {{ formatRate(preview.rates.dict_hit_rate) }}
        </div>
        <div class="mt-0.5 text-[11px] text-zinc-400">
          命中 {{ preview.counts.matched_valid }} / {{ preview.counts.valid_entries }}
        </div>
      </div>

      <div class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
        <div class="text-[11px] text-zinc-500">应用后游戏覆盖率</div>
        <div class="mt-1 font-mono text-base font-semibold tabular-nums">
          {{ preview.rates.coverage_unknown ? '覆盖率未知' : formatRate(preview.rates.game_coverage_rate) }}
        </div>
        <div class="mt-0.5 text-[11px] text-zinc-400">
          {{
            preview.rates.coverage_unknown
              ? '需先提取游戏文本'
              : `${preview.rates.covered_before} → ${preview.rates.covered_after} / ${preview.rates.extracted_unique_count}`
          }}
        </div>
      </div>

      <div class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
        <div class="text-[11px] text-zinc-500">人工与锁定保护</div>
        <div class="mt-1 font-mono text-base font-semibold tabular-nums">
          {{ preview.counts.locked }}
        </div>
        <div class="mt-0.5 text-[11px] text-zinc-400">
          上下文人工保护 {{ preview.counts.context_manual_protected }} 条
        </div>
      </div>
    </div>

    <!-- 分类筛选胶囊 -->
    <div class="flex flex-wrap items-center gap-1.5">
      <button
        v-for="tab in categoryTabs"
        :key="tab.key || 'all'"
        type="button"
        class="rounded-full border px-2.5 py-1 text-xs transition-colors"
        :class="
          selectedCategory === tab.key
            ? 'border-indigo-500 bg-indigo-500/10 font-medium text-indigo-600 dark:text-indigo-300'
            : 'border-zinc-200 text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5'
        "
        @click="emit('selectCategory', tab.key)"
      >
        <span>{{ tab.label }}</span>
        <span v-if="tab.countKey" class="ml-1 font-mono tabular-nums opacity-75">
          {{ preview.counts[tab.countKey] }}
        </span>
      </button>
      <Loader2 v-if="loadingCategory" class="ml-1 h-3.5 w-3.5 animate-spin text-zinc-400" />
    </div>

    <!-- 逐条原因明细表 -->
    <div class="max-h-60 overflow-y-auto rounded-lg border border-zinc-200 dark:border-white/10">
      <div
        v-if="preview.items.length === 0"
        class="p-6 text-center text-xs text-zinc-400"
      >
        当前筛选分类下暂无词条
      </div>
      <table v-else class="w-full text-left text-xs">
        <thead class="sticky top-0 bg-zinc-100 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400">
          <tr>
            <th class="px-3 py-2 font-medium">原文 / 键</th>
            <th class="px-3 py-2 font-medium">词典译文</th>
            <th class="px-3 py-2 font-medium">处理说明</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-zinc-200 dark:divide-white/10">
          <tr v-for="(item, idx) in preview.items" :key="`${item.raw_key}-${idx}`">
            <td class="max-w-[200px] truncate px-3 py-2 font-mono" :title="item.src || item.raw_key">
              {{ item.src || item.raw_key }}
            </td>
            <td class="max-w-[220px] truncate px-3 py-2" :title="item.dst || item.existing_dst">
              <span>{{ item.dst || '—' }}</span>
              <span
                v-if="item.existing_dst && item.existing_dst !== item.dst"
                class="block truncate text-[11px] text-zinc-400"
              >
                原译：{{ item.existing_dst }}
              </span>
            </td>
            <td class="px-3 py-2 text-zinc-600 dark:text-zinc-300">
              <span
                class="mr-1.5 inline-block rounded px-1.5 py-0.5 font-mono text-[10px]"
                :class="
                  item.will_apply
                    ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                    : 'bg-zinc-200/80 text-zinc-600 dark:bg-white/10 dark:text-zinc-300'
                "
              >
                {{ item.will_apply ? '将写入' : '跳过' }}
              </span>
              <span>{{ item.reason }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
