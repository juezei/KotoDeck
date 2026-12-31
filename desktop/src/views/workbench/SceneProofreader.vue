<script setup lang="ts">
import { textOrigins, textTypes } from './textTypes'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import {
  AlertTriangle,
  BookOpen,
  Check,
  Layers,
  Loader2,
  Lock,
  RotateCcw,
  RotateCw,
  Search,
} from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { wolfModelActionBlock } from '@/api/wolf'
import type { SpeakerOption } from '@/api/workbench'
import { fetchProjectScenes, fetchSceneEntries, type SceneEntry, type SceneFilters, type SceneSummary, type SceneTarget } from '@/api/scenes'
import SceneGroupSidebar from './SceneGroupSidebar.vue'
import SceneReadingFilters from './SceneReadingFilters.vue'
import SceneScriptPage from './SceneScriptPage.vue'
import { useSceneEditing } from './useSceneEditing'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary; target?: SceneTarget }>()
const toast = useToastStore()
const retranslationBlock = computed(() => wolfModelActionBlock(props.project))

const emptyFilters = (): SceneFilters => ({ speaker_id: '', kind: '', origin: '', status: '' })
const draft = ref(emptyFilters())
const filters = ref(emptyFilters())
const speakers = ref<SpeakerOption[]>([])
const structured = computed(() => ['rpgmaker', 'renpy', 'tyrano', 'kirikiri'].includes(props.project.engine))
const reading = ref(structured.value)
const showContext = ref(false)
const allActorScenes = ref(false)
const directoryPage = ref(1)
const directoryTotal = ref(0)
const directorySize = 100
const entrySize = 50
const entryPage = ref(1)
const entryPages = ref(1)
const entryTotal = ref(0)
let sceneRequest = 0
let entryRequest = 0
const scenes = ref<SceneSummary[]>([])
const sceneSearch = ref('')
const appliedSceneSearch = ref('')
const loadingScenes = ref(false)
const directoryError = ref(false)
const activeScene = ref<SceneSummary | null>(null)
const breadcrumb = computed(() => {
  const scene = activeScene.value
  if (!scene) return []
  if (scene.event_id == null || scene.page === null) {
    const label = scene.directory_label === undefined ? scene.label : scene.directory_label
    return [scene.file, label].filter(Boolean)
  }
  const event = '事件 ' + scene.event_id + (scene.event_name ? ' · ' + scene.event_name : '')
  return [scene.file, event, '第 ' + ((scene.page ?? 0) + 1) + ' 页']
})

const entries = ref<SceneEntry[]>([])
const entrySearch = ref('')
const loadingEntries = ref(false)
const entryError = ref('')

const TOKEN_SPLIT_RE = /(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|\[[^\[\]]*\]|\{[^{}]*\}|<\/?[A-Za-z][^>]*>)/g

function splitTokens(text: string): { text: string; isToken: boolean }[] {
  if (!text) return []
  return text.split(TOKEN_SPLIT_RE).filter(Boolean).map((part) => ({
    text: part,
    isToken: TOKEN_SPLIT_RE.test(part) && ((TOKEN_SPLIT_RE.lastIndex = 0) === 0),
  }))
}

async function loadScenes(page = directoryPage.value, target?: SceneTarget) {
  const request = ++sceneRequest
  entryRequest++
  entries.value = []
  entryTotal.value = 0
  loadingScenes.value = true
  directoryError.value = false
  loadingEntries.value = true
  entryError.value = ''
  try {
    const { speaker_id, kind, origin } = filters.value
    const res = await fetchProjectScenes(props.project.id, {
      q: appliedSceneSearch.value, page, size: directorySize, speaker_id, kind, origin,
      installation_id: props.project.active_installation_id,
      locate_scene: target?.sceneId,
      locate_index: target?.scene,
      locate_position: target?.positionId,
    })
    if (request !== sceneRequest) return
    speakers.value = res.speakers || []
    directoryPage.value = res.page
    directoryTotal.value = res.total
    scenes.value = res.scenes
    const preferredId = target ? target.sceneId : activeScene.value?.id
    const preferredIndex = target ? res.located_index ?? target.scene : activeScene.value?.index
    const selection = res.scenes.find(s => s.index === preferredIndex && (!preferredId || s.id === preferredId))
    activeScene.value = allActorScenes.value ? null : selection ?? (target ? null : res.scenes[0] ?? null)
    if (target && !selection) toast.info('场景位置已变更，请重新定位')
    if (activeScene.value || allActorScenes.value) await loadEntries(1, selection ? target : undefined)
  } catch (err) {
    if (request !== sceneRequest) return
    directoryError.value = true
    entryError.value = err instanceof Error ? err.message : '加载场景列表失败'
  } finally {
    if (request === sceneRequest) loadingScenes.value = loadingEntries.value = false
  }
}

