<script setup lang="ts">
import { computed } from 'vue'
import type { SceneSummary } from '@/api/scenes'

const props = defineProps<{ scenes: SceneSummary[]; activeIndex: number | null }>()
const emit = defineEmits<{ select: [index: number] }>()

const interfaceScenes = computed(() => props.scenes.filter(scene => scene.id.startsWith('UI:')))

const files = computed(() => {
  const groups = new Map<string, { scenes: SceneSummary[]; unlabelled: SceneSummary[]; events: Map<number, SceneSummary[]> }>()
  for (const scene of props.scenes) {
    if (scene.id.startsWith('UI:')) continue
    const file = scene.file || '未分组'
    if (!groups.has(file)) groups.set(file, { scenes: [], unlabelled: [], events: new Map() })
    const group = groups.get(file)!
    if (scene.event_id == null || scene.page === null) {
      if (scene.directory_label === null) group.unlabelled.push(scene)
      else group.scenes.push(scene)
    } else {
      if (!group.events.has(scene.event_id)) group.events.set(scene.event_id, [])
      group.events.get(scene.event_id)!.push(scene)
    }
  }
  for (const group of groups.values()) {
    for (const pages of group.events.values()) {
      pages.sort((a, b) => (a.page ?? 0) - (b.page ?? 0))
    }
  }
  return groups
})

function containsActive(scenes: SceneSummary[]) {
  return scenes.some(scene => scene.index === props.activeIndex)
}
</script>

<template>
  <nav aria-label="剧本目录" class="max-h-[580px] divide-y divide-[var(--border-subtle)] overflow-y-auto text-xs">
    <template v-for="[file, group] in files" :key="file">
      <button v-if="group.unlabelled.length === 1 && !group.scenes.length && !group.events.size"
        type="button" class="kt-bar scene-node px-3 font-medium"
        :aria-current="activeIndex === group.unlabelled[0].index ? 'location' : undefined"
        @click="emit('select', group.unlabelled[0].index)">
        <span class="min-w-0 break-words">{{ file }}</span>
        <span class="kt-text-muted shrink-0 tabular-nums">{{ group.unlabelled[0].total }} 处</span>
      </button>
      <details v-else :open="containsActive(group.scenes) || containsActive(group.unlabelled) || [...group.events.values()].some(containsActive)">
        <summary class="kt-bar cursor-pointer break-words px-3 py-2 font-medium">{{ file }}</summary>
        <div class="space-y-1 px-3 py-1">
          <button v-for="(scene, index) in group.unlabelled" :key="scene.index" type="button"
            :aria-current="activeIndex === scene.index ? 'location' : undefined"
            class="scene-node pl-2" @click="emit('select', scene.index)">
            <span>{{ group.unlabelled.length === 1 ? '无标签正文' : '无标签正文 ' + (index + 1) }}</span>
            <span class="kt-text-muted shrink-0 tabular-nums">{{ scene.total }} 处</span>
          </button>
          <details v-for="[id, pages] in group.events" :key="id" :open="containsActive(pages)" class="pl-2">
            <summary class="kt-text-sec cursor-pointer break-words py-1.5">事件 {{ id }}<template v-if="pages[0].event_name"> · {{ pages[0].event_name }}</template></summary>
            <button v-for="scene in pages" :key="scene.index" type="button"
              :aria-current="activeIndex === scene.index ? 'location' : undefined"
              class="scene-node pl-5" @click="emit('select', scene.index)">
              <span>第 {{ (scene.page ?? 0) + 1 }} 页</span><span class="kt-text-muted tabular-nums">{{ scene.total }} 处</span>
            </button>
          </details>
          <button v-for="scene in group.scenes" :key="scene.index" type="button"
            :aria-current="activeIndex === scene.index ? 'location' : undefined"
            class="scene-node pl-2" @click="emit('select', scene.index)">
            <span class="min-w-0 truncate" :title="scene.directory_label ?? scene.label">{{ scene.directory_label ?? scene.label }}</span>
            <span class="kt-text-muted shrink-0 tabular-nums">{{ scene.total }} 处</span>
          </button>
        </div>
      </details>
    </template>
    <details v-if="interfaceScenes.length" :open="containsActive(interfaceScenes)">
      <summary class="kt-bar cursor-pointer px-3 py-2 font-medium">界面文本</summary>
      <div class="space-y-1 px-3 py-1">
        <button v-for="scene in interfaceScenes" :key="scene.index" type="button"
          :aria-current="activeIndex === scene.index ? 'location' : undefined"
          class="scene-node pl-2" @click="emit('select', scene.index)">
          <span class="min-w-0 truncate" :title="scene.file + ' › ' + scene.label">{{ scene.file }} › {{ scene.label }}</span>
          <span class="kt-text-muted shrink-0 tabular-nums">{{ scene.total }} 处</span>
        </button>
      </div>
    </details>
  </nav>
</template>

<style scoped>
.scene-node {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 0.5rem;
  border-radius: 0.375rem;
  padding-block: 0.375rem;
  padding-right: 0.375rem;
  text-align: start;
}
.scene-node:hover { background: var(--bg-hover); }
.scene-node[aria-current] { color: var(--accent); background: var(--bg-elevated); }
</style>
