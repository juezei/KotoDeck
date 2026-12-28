<script setup lang="ts">
import { textTypes } from './textTypes'
import type { SpeakerOption } from '@/api/workbench'
const filters = defineModel<{speaker_id: string; kind: string; scene: string}>({ required: true })
defineProps<{speakers: SpeakerOption[]}>()
</script>

<template>
  <div class="flex flex-wrap items-center gap-2 text-xs">
    <select class="kt-border kt-elevated max-w-36 rounded-lg border px-2 py-1.5" :value="filters.speaker_id" aria-label="词典人物"
      @change="filters = { ...filters, speaker_id: ($event.target as HTMLSelectElement).value }">
      <option value="">全部人物</option>
      <option v-for="actor in speakers" :key="actor.id" :value="actor.id">{{ actor.label }}</option>
    </select>
    <select class="kt-border kt-elevated rounded-lg border px-2 py-1.5" :value="filters.kind" aria-label="文本类型"
      @change="filters = { ...filters, kind: ($event.target as HTMLSelectElement).value }">
      <option value="">全部类型</option>
      <option v-for="(name, key) in textTypes" :key="key" :value="key">{{ name }}</option>
      <option value="gap">缺口</option>
    </select>
    <input class="kt-border w-32 rounded-lg border bg-transparent px-2 py-1.5" placeholder="场景名（回车）" :value="filters.scene"
      @change="filters = { ...filters, scene: ($event.target as HTMLInputElement).value.trim() }" />
  </div>
</template>
