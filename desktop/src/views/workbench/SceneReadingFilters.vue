<script setup lang="ts">
import { computed } from 'vue'
import { ListFilter } from 'lucide-vue-next'
import type { SceneFilters } from '@/api/scenes'
import type { SpeakerOption } from '@/api/workbench'
import { textOrigins, textTypes } from './textTypes'

const filters = defineModel<SceneFilters>({ required: true })
const props = defineProps<{ speakers: SpeakerOption[]; readContext: boolean; reading: boolean }>()
const emit = defineEmits<{ apply: []; reset: []; context: [value: boolean] }>()
const count = computed(() => Object.values(filters.value).filter(Boolean).length)
function closeFilters(event: Event) {
  const details = (event.currentTarget as HTMLElement).closest('details')!
  details.open = false
  details.querySelector('summary')?.focus()
}

const statuses = { untranslated: '待译', translated: '已译', locked: '已锁定', qa: 'QA 异常' }
const origins = { static: '静态提取', ...textOrigins }
const choices = computed(() => [
  { key: 'speaker_id', label: '人物', items: props.speakers.filter(s => !s.id.startsWith('@role:')).map(s => [s.id, s.label + ' · ' + s.count]) },
  { key: 'kind', label: '类型', items: Object.entries(textTypes) },
  { key: 'origin', label: '来源', items: Object.entries(origins) },
  { key: 'status', label: '翻译状态', items: Object.entries(statuses) },
] as const)
</script>

<template>
  <details class="relative text-xs" @keydown.esc.stop="closeFilters">
    <summary class="kt-border flex cursor-pointer list-none items-center gap-1.5 rounded-md border px-2 py-1.5">
      <ListFilter class="h-3.5 w-3.5" /> 筛选 <span v-if="count" class="text-[var(--accent)]">{{ count }}</span>
    </summary>
    <form class="kt-surface kt-border absolute right-0 z-20 mt-1 grid w-48 gap-2 rounded-lg border p-3 shadow-lg"
      @submit.prevent="emit('apply'); closeFilters($event)">
      <label v-for="field in choices" :key="field.key" class="grid gap-1">
        {{ field.label }}
        <select v-model="filters[field.key]" :aria-label="field.label" class="kt-border kt-elevated min-w-0 rounded border p-1.5">
          <option value="">全部</option>
          <option v-for="[value, label] in field.items" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label v-if="reading" class="flex items-center gap-1.5">
        <input type="checkbox" :checked="readContext" @change="emit('context', ($event.target as HTMLInputElement).checked)" />
        显示前后句
      </label>
      <div class="flex justify-between gap-2">
        <button type="button" class="kt-text-sec" @click="emit('reset')">重置筛选</button>
        <button type="submit" class="kt-accent-btn rounded px-2 py-1">应用</button>
      </div>
    </form>
  </details>
</template>
