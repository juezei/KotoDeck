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
import {
  deleteContextOverride,
  fetchProjectScenes,
  fetchSceneEntries,
  retranslateSingleLine,
  saveContextOverride,
  saveOverrideEntry,
  type SceneEntry,
  type SceneSummary,
  type SpeakerOption,
} from '@/api/workbench'
import SceneGroupSidebar from '@/views/workbench/SceneGroupSidebar.vue'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary; target?: { scene: number; entry: number } }>()
const toast = useToastStore()
const retranslationBlock = computed(() => wolfModelActionBlock(props.project))

const role = ref('')
const speakers = ref<SpeakerOption[]>([])
const directoryPage = ref(1)
const directoryTotal = ref(0)
const directorySize = 100
let sceneRequest = 0
let entryRequest = 0
const scenes = ref<SceneSummary[]>([])
const sceneSearch = ref('')
const loadingScenes = ref(false)
const activeSceneIndex = ref<number | null>(props.target?.scene ?? null)
const activeScene = ref<SceneSummary | null>(null)

const entries = ref<SceneEntry[]>([])
const entrySearch = ref('')
const onlyIssues = ref(false)
const loadingEntries = ref(false)

const editingIndex = ref<number | null>(null)
const editingDst = ref('')
const busyKey = ref<string | null>(null)

const TOKEN_SPLIT_RE = /(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|\[[^\[\]]*\]|\{[^{}]*\}|<\/?[A-Za-z][^>]*>)/g

function splitTokens(text: string): { text: string; isToken: boolean }[] {
  if (!text) return []
  return text.split(TOKEN_SPLIT_RE).filter(Boolean).map((part) => ({
    text: part,
    isToken: TOKEN_SPLIT_RE.test(part) && ((TOKEN_SPLIT_RE.lastIndex = 0) === 0),
  }))
}

