<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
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
import {
  deleteContextOverride,
  fetchProjectScenes,
  fetchSceneEntries,
  retranslateSingleLine,
  saveContextOverride,
  saveOverrideEntry,
  type SceneEntry,
  type SceneSummary,
} from '@/api/workbench'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const toast = useToastStore()

const scenes = ref<SceneSummary[]>([])
const sceneSearch = ref('')
const loadingScenes = ref(false)
const activeSceneIndex = ref<number | null>(null)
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

async function loadScenes() {
  loadingScenes.value = true
  try {
    const res = await fetchProjectScenes(props.project.id, sceneSearch.value.trim())
    scenes.value = res.scenes || []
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
    loadingScenes.value = false
  }
}

async function loadEntries(idx: number) {
  loadingEntries.value = true
  editingIndex.value = null
  try {
    const res = await fetchSceneEntries(props.project.id, idx, {
      q: entrySearch.value.trim(),
      only_issues: onlyIssues.value,
    })
    activeScene.value = res.scene
    entries.value = res.items || []
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载场景上下文失败')
  } finally {
    loadingEntries.value = false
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

watch(() => props.project.id, () => {
  activeSceneIndex.value = null
  loadScenes()
})

onMounted(loadScenes)
</script>

<template>
  <div class="grid grid-cols-1 gap-4 lg:grid-cols-[260px_1fr]">
    <!-- 左侧场景目录 -->
    <aside class="flex flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <div class="border-b border-zinc-200 p-2.5 dark:border-white/10">
        <form class="relative" @submit.prevent="loadScenes">
          <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-400" />
          <input
            v-model="sceneSearch"
            type="text"
            placeholder="筛选场景名或文件（回车）"
            class="w-full rounded-lg border border-zinc-200 bg-transparent py-1.5 pr-2.5 pl-8 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
          />
        </form>
      </div>

      <div v-if="loadingScenes" class="flex items-center justify-center py-10 text-xs text-zinc-500">
        <Loader2 class="mr-1.5 h-4 w-4 animate-spin" />
        <span>加载场景...</span>
      </div>

      <div v-else-if="scenes.length === 0" class="px-3 py-10 text-center text-xs text-zinc-400">
        暂无剧情场景（请先执行文本提取，或当前游戏仅含 UI 文本）
      </div>

      <div v-else class="max-h-[580px] divide-y divide-zinc-100 overflow-y-auto dark:divide-white/5">
        <button
          v-for="sc in scenes"
          :key="sc.index"
          type="button"
          class="flex w-full flex-col gap-1 px-3 py-2.5 text-left transition-colors"
          :class="
            activeSceneIndex === sc.index
              ? 'bg-indigo-500/12 text-indigo-700 dark:text-indigo-300'
              : 'hover:bg-zinc-50 dark:hover:bg-white/[0.03]'
          "
          @click="selectScene(sc.index)"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="truncate text-xs font-medium">{{ sc.label }}</span>
            <span
              v-if="sc.qa_count > 0"
              class="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-400"
            >
              QA {{ sc.qa_count }}
            </span>
          </div>
          <div class="flex items-center justify-between text-[11px] text-zinc-400">
            <span class="truncate">{{ sc.file || sc.id }}</span>
            <span class="shrink-0 font-mono">{{ sc.translated }}/{{ sc.total }}</span>
          </div>
        </button>
      </div>
    </aside>

    <!-- 右侧按剧情顺序的上下文校对表 -->
    <section class="flex flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <div class="flex flex-wrap items-center gap-2 border-b border-zinc-200 bg-zinc-50/80 px-4 py-2.5 dark:border-white/10 dark:bg-zinc-900/80">
        <BookOpen class="h-4 w-4 text-indigo-500" />
        <span class="text-xs font-semibold">
          {{ activeScene ? `${activeScene.label}（${entries.length} 句）` : '请选择左侧剧情场景' }}
        </span>

        <form class="relative ml-auto min-w-[160px]" @submit.prevent="activeSceneIndex !== null && loadEntries(activeSceneIndex)">
          <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-400" />
          <input
            v-model="entrySearch"
            type="text"
            placeholder="场景内搜索（回车）"
            class="w-full rounded-lg border border-zinc-200 bg-transparent py-1 pr-2.5 pl-8 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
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

      <div v-else class="max-h-[580px] divide-y divide-zinc-200 overflow-y-auto dark:divide-white/10">
        <div
          v-for="row in entries"
          :key="row.index"
          class="grid grid-cols-[44px_92px_1fr_1fr_72px] items-start gap-2.5 px-3 py-2.5 text-xs leading-relaxed hover:bg-zinc-50/70 dark:hover:bg-white/[0.02]"
        >
          <span class="font-mono text-[11px] text-zinc-400">#{{ row.index + 1 }}</span>

          <div class="min-w-0">
            <span
              v-if="row.speaker"
              class="inline-block max-w-full truncate rounded bg-indigo-500/12 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700 dark:text-indigo-300"
              :title="row.speaker"
            >
              {{ row.speaker }}
            </span>
            <span v-else class="text-[11px] text-zinc-400">旁白</span>
          </div>

          <!-- 原文 -->
          <div class="min-w-0 break-words whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">
            <template v-for="(seg, idx) in splitTokens(row.src)" :key="idx">
              <span
                v-if="seg.isToken"
                class="mx-0.5 inline-block rounded bg-amber-500/15 px-1 font-mono text-[11px] text-amber-700 dark:text-amber-300"
              >
                {{ seg.text }}
              </span>
              <span v-else>{{ seg.text }}</span>
            </template>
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
                class="w-full rounded-lg border border-indigo-500 bg-transparent p-1.5 text-xs outline-none"
                @keydown.esc="editingIndex = null"
              />
              <div class="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  :disabled="busyKey !== null"
                  class="inline-flex items-center gap-1 rounded bg-indigo-600 px-2 py-0.5 text-[11px] text-white hover:bg-indigo-500 disabled:opacity-50"
                  @click="commitGlobal(row)"
                >
                  <Check class="h-3 w-3" />
                  <span>保存全局</span>
                </button>
                <button
                  type="button"
                  :disabled="busyKey !== null"
                  class="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-0.5 text-[11px] text-white hover:bg-emerald-500 disabled:opacity-50"
                  @click="commitContext(row)"
                >
                  <Layers class="h-3 w-3" />
                  <span>仅此上下文</span>
                </button>
                <button
                  type="button"
                  class="rounded border border-zinc-200 px-2 py-0.5 text-[11px] text-zinc-500 hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
                  @click="editingIndex = null"
                >
                  取消
                </button>
              </div>
            </div>

            <div
              v-else
              class="cursor-text break-words whitespace-pre-wrap rounded px-1.5 py-0.5 hover:bg-zinc-100 dark:hover:bg-white/5"
              title="双击编辑译文"
              @dblclick="startEdit(row)"
            >
              <span v-if="row.dst" class="text-zinc-900 dark:text-zinc-100">{{ row.dst }}</span>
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
                  class="inline-flex items-center gap-0.5 rounded bg-indigo-500/12 px-1.5 py-0.5 text-[10px] text-indigo-600 dark:text-indigo-400"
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
              :disabled="busyKey !== null"
              title="AI 单句重翻"
              class="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-indigo-500 disabled:opacity-50 dark:hover:bg-white/5"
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