async function loadEntries(page = 1, target?: SceneTarget) {
  if (!activeScene.value && !allActorScenes.value) return
  const request = ++entryRequest
  loadingEntries.value = true
  editingIndex.value = null
  entryError.value = ''
  try {
    const { status, ...rowFilters } = filters.value
    const res = await fetchSceneEntries(props.project.id, activeScene.value?.index ?? 0, {
      ...rowFilters, status: status === 'qa' ? '' : status,
      q: entrySearch.value.trim(), only_issues: status === 'qa', page, size: entrySize,
      scene_id: activeScene.value?.id, installation_id: props.project.active_installation_id,
      position_id: target?.positionId, entry_index: target?.entry,
      actor_scenes: allActorScenes.value, scene_search: appliedSceneSearch.value, reading: reading.value,
    })
    if (request !== entryRequest) return
    activeScene.value = res.scene
    entries.value = res.items
    entryPage.value = res.page
    entryPages.value = res.pages
    entryTotal.value = res.total
    loadingEntries.value = false
    if (target) {
      if (res.located_index == null) {
        toast.info('原文位置已变更，请重新定位')
      } else {
        await nextTick()
        if (request === entryRequest) focusEntry(res.located_index)
      }
    }
  } catch (err) {
    if (request === entryRequest) entryError.value = err instanceof Error ? err.message : '加载场景上下文失败'
  } finally {
    if (request === entryRequest) loadingEntries.value = false
  }
}

function focusEntry(index: number) {
  const node = document.getElementById('scene-entry-' + index)
  node?.scrollIntoView?.({ block: 'center' })
  node?.focus({ preventScroll: true })
}

function selectScene(idx: number) {
  const scene = scenes.value.find(s => s.index === idx)
  if (!scene) return
  allActorScenes.value = false
  activeScene.value = scene
  void loadEntries()
}

function searchScenes() {
  appliedSceneSearch.value = sceneSearch.value.trim()
  allActorScenes.value = Boolean(filters.value.speaker_id)
  void loadScenes(1)
}

function applyFilters() {
  filters.value = { ...draft.value }
  allActorScenes.value = Boolean(filters.value.speaker_id)
  void loadScenes(1)
}

function resetFilters() {
  draft.value = emptyFilters()
  sceneSearch.value = appliedSceneSearch.value = entrySearch.value = ''
  applyFilters()
}

async function locateScene(row: SceneEntry) {
  if (!row.scene) return
  draft.value = emptyFilters()
  filters.value = emptyFilters()
  allActorScenes.value = false
  sceneSearch.value = appliedSceneSearch.value = entrySearch.value = ''
  reading.value = structured.value
  await loadScenes(1, { scene: row.scene.index, sceneId: row.scene.id, entry: row.index, positionId: row.id })
}

async function switchReading(value: boolean, row?: SceneEntry) {
  reading.value = value
  if (allActorScenes.value) {
    allActorScenes.value = false
    activeScene.value = scenes.value[0] ?? null
    await loadEntries()
  } else if (activeScene.value) {
    const target = row && { scene: activeScene.value.index, entry: row.index, positionId: row.id }
    await loadEntries(entryPage.value, target)
  }
}

const { editingIndex, editingDst, busyKey, startEdit, commitGlobal, commitContext, revertContext, handleRetranslate } =
  useSceneEditing(() => props.project.id, activeScene, retranslationBlock, () => props.project.active_installation_id)

watch(() => [props.project.id, props.project.active_installation_id, props.project.last_extract_at], () => {
  activeScene.value = null
  scenes.value = []
  resetFilters()
})

onMounted(() => loadScenes(1, props.target))
</script>

