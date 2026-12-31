<script setup lang="ts">
import { computed } from 'vue'
import type { BatchCoverReportItem } from '@/api/batchScrape'
import type { CoverAsset } from '@/api/projectCovers'

function describe(asset: CoverAsset & { file?: string }) {
  return [asset.cover_source, asset.cover_external_id, asset.cover_release_id, asset.cover_role,
    asset.cover_url || asset.file].filter(Boolean).join(' · ')
}

const props = defineProps<{ items: BatchCoverReportItem[] }>()
const rows = computed(() => props.items.filter(item => item.cover_status))
const labels: Record<NonNullable<BatchCoverReportItem['cover_status']>, string> = {
  ready: '已核验候选', applied: '已采用', no_result: '无结果', needs_review: '待核验或冲突',
  channel_unavailable: '渠道不可用或限流', download_failed: '下载失败', invalid_image: '图片质检失败',
  manual_protected: '手选保护', existing: '已有封面',
}
const summary = computed(() => {
  const counts = new Map<string, number>()
  for (const item of rows.value) {
    const label = labels[item.cover_status!]
    counts.set(label, (counts.get(label) || 0) + 1)
  }
  return Array.from(counts, ([label, count]) => label + ' ' + count).join(' · ')
})
</script>

<template>
  <details v-if="rows.length" class="kt-elevated kt-border rounded-lg border p-3 text-xs">
    <summary class="cursor-pointer">封面报告 · {{ summary }}</summary>
    <ul class="mt-2 max-h-48 space-y-1.5 overflow-y-auto">
      <li v-for="item in rows" :key="item.project_id" class="break-words">
        {{ item.name }} · {{ item.cover_reason }}
        <p v-if="item.adopted_cover" class="select-text break-all text-[var(--emerald)]">实际采用 · {{ describe(item.adopted_cover) }}</p>
        <details v-if="item.cover_top3?.length" class="kt-text-sec">
          <summary class="cursor-pointer">封面候选（前三）</summary>
          <ol class="list-inside list-decimal select-text break-all">
            <li v-for="asset in item.cover_top3" :key="asset.cover_url">{{ describe(asset) }}</li>
          </ol>
        </details>
        <span v-for="(error, source) in item.cover_source_errors" :key="source" class="block break-all text-[var(--amber)]">
          封面渠道 · {{ source === 'steamgriddb' ? 'SteamGridDB' : source }} {{ error }}
        </span>
      </li>
    </ul>
  </details>
</template>
