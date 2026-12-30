<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, Folder, Layers, Loader2, Search } from 'lucide-vue-next'
import SceneDirectoryTree from './SceneDirectoryTree.vue'
import type { SceneSummary } from '@/api/scenes'

const props = defineProps<{
  scenes: SceneSummary[]
  loading: boolean
  activeSceneIndex: number | null
  modelValue: string
  structured?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  search: []
  select: [sceneIndex: number]
}>()

const mergeTiny = ref(true)
const collapsedFiles = ref<Set<string>>(new Set())
const expandedTinyGroups = ref<Set<string>>(new Set())

interface DisplayRow {
  kind: 'scene' | 'tiny_cluster'
  key: string
  scene?: SceneSummary
  clusterScenes?: SceneSummary[]
  totalLines?: number
  translatedLines?: number
  qaCount?: number
}

interface FileGroup {
  file: string
  totalScenes: number
  totalLines: number
  translatedLines: number
  qaCount: number
  rows: DisplayRow[]
}

const fileGroups = computed<FileGroup[]>(() => {
  const byFile = new Map<string, SceneSummary[]>()
  for (const sc of props.scenes) {
    const fn = sc.chapter ? '第' + sc.chapter + '章' : sc.file || '未分组'
    const list = byFile.get(fn) || []
    list.push(sc)
    byFile.set(fn, list)
  }

  const groups: FileGroup[] = []
  for (const [file, list] of byFile.entries()) {
    let totalLines = 0
    let translatedLines = 0
    let qaCount = 0
    for (const s of list) {
      totalLines += s.total || 0
      translatedLines += s.translated || 0
      qaCount += s.qa_count || 0
    }
    const rows: DisplayRow[] = []
    if (!mergeTiny.value) {
      for (const sc of list) {
        rows.push({ kind: 'scene', key: `s:${sc.index}`, scene: sc })
      }
    } else {
      let buf: SceneSummary[] = []
      const flushBuf = () => {
        if (buf.length === 0) return
        if (buf.length === 1) {
          rows.push({ kind: 'scene', key: `s:${buf[0].index}`, scene: buf[0] })
        } else {
          rows.push({
            kind: 'tiny_cluster',
            key: `tiny:${file}:${buf[0].index}-${buf[buf.length - 1].index}`,
            clusterScenes: [...buf],
            totalLines: buf.reduce((a, b) => a + (b.total || 0), 0),
            translatedLines: buf.reduce((a, b) => a + (b.translated || 0), 0),
            qaCount: buf.reduce((a, b) => a + (b.qa_count || 0), 0),
          })
        }
        buf = []
      }
      for (const sc of list) {
        if ((sc.total || 0) <= 2) {
          buf.push(sc)
        } else {
          flushBuf()
          rows.push({ kind: 'scene', key: `s:${sc.index}`, scene: sc })
        }
      }
      flushBuf()
    }
    groups.push({ file, totalScenes: list.length, totalLines, translatedLines, qaCount, rows })
  }
  return groups
})

watch(
  () => props.scenes,
  () => {
    if (props.structured) return
    const next = new Set<string>()
    const groups = fileGroups.value
    if (groups.length > 6) {
      groups.slice(3).forEach((g) => next.add(g.file))
    }
    collapsedFiles.value = next
  },
)

function toggleFile(file: string) {
  const next = new Set(collapsedFiles.value)
  if (next.has(file)) next.delete(file)
  else next.add(file)
  collapsedFiles.value = next
}

