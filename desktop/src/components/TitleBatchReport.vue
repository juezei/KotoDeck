<script setup lang="ts">
import type { TitleBatchReport } from '@/api/batchScrape'

defineProps<{ report: TitleBatchReport; preview?: boolean }>()
const emit = defineEmits<{ review: [projectId: string] }>()
const labels = { matched: '命中', needs_confirm: '待确认', blank: '留空' }
</script>

<template>
  <details class="kt-elevated kt-border rounded-lg border p-3">
    <summary class="cursor-pointer font-medium">
      {{ preview ? '译名预览' : '译名补全报告' }} · 命中 {{ report.matched }} · 待确认 {{ report.needs_confirm }} · 留空 {{ report.blank }}
    </summary>
    <ul class="mt-2 max-h-56 space-y-2 overflow-y-auto">
      <li v-for="row in report.items" :key="row.project_id" class="kt-border flex items-start justify-between gap-2 border-t pt-2">
        <div class="min-w-0">
          <p class="truncate" :title="row.name">{{ labels[row.status] }} · {{ row.name }}</p>
          <p class="kt-text-sec break-words">{{ row.reason }}</p>
        </div>
        <button v-if="row.status === 'needs_confirm'" type="button" class="shrink-0 rounded px-1 text-[var(--accent)]"
          @click="emit('review', row.project_id)">查看详情</button>
      </li>
    </ul>
  </details>
</template>
