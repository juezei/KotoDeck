<script setup lang="ts">
import { computed } from 'vue'
import type { SceneEntry } from '@/api/scenes'
import { textOrigins, textTypes } from './textTypes'

const props = defineProps<{ rows: SceneEntry[]; showContext: boolean }>()
const emit = defineEmits<{ locate: [row: SceneEntry]; review: [row: SceneEntry] }>()
const blocks = computed(() => {
  const result: SceneEntry[][] = []
  for (const row of props.rows) {
    const previous = result.at(-1)?.[0]
    if (row.display_group && previous?.display_group === row.display_group && previous.scene?.index === row.scene?.index) {
      result.at(-1)!.push(row)
    } else {
      result.push([row])
    }
  }
  return result
})
</script>

<template>
  <div data-testid="script-page" class="max-h-[580px] overflow-y-auto px-4 py-2 sm:px-6">
    <article v-for="block in blocks" :key="(block[0].scene?.index ?? '') + ':' + block[0].id" class="kt-border border-b py-3.5 last:border-b-0">
      <header class="mb-1.5 flex flex-wrap items-baseline gap-x-2 text-xs">
        <strong v-if="block[0].kind === 'dialogue'" class="break-all text-[var(--accent)]">{{ block[0].speaker || '未知人物' }}</strong>
        <strong v-else class="kt-text-sec">{{ textTypes[block[0].kind || 'unlabeled'] }}</strong>
        <span v-if="block[0].display_group?.startsWith('choice:')" class="kt-text-muted font-mono">指令 {{ block[0].position }}</span>
        <span v-if="block[0].scene" class="kt-text-muted break-all">{{ block[0].scene.file }}<template
          v-if="block[0].scene.directory_label !== null"> › {{ block[0].scene.directory_label ?? block[0].scene.label }}</template></span>
      </header>
      <p v-if="showContext && block[0].prev_src" class="kt-text-muted mb-2 line-clamp-2 text-xs">上句 · {{ block[0].prev_src }}</p>
      <div :class="block[0].kind === 'choice' ? 'space-y-1.5 border-l border-[var(--border-strong)] pl-3' : ''">
        <div v-for="row in block" :id="row.scene ? undefined : 'scene-entry-' + row.index" :key="row.id"
          data-testid="script-position" :data-entry-id="row.id" class="group min-w-0 rounded outline-[var(--accent)] focus:outline-1" tabindex="-1">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0 flex-1">
              <p class="[overflow-wrap:anywhere] whitespace-pre-wrap text-sm leading-relaxed">{{ row.dialogue_text ?? row.src }}</p>
              <p v-if="row.dst" class="kt-text-sec [overflow-wrap:anywhere] whitespace-pre-wrap text-sm leading-relaxed">{{ row.dst }}</p>
            </div>
            <button v-if="row.scene" type="button" class="shrink-0 text-xs text-[var(--accent)]" @click="emit('locate', row)">跳回场景</button>
            <button v-else-if="!row.literal" type="button" class="kt-text-sec shrink-0 text-xs hover:text-[var(--accent)]" @click="emit('review', row)">校对</button>
          </div>
          <div class="kt-text-muted mb-1 break-all text-[11px]">
            <span v-if="!row.literal" class="font-mono">#{{ row.sequence ?? row.index + 1 }} · </span>
            <span class="font-mono">{{ row.file }}:{{ row.position ?? row.id }}</span>
            <span v-if="row.literal"> · 数字选项</span>
            <span v-else> · {{ textOrigins[row.origin || ''] || '静态提取' }} · {{ row.locked ? '已锁定' : row.dst ? '已译' : '待译' }}</span>
            <span v-if="row.branch"> · {{ row.branch }}</span>
          </div>
        </div>
      </div>
      <p v-if="showContext && block.at(-1)?.next_src" class="kt-text-muted mt-2 line-clamp-2 text-xs">下句 · {{ block.at(-1)?.next_src }}</p>
    </article>
  </div>
</template>
