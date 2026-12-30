<script setup lang="ts">
import { computed } from 'vue'
import type { CoverAsset } from '@/api/projectCovers'
import { coverChannelLabel } from '@/api/projectMetadata'

const props = defineProps<{
  item: Partial<CoverAsset> & { source?: string; external_id?: string; release_id?: string }
  expanded?: boolean
}>()

const description = computed(() => {
  const item = props.item
  const source = item.cover_source || item.source || ''
  const entry = item.cover_external_id || (source === item.source ? item.external_id : '')
  const edition = [item.cover_release_id ?? item.release_id, item.cover_edition_title].filter(Boolean).join(' · ')
  const size = item.cover_width && item.cover_height ? item.cover_width + '×' + item.cover_height : ''
  return [item.cover_role || '用途未标注', edition || '发行版未标注', [coverChannelLabel(source), entry].filter(Boolean).join(' '),
    item.cover_language, size, item.cover_reason].filter(Boolean).join(' · ')
})
</script>

<template>
  <span v-if="item.cover_url" class="kt-text-sec block text-[11px]" :class="expanded ? 'break-all' : 'truncate'"
    :title="description">{{ description }}</span>
</template>
