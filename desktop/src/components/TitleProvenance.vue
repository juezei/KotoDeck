<script setup lang="ts">
import { computed } from 'vue'
import type { TitleProvenance } from '@/api/client'

const props = defineProps<{ item: TitleProvenance & { source?: string; external_id?: string } }>()
const kinds: Record<string, string> = {
  official: '官译', community: '社区译名', manual: '手工命名', machine: '机翻', local: '本地译名',
}
const sources: Record<string, string> = {
  local: '本地名称库', game_files: '游戏文件', local_name: '目录名', manual: '手工输入',
  steam: 'Steam', dlsite: 'DLsite', bangumi: 'Bangumi', vndb: 'VNDB', ymgal: '月幕',
  llm: 'AI 生成', google: 'Google 翻译', google_fallback: '在线翻译', search_title_zh: '历史检索词', machine: '历史机翻',
  youdao: '有道翻译', mymemory: 'MyMemory',
}
const description = computed(() => {
  const item = props.item
  const kind = kinds[item.title_zh_kind || ''] || '译名性质未知'
  const source = item.title_zh_source || item.source || ''
  const evidence = Array.isArray(item.title_zh_evidence) && item.title_zh_evidence.length ? item.title_zh_evidence : [
    { source, external_id: item.external_id, locale: item.title_zh_locale },
  ]
  const details = evidence.filter(Boolean).map((row) => [
    row.source && row.source !== source ? sources[row.source] || row.source : '', row.external_id, row.locale,
  ].filter(Boolean).join(' '))
  return [kind, sources[source] || source || '来源未知', ...details].filter(Boolean).join(' · ')
})
</script>

<template>
  <span class="kt-text-sec block truncate text-[11px]" :title="description">{{ description }}</span>
</template>
