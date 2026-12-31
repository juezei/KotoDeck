<script setup lang="ts">
import { computed } from 'vue'
import type { BatchCoverReportItem, TitleBatchReport } from '@/api/batchScrape'
import { rankCommunityTitles } from '@/utils/communityTitles'

const props = defineProps<{ report: TitleBatchReport; preview?: boolean; details?: BatchCoverReportItem[] }>()
const rows = computed(() => {
  const byId = new Map(props.details?.map(item => [item.project_id, item]))
  return props.report.items.map(row => {
    const detail = byId.get(row.project_id)
    const candidates = detail?.title_top3 || []
    const { summaries } = rankCommunityTitles(candidates, '')
    return { ...row, detail, candidates, summaries }
  })
})
const kinds: Record<string, string> = { official: '官译', community: '社区', machine: '机翻', local: '本地' }
const emit = defineEmits<{ review: [projectId: string] }>()
const labels = { matched: '命中', needs_confirm: '待确认', blank: '留空' }
</script>

<template>
  <details class="kt-elevated kt-border rounded-lg border p-3">
    <summary class="cursor-pointer font-medium">
      {{ preview ? '译名预览' : '译名补全报告' }} · 命中 {{ report.matched }} · 待确认 {{ report.needs_confirm }} · 留空 {{ report.blank }}
    </summary>
    <ul class="mt-2 max-h-56 space-y-2 overflow-y-auto">
      <li v-for="row in rows" :key="row.project_id" class="kt-border flex items-start justify-between gap-2 border-t pt-2">
        <div class="min-w-0">
          <p class="truncate" :title="row.name">{{ labels[row.status] }} · {{ row.name }}</p>
          <p class="kt-text-sec break-words">{{ row.reason }}</p>
          <p v-if="!preview && row.detail?.adopted_title" class="break-all text-[var(--emerald)]">
            实际采用 · {{ row.detail.adopted_title.text }} · {{ row.detail.adopted_title.source }} {{ row.detail.adopted_title.language }}
          </p>
          <details v-if="row.candidates.length" class="kt-text-sec">
            <summary class="cursor-pointer">译名候选（前三）</summary>
            <ol class="list-inside list-decimal select-text break-all">
              <li v-for="candidate in row.candidates" :key="candidate.id">
                {{ candidate.text }} · {{ candidate.source }} {{ candidate.external_id }} {{ candidate.language }}
                · {{ row.summaries.get(candidate.id)?.label || kinds[candidate.kind] || '来源待核对' }}
                <span v-if="candidate.relation === 'conflict'"> · 身份冲突</span>
                <p v-for="evidence in candidate.usage_evidence" :key="evidence.url" class="kt-text-muted pl-3">
                  {{ evidence.origin_url ? '转载自' : '用法' }} {{ evidence.origin_url || evidence.url }}
                </p>
              </li>
            </ol>
          </details>
          <p v-for="(error, site) in row.detail?.title_source_errors" :key="site" class="break-all text-[var(--amber)]">
            译名渠道 · {{ site }} {{ error }}
          </p>
          <p v-for="(error, site) in row.detail?.community_source_errors" :key="site" class="break-all text-[var(--amber)]">
            社区用法 · {{ site }} {{ error }}
          </p>
        </div>
        <button v-if="row.status === 'needs_confirm'" type="button" class="shrink-0 rounded px-1 text-[var(--accent)]"
          @click="emit('review', row.project_id)">查看详情</button>
      </li>
    </ul>
  </details>
</template>
