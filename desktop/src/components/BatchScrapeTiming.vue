<script setup lang="ts">
import type { BatchCoverReportItem, BatchTiming } from '@/api/batchScrape'

defineProps<{ items: BatchCoverReportItem[]; timing?: BatchTiming; preview?: boolean }>()
</script>

<template>
  <details v-if="timing?.count" class="kt-text-sec space-y-1 text-[11px]">
    <summary class="cursor-pointer">
      {{ preview ? '查询' : '批次' }}耗时 · 共 {{ timing.total_ms }} ms · 每款 P50 {{ timing.p50_ms }} ms · P95 {{ timing.p95_ms }} ms
    </summary>
    <p v-if="timing.requests?.count">
      请求 {{ timing.requests.count }} 次 · P50 {{ timing.requests.p50_ms }} ms · P95 {{ timing.requests.p95_ms }} ms
    </p>
    <div class="max-h-32 overflow-y-auto">
      <div v-for="item in items" :key="item.project_id" class="flex gap-2">
        <span class="max-w-48 truncate" :title="item.name">{{ item.name }}</span>
        <span class="shrink-0">{{ item.elapsed_ms }} ms</span>
        <span class="min-w-0 break-all">{{ Object.entries(item.requests_by_host || {}).map(([host, count]) => host + ' × ' + count).join(' · ') || '无独立请求' }}</span>
      </div>
    </div>
  </details>
</template>