<template>
  <div class="grid grid-cols-1 gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
    <!-- 左侧场景目录（按文件分组折叠 + 碎场景聚合） -->
    <SceneGroupSidebar
      v-model="sceneSearch"
      :scenes="scenes"
      :loading="loadingScenes"
      :active-scene-index="activeScene?.index ?? null"
      :structured="structured"
      @search="searchScenes"
      @select="selectScene"
    >
      <div v-if="directoryTotal > directorySize" class="flex items-center justify-between gap-2 px-2 text-xs">
        <button :disabled="loadingScenes || directoryPage <= 1" @click="loadScenes(directoryPage - 1)">上一页</button>
        <span>{{ directoryPage }}/{{ Math.ceil(directoryTotal / directorySize) }}</span>
        <button :disabled="loadingScenes || directoryPage * directorySize >= directoryTotal" @click="loadScenes(directoryPage + 1)">下一页</button>
      </div>
    </SceneGroupSidebar>

    <!-- 右侧按剧情顺序的上下文校对表 -->
    <section class="kt-surface kt-border flex min-w-0 flex-col rounded-xl border" :aria-busy="loadingEntries">
      <div class="kt-bar kt-border flex flex-wrap items-center gap-2 rounded-t-xl border-b px-3 py-2.5">
        <BookOpen class="h-4 w-4 shrink-0 text-[var(--accent)]" />
        <nav aria-label="场景位置" class="kt-text-sec min-w-0 max-w-full break-all text-xs">
          <template v-if="allActorScenes">人物台词 · {{ entryTotal }} 处</template>
          <template v-else-if="breadcrumb.length">{{ breadcrumb.join(' › ') }} · {{ entryTotal }} 处</template>
          <template v-else>场景上下文</template>
        </nav>
        <button v-if="structured" type="button" class="kt-border ml-auto rounded border px-2 py-1.5 text-xs"
          :disabled="loadingEntries" @click="switchReading(!reading)">{{ reading ? '上下文校对' : '剧本阅读' }}</button>
        <form class="relative min-w-24 flex-1" @submit.prevent="loadEntries()">
          <Search class="kt-text-muted pointer-events-none absolute top-1/2 left-2 h-3.5 w-3.5 -translate-y-1/2" />
          <input v-model="entrySearch" type="search" aria-label="搜索台词" placeholder="搜索台词（回车）"
            class="kt-elevated kt-border w-full min-w-0 rounded border py-1.5 pr-2 pl-7 text-xs" />
        </form>
        <SceneReadingFilters v-model="draft" :speakers="speakers" :reading="reading" :read-context="showContext"
          @apply="applyFilters" @reset="resetFilters" @context="showContext = $event" />
        <button v-if="filters.speaker_id && !allActorScenes" type="button" class="text-xs text-[var(--accent)]"
          @click="applyFilters">查看全部台词</button>
      </div>

      <div v-if="loadingEntries" class="kt-text-muted flex items-center justify-center py-14 text-xs" role="status">
        <Loader2 class="mr-2 h-4 w-4 animate-spin" /> 加载剧情上下文…
      </div>
      <div v-else-if="entryError" class="kt-text-sec space-y-2 py-10 text-center text-xs" role="alert">
        <p>{{ entryError }}</p><button type="button" class="text-[var(--accent)]" @click="directoryError ? loadScenes() : loadEntries(entryPage)">重试</button>
      </div>
      <div v-else-if="entries.length === 0" class="kt-text-muted space-y-2 py-10 text-center text-xs">
        <p>没有符合条件的剧情条目</p>
        <button type="button" class="text-[var(--accent)]" @click="resetFilters">重置筛选</button>
      </div>
      <SceneScriptPage v-else-if="reading || allActorScenes" :rows="entries" :show-context="showContext"
        @locate="locateScene" @review="row => switchReading(false, row)" />
      <div v-else class="max-h-[580px] divide-y divide-[var(--border-subtle)] overflow-y-auto">
        <div
          v-for="row in entries"
          :id="'scene-entry-' + row.index"
          :key="row.id" tabindex="-1"
          class="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-2.5 px-3 py-2.5 text-xs leading-relaxed outline-[var(--accent)] hover:bg-[var(--bg-hover)] sm:grid-cols-[44px_92px_minmax(0,1fr)_minmax(0,1fr)_56px]"
        >
          <span class="font-mono text-[11px] text-zinc-400">#{{ row.sequence || row.index + 1 }}</span>

          <div class="min-w-0">
            <span
              v-if="row.speaker"
              class="inline-block max-w-full truncate rounded bg-[var(--accent)]/12 px-1.5 py-0.5 text-[11px] font-medium text-[var(--accent)]"
              :title="row.speaker"
            >
              {{ row.speaker }}
            </span>
            <span v-else class="text-[11px] text-zinc-400">未标注</span>
          </div>

          <!-- 原文 -->
          <div class="kt-text-sec col-span-2 min-w-0 [overflow-wrap:anywhere] whitespace-pre-wrap sm:col-span-1">
            <div class="kt-text-muted mb-1 break-all text-[11px]">
              {{ textTypes[row.kind || 'unlabeled'] }} · {{ row.file || activeScene?.file }} · {{ row.position ?? row.id }} {{ row.speaker_raw }} {{ row.branch }} {{ textOrigins[row.origin || ''] }}
              <span v-if="row.ocr_region" class="font-mono">框选 {{ row.ocr_region }}</span>
            </div>
            <p v-if="row.prev_src" class="kt-text-muted line-clamp-2" :title="row.prev_src">上句 · {{ row.prev_src }}</p>
            <template v-for="(seg, idx) in splitTokens(row.dialogue_text ?? row.src)" :key="idx">
              <span
                v-if="seg.isToken"
                class="mx-0.5 inline-block rounded bg-amber-500/15 px-1 font-mono text-[11px] text-amber-700 dark:text-amber-300"
              >
                {{ seg.text }}
              </span>
              <span v-else>{{ seg.text }}</span>
            </template>
            <p v-if="row.next_src" class="kt-text-muted line-clamp-2" :title="row.next_src">下句 · {{ row.next_src }}</p>
            <div v-if="row.qa_detail" class="mt-1 flex items-center gap-1 text-[11px] text-amber-600 dark:text-amber-400">
              <AlertTriangle class="h-3 w-3 shrink-0" />
              <span>{{ row.qa_detail }}</span>
            </div>
          </div>

          <!-- 译文编辑区 -->
          <div class="min-w-0">
            <div v-if="editingIndex === row.index" class="space-y-1.5">
              <textarea
                v-model="editingDst"
                rows="2"
                class="kt-elevated w-full rounded-lg border border-[var(--accent)] p-1.5 text-xs outline-none"
                @keydown.esc="editingIndex = null"
              />
              <div class="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  :disabled="busyKey !== null"
                  class="kt-accent-btn inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium disabled:opacity-50"
                  @click="commitGlobal(row)"
                >
                  <Check class="h-3 w-3" />
                  <span>保存全局</span>
                </button>
                <button
                  type="button"
                  :disabled="busyKey !== null"
                  class="kt-play-btn inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium disabled:opacity-50"
                  @click="commitContext(row)"
                >
                  <Layers class="h-3 w-3" />
                  <span>仅此上下文</span>
                </button>
                <button
                  type="button"
                  class="kt-border rounded border px-2 py-0.5 text-[11px] kt-text-sec hover:bg-[var(--bg-hover)]"
                  @click="editingIndex = null"
                >
                  取消
                </button>
              </div>
            </div>

            <div
              v-else
              class="cursor-text [overflow-wrap:anywhere] whitespace-pre-wrap rounded px-1.5 py-0.5 hover:bg-[var(--bg-hover)]"
              title="双击编辑译文"
              @dblclick="startEdit(row)"
            >
              <span v-if="row.dst">{{ row.dst }}</span>
              <span v-else class="italic text-zinc-400">（未翻译，双击录入）</span>
              <div class="mt-1 flex flex-wrap items-center gap-1.5">
                <span
                  v-if="row.has_context_override"
                  class="inline-flex items-center gap-0.5 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-400"
                >
                  <Layers class="h-2.5 w-2.5" />
                  <span>上下文专属</span>
                </span>
                <span
                  v-if="row.locked"
                  class="inline-flex items-center gap-0.5 rounded bg-[var(--accent)]/12 px-1.5 py-0.5 text-[10px] text-[var(--accent)]"
                >
                  <Lock class="h-2.5 w-2.5" />
                  <span>已锁定</span>
                </span>
              </div>
            </div>
          </div>

          <!-- 操作 -->
          <div class="flex items-center justify-end gap-1">
            <button
              v-if="row.has_context_override"
              type="button"
              :disabled="busyKey !== null"
              title="撤销上下文专属译文，恢复全局"
              class="rounded p-1 text-emerald-500 hover:bg-emerald-500/10 disabled:opacity-50"
              @click="revertContext(row)"
            >
              <RotateCcw class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              :disabled="busyKey !== null || !!retranslationBlock"
              :title="retranslationBlock || 'AI 单句重翻'"
              class="rounded p-1 kt-text-muted hover:bg-[var(--bg-hover)] hover:text-[var(--accent)] disabled:opacity-50"
              @click="handleRetranslate(row)"
            >
              <Loader2 v-if="busyKey === `ai:${row.index}`" class="h-3.5 w-3.5 animate-spin" />
              <RotateCw v-else class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
      <nav v-if="entryPages > 1 && !entryError" aria-label="剧本分页" class="kt-border flex items-center justify-end gap-4 border-t px-3 py-2 text-xs">
        <button type="button" :disabled="loadingEntries || entryPage <= 1" class="disabled:opacity-50" @click="loadEntries(entryPage - 1)">上一页</button>
        <span class="kt-text-muted tabular-nums">{{ entryPage }} / {{ entryPages }}</span>
        <button type="button" :disabled="loadingEntries || entryPage >= entryPages" class="disabled:opacity-50" @click="loadEntries(entryPage + 1)">下一页</button>
      </nav>
    </section>
  </div>
</template>