function toggleTiny(key: string) {
  const next = new Set(expandedTinyGroups.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedTinyGroups.value = next
}
</script>

<template>
  <aside class="kt-surface kt-border flex flex-col overflow-hidden rounded-xl border">
    <div class="kt-border space-y-2 border-b p-2.5">
      <form class="relative" @submit.prevent="emit('search')">
        <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-400" />
        <input
          :value="modelValue"
          type="text"
          placeholder="筛选场景名或文件（回车）"
          class="kt-elevated kt-border w-full rounded-lg border py-1.5 pr-2.5 pl-8 text-xs outline-none focus:border-[var(--accent)]"
          @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
        />
      </form>
      <label v-if="!structured" class="kt-text-muted flex cursor-pointer items-center gap-1.5 text-[11px]">
        <input v-model="mergeTiny" type="checkbox" class="accent-[var(--accent)]" />
        <span>合并相邻 1–2 句碎场景（按文件分组）</span>
      </label>
      <slot />
    </div>

    <div v-if="loading" class="flex items-center justify-center py-10 text-xs text-zinc-500">
      <Loader2 class="mr-1.5 h-4 w-4 animate-spin" />
      <span>加载场景...</span>
    </div>

    <div v-else-if="scenes.length === 0" class="px-3 py-10 text-center text-xs text-zinc-400">
      暂无剧情场景（请先执行文本提取，或当前游戏仅含 UI 文本）
    </div>

    <SceneDirectoryTree v-else-if="structured" :scenes="scenes" :active-index="activeSceneIndex" @select="emit('select', $event)" />
    <div v-else class="max-h-[580px] divide-y divide-[var(--border-subtle)] overflow-y-auto">
      <div v-for="grp in fileGroups" :key="grp.file">
        <button
          type="button"
          class="kt-bar flex w-full items-center gap-1.5 px-2.5 py-2 text-left text-[11px] font-medium hover:bg-[var(--bg-hover)]"
          @click="toggleFile(grp.file)"
        >
          <ChevronRight v-if="collapsedFiles.has(grp.file)" class="h-3.5 w-3.5 shrink-0 text-zinc-400" />
          <ChevronDown v-else class="h-3.5 w-3.5 shrink-0 text-zinc-400" />
          <Folder class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
          <span class="min-w-0 flex-1 truncate">{{ grp.file }}</span>
          <span class="shrink-0 font-mono text-[10px] text-zinc-400">{{ grp.totalScenes }}段</span>
        </button>

        <div v-if="!collapsedFiles.has(grp.file)" class="divide-y divide-[var(--border-subtle)]">
          <template v-for="row in grp.rows" :key="row.key">
            <button
              v-if="row.kind === 'scene' && row.scene"
              type="button"
              class="flex w-full flex-col gap-0.5 py-2 pr-3 pl-6 text-left transition-colors"
              :class="
                activeSceneIndex === row.scene.index
                  ? 'bg-[var(--accent)]/12 text-[var(--accent)]'
                  : 'hover:bg-[var(--bg-hover)]'
              "
              @click="emit('select', row.scene.index)"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="truncate text-xs font-medium">{{ row.scene.label }}</span>
                <span
                  v-if="row.scene.qa_count > 0"
                  class="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-400"
                >
                  QA {{ row.scene.qa_count }}
                </span>
              </div>
              <div class="flex items-center justify-between text-[11px] text-zinc-400">
                <span class="truncate">{{ row.scene.id }}</span>
                <span class="shrink-0 font-mono">{{ row.scene.translated }}/{{ row.scene.total }}</span>
              </div>
            </button>

            <div v-else-if="row.kind === 'tiny_cluster' && row.clusterScenes">
              <button
                type="button"
                class="flex w-full items-center gap-1.5 py-1.5 pr-3 pl-6 text-left text-[11px] text-zinc-400 hover:bg-[var(--bg-hover)]"
                @click="toggleTiny(row.key)"
              >
                <Layers class="h-3 w-3 shrink-0" />
                <span class="min-w-0 flex-1 truncate">
                  碎场景聚合（{{ row.clusterScenes.length }} 段 · {{ row.translatedLines }}/{{ row.totalLines }} 句）
                </span>
                <ChevronDown v-if="expandedTinyGroups.has(row.key)" class="h-3 w-3 shrink-0" />
                <ChevronRight v-else class="h-3 w-3 shrink-0" />
              </button>
              <div v-if="expandedTinyGroups.has(row.key)" class="divide-y divide-[var(--border-subtle)]">
                <button
                  v-for="sc in row.clusterScenes"
                  :key="sc.index"
                  type="button"
                  class="flex w-full items-center justify-between gap-2 py-1.5 pr-3 pl-9 text-left text-[11px] transition-colors"
                  :class="
                    activeSceneIndex === sc.index
                      ? 'bg-[var(--accent)]/12 text-[var(--accent)]'
                      : 'hover:bg-[var(--bg-hover)]'
                  "
                  @click="emit('select', sc.index)"
                >
                  <span class="truncate">{{ sc.label }}</span>
                  <span class="shrink-0 font-mono text-zinc-400">{{ sc.translated }}/{{ sc.total }}</span>
                </button>
              </div>
            </div>
          </template>
        </div>
      </div>
    </div>
  </aside>
</template>