async function loadScenes(page = directoryPage.value) {
  const request = ++sceneRequest
  entryRequest++
  entries.value = []
  loadingScenes.value = true
  try {
    const res = await fetchProjectScenes(props.project.id, sceneSearch.value.trim(), page, directorySize, role.value)
    if (request !== sceneRequest) return
    speakers.value = res.speakers || []
    directoryPage.value = res.page
    directoryTotal.value = res.total
    scenes.value = res.scenes
    if (scenes.value.length > 0) {
      const exists = scenes.value.some((s) => s.index === activeSceneIndex.value)
      if (!exists) {
        activeSceneIndex.value = scenes.value[0].index
      }
      if (activeSceneIndex.value !== null) {
        await loadEntries(activeSceneIndex.value)
      }
    } else {
      activeSceneIndex.value = null
      activeScene.value = null
      entries.value = []
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载场景列表失败')
  } finally {
    if (request === sceneRequest) loadingScenes.value = false
  }
}

async function loadEntries(idx: number) {
  const request = ++entryRequest
  loadingEntries.value = true
  editingIndex.value = null
  try {
    const res = await fetchSceneEntries(props.project.id, idx, {
      q: entrySearch.value.trim(),
      only_issues: onlyIssues.value,
    })
    if (request !== entryRequest) return
    activeScene.value = res.scene
    entries.value = (res.items || []).filter(row => !role.value || row.actor_filter === role.value)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载场景上下文失败')
  } finally {
    if (request === entryRequest) loadingEntries.value = false
  }
}

function selectScene(idx: number) {
  activeSceneIndex.value = idx
  loadEntries(idx)
}

function startEdit(row: SceneEntry) {
  editingIndex.value = row.index
  editingDst.value = row.dst || ''
}

async function commitGlobal(row: SceneEntry) {
  busyKey.value = `g:${row.index}`
  try {
    const res = await saveOverrideEntry(props.project.id, row.src, editingDst.value)
    row.global_dst = res.dst
    if (!row.has_context_override) row.dst = res.dst
    row.locked = res.locked
    editingIndex.value = null
    toast.success('已保存为全局译文并锁定')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    busyKey.value = null
  }
}

async function commitContext(row: SceneEntry) {
  if (!activeScene.value) return
  busyKey.value = `c:${row.index}`
  try {
    await saveContextOverride(props.project.id, {
      src: row.src,
      dst: editingDst.value.trim(),
      speaker: row.speaker,
      scene_id: activeScene.value.id,
      prev_src: row.prev_src,
      next_src: row.next_src,
      context_hash: row.context_hash,
      locked: true,
    })
    row.context_dst = editingDst.value.trim()
    row.dst = row.context_dst
    row.has_context_override = true
    row.locked = true
    editingIndex.value = null
    toast.success('已保存上下文专属译文（仅当前语境生效）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存上下文译文失败')
  } finally {
    busyKey.value = null
  }
}

async function revertContext(row: SceneEntry) {
  busyKey.value = `r:${row.index}`
  try {
    await deleteContextOverride(props.project.id, row.context_hash)
    row.has_context_override = false
    row.context_dst = ''
    row.dst = row.global_dst
    toast.info('已撤销上下文覆盖，恢复全局译文')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤销失败')
  } finally {
    busyKey.value = null
  }
}

async function handleRetranslate(row: SceneEntry) {
  if (retranslationBlock.value) return
  busyKey.value = `ai:${row.index}`
  try {
    const res = await retranslateSingleLine(props.project.id, row.src, row.dst || '', 'proofread')
    row.global_dst = res.dst
    if (!row.has_context_override) row.dst = res.dst
    toast.success('AI 重翻完成')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重翻失败')
  } finally {
    busyKey.value = null
  }
}

watch(onlyIssues, () => {
  if (activeSceneIndex.value !== null) loadEntries(activeSceneIndex.value)
})

watch(() => [props.project.id, props.project.active_installation_id, props.project.last_extract_at], () => {
  role.value = ''
  scenes.value = []
  activeScene.value = null
  activeSceneIndex.value = null
  loadScenes(1)
})

onMounted(async () => {
  const target = props.target
  await loadScenes(target ? Math.floor(target.scene / directorySize) + 1 : 1)
  if (target) {
    await nextTick()
    document.getElementById('scene-entry-' + target.entry)?.scrollIntoView?.({ block: 'center' })
  }
})
</script>

<template>
  <div class="grid grid-cols-1 gap-4 lg:grid-cols-[260px_1fr]">
    <!-- 左侧场景目录（按文件分组折叠 + 碎场景聚合） -->
    <SceneGroupSidebar
      v-model="sceneSearch"
      :scenes="scenes"
      :loading="loadingScenes"
      :active-scene-index="activeSceneIndex"
      @search="loadScenes(1)"
      @select="selectScene"
    >
      <div v-if="directoryTotal > directorySize" class="flex items-center justify-between gap-2 px-2 text-xs">
        <button :disabled="loadingScenes || directoryPage <= 1" @click="loadScenes(directoryPage - 1)">上一页</button>
        <span>{{ directoryPage }}/{{ Math.ceil(directoryTotal / directorySize) }}</span>
        <button :disabled="loadingScenes || directoryPage * directorySize >= directoryTotal" @click="loadScenes(directoryPage + 1)">下一页</button>
      </div>
    </SceneGroupSidebar>

    <!-- 右侧按剧情顺序的上下文校对表 -->
    <section class="kt-surface kt-border flex flex-col overflow-hidden rounded-xl border">
      <div class="kt-bar kt-border flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <BookOpen class="h-4 w-4 text-[var(--accent)]" />
        <span class="text-xs font-semibold">
          {{ activeScene ? `${activeScene.label}（${entries.length} 句）` : '请选择左侧剧情场景' }}
        </span>

        <select v-model="role" aria-label="按人物或类型筛选" class="kt-elevated kt-border max-w-44 rounded border p-1 text-xs" @change="loadScenes(1)">
          <option value="">全部人物与类型</option>
          <option v-for="actor in speakers" :key="actor.id" :value="actor.id">{{ actor.label }} · {{ actor.count }}</option>
        </select>
        <form class="relative ml-auto min-w-[160px]" @submit.prevent="activeSceneIndex !== null && loadEntries(activeSceneIndex)">
          <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-400" />
          <input
            v-model="entrySearch"
            type="text"
            placeholder="场景内搜索（回车）"
            class="kt-elevated kt-border w-full rounded-lg border py-1 pr-2.5 pl-8 text-xs outline-none focus:border-[var(--accent)]"
          />
        </form>

        <label class="flex cursor-pointer items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-300">
          <input v-model="onlyIssues" type="checkbox" class="accent-amber-500" />
          <span>仅看 QA 异常</span>
        </label>
      </div>

      <div v-if="loadingEntries" class="flex items-center justify-center py-14 text-xs text-zinc-500">
        <Loader2 class="mr-2 h-4 w-4 animate-spin" />
        <span>加载剧情上下文...</span>
      </div>

      <div v-else-if="entries.length === 0" class="py-14 text-center text-xs text-zinc-400">
        当前场景没有符合条件的剧情条目
      </div>

      <div v-else class="max-h-[580px] divide-y divide-[var(--border-subtle)] overflow-y-auto">
        <div
          v-for="row in entries"
          :id="'scene-entry-' + row.index"
          :key="row.index"
          class="grid grid-cols-[44px_92px_1fr_1fr_72px] items-start gap-2.5 px-3 py-2.5 text-xs leading-relaxed hover:bg-[var(--bg-hover)]"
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
          <div class="min-w-0 break-words whitespace-pre-wrap kt-text-sec">
            <div class="kt-text-muted mb-1 break-all text-[11px]">{{ textTypes[row.kind || 'unlabeled'] }} · {{ row.file || activeScene?.file }} · {{ row.position || row.id }} {{ row.speaker_raw }} {{ row.branch }} {{ textOrigins[row.origin || ''] }}</div>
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
              class="cursor-text break-words whitespace-pre-wrap rounded px-1.5 py-0.5 hover:bg-[var(--bg-hover)]"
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
    </section>
  </div>
</template>
