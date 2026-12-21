<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, Check, Eye, Globe, Languages, Loader2, Play, RotateCcw, Square, X } from 'lucide-vue-next'
import {
  applyBatchScrape,
  fetchBatchScrapeHistory,
  previewBatchScrape,
  undoBatchScrape,
  type BatchScrapeHistoryItem,
  type BatchScrapePreviewResult,
  type ScrapeCandidate,
} from '@/api/batchScrape'
import { hasRealChineseTitle, translateLibraryTitles } from '@/api/libraryOrg'
import { cancelTask, getTaskPercent, startBatchScrape, type TaskItem } from '@/api/projects'
import { subscribeTaskStream } from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const toast = useToastStore()

const onlyMissing = ref(true)
const applyCover = ref(true)
const selectedSources = ref<string[]>([
  'local',
  'ymgal',
  'bangumi',
  'steam',
  'dlsite',
  'vndb',
  'booth',
  'itchio',
])

const running = ref(false)
const previewing = ref(false)
const applying = ref(false)
const undoing = ref(false)
const translatingZh = ref(false)
const taskId = ref('')
const taskState = ref<TaskItem | null>(null)
const preview = ref<BatchScrapePreviewResult | null>(null)
const pickedCandidates = ref<Record<string, ScrapeCandidate | null>>({})
const history = ref<BatchScrapeHistoryItem[]>([])
let unsub: (() => void) | null = null

const sourceOptions = [
  { key: 'local', label: '本地名称库', tag: '本地', tagClass: 'bg-zinc-500/15 text-zinc-500 dark:text-zinc-400' },
  { key: 'ymgal', label: '月幕 Galgame', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'bangumi', label: 'Bangumi', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'steam', label: 'Steam (官方简中)', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'dlsite', label: 'DLsite (RJ号)', tag: '需日区', tagClass: 'bg-rose-500/15 text-rose-600 dark:text-rose-400' },
  { key: 'vndb', label: 'VNDB', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'booth', label: 'Booth.pm', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'itchio', label: 'itch.io', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
]

const missingCount = computed(() =>
  app.projects.filter((p) => !hasRealChineseTitle(p.title_zh) || !(p.cover || p.has_cover)).length
)
const missingZhCount = computed(() =>
  app.projects.filter((p) => !hasRealChineseTitle(p.title_zh)).length
)
const progressObj = computed(() => (taskState.value?.progress || {}) as Record<string, unknown>)
const latestUndoable = computed(() => history.value.find((h) => !h.undone) || null)
const selectedApplyList = computed(() => {
  if (!preview.value) return []
  const out: Array<{ project_id: string; candidate: ScrapeCandidate }> = []
  for (const it of preview.value.items) {
    const picked = pickedCandidates.value[it.project_id]
    if (picked) out.push({ project_id: it.project_id, candidate: picked })
  }
  return out
})

async function refreshHistory() {
  try {
    const res = await fetchBatchScrapeHistory()
    history.value = res.history || []
  } catch {
    history.value = []
  }
}

function toggleSource(key: string) {
  if (selectedSources.value.includes(key)) {
    if (selectedSources.value.length > 1) {
      selectedSources.value = selectedSources.value.filter((x) => x !== key)
    }
  } else {
    selectedSources.value = [...selectedSources.value, key]
  }
}

async function handlePreview() {
  previewing.value = true
  preview.value = null
  pickedCandidates.value = {}
  try {
    const res = await previewBatchScrape({
      only_missing: onlyMissing.value,
      apply_cover: applyCover.value,
      sources: selectedSources.value,
    })
    preview.value = res.preview
    const init: Record<string, ScrapeCandidate | null> = {}
    for (const it of res.preview.items) {
      init[it.project_id] = it.status === 'ready' && it.selected ? it.selected : null
    }
    pickedCandidates.value = init
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '预览批量刮削失败')
  } finally {
    previewing.value = false
  }
}

async function handleApplyPreview() {
  const list = selectedApplyList.value
  if (list.length === 0) {
    toast.info('当前没有勾选需要应用的条目')
    return
  }
  applying.value = true
  try {
    const res = await applyBatchScrape({ items: list, apply_cover: applyCover.value })
    await app.refreshProjects()
    app.bumpCoverRev()
    await refreshHistory()
    preview.value = null
    toast.success(`已应用 ${res.result.updated} 款游戏元数据（可随时撤销）`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用批量刮削失败')
  } finally {
    applying.value = false
  }
}

async function handleBatchTranslateTitles() {
  translatingZh.value = true
  try {
    const res = await translateLibraryTitles({ force: !onlyMissing.value, use_online_db: true })
    if (res.projects) app.setProjects(res.projects)
    toast.success(`中文译名补全完成：更新 ${res.result.updated} 款，跳过 ${res.result.skipped} 款`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '补全中文译名失败')
  } finally {
    translatingZh.value = false
  }
}

async function handleUndo() {
  if (!latestUndoable.value) return
  undoing.value = true
  try {
    const res = await undoBatchScrape(latestUndoable.value.batch_id)
    await app.refreshProjects()
    app.bumpCoverRev()
    await refreshHistory()
    toast.success(`已撤销批量刮削，还原 ${res.result.restored} 款游戏元数据`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤销失败')
  } finally {
    undoing.value = false
  }
}

async function handleStart() {
  running.value = true
  taskState.value = null
  preview.value = null
  try {
    const res = await startBatchScrape({
      only_missing: onlyMissing.value,
      apply_cover: applyCover.value,
      sources: selectedSources.value,
    })
    taskId.value = res.task_id
    unsub?.()
    unsub = subscribeTaskStream(
      res.task_id,
      (t) => {
        taskState.value = t
      },
      async (finalTask) => {
        taskState.value = finalTask
        running.value = false
        await app.refreshProjects()
        app.bumpCoverRev()
        await refreshHistory()
        if (finalTask.status === 'done') {
          const r = (finalTask.result || {}) as Record<string, number>
          const confNote = r.needs_confirm ? `，待确认冲突 ${r.needs_confirm} 款` : ''
          toast.success(`批量刮削完成：更新 ${r.updated || 0} 款${confNote}，跳过 ${r.skipped || 0} 款`)
        } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
          toast.info('已取消批量刮削')
        } else {
          toast.error(finalTask.error || '批量刮削失败')
        }
      }
    )
  } catch (err) {
    running.value = false
    toast.error(err instanceof Error ? err.message : '启动批量刮削失败')
  }
}

async function handleCancel() {
  if (!taskId.value) return
  try {
    await cancelTask(taskId.value)
  } catch {
    // ignore
  }
}

onMounted(() => {
  void refreshHistory()
})

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
    <div class="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <header class="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex items-center gap-2">
          <Globe class="h-4 w-4 text-indigo-500" />
          <h3 class="text-sm font-semibold">批量刮削元数据与封面</h3>
        </div>
        <button
          type="button"
          class="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5 dark:hover:text-zinc-200"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </header>

      <div class="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
        <p class="leading-relaxed text-zinc-500 dark:text-zinc-400">
          当前游戏库共 <strong class="font-mono text-zinc-800 dark:text-zinc-200">{{ app.projects.length }}</strong> 款游戏，
          其中 <strong class="font-mono text-indigo-600 dark:text-indigo-400">{{ missingCount }}</strong> 款缺少中文译名或封面。
          系统会先按作品编号、原名、续作/FD/重制标识与开发商校验同一作品，疑似冲突交由你确认，并严格保留手工字段与支持撤销。
        </p>

        <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-500/30 bg-indigo-500/8 p-3">
          <div class="space-y-0.5">
            <div class="font-medium text-indigo-700 dark:text-indigo-300">
              中文游戏名智能补全（当前缺中文名 {{ missingZhCount }} 款）
            </div>
            <div class="text-[11px] text-zinc-500 dark:text-zinc-400">
              优先匹配内置配置与 Steam/DLsite/Bangumi 玩家公认译名，冷门生肉自动调用 AI 译为中文，原名保留在副标题
            </div>
          </div>
          <button
            type="button"
            :disabled="translatingZh || running || previewing || app.projects.length === 0"
            class="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleBatchTranslateTitles"
          >
            <Loader2 v-if="translatingZh" class="h-3.5 w-3.5 animate-spin" />
            <Languages v-else class="h-3.5 w-3.5" />
            <span>{{ translatingZh ? '正在获取中文名...' : '一键补全中文名' }}</span>
          </button>
        </div>

        <div class="space-y-2 rounded-lg border border-zinc-200 p-3 dark:border-white/10">
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="onlyMissing" type="checkbox" :disabled="running || previewing" class="accent-indigo-600" />
            <span>仅处理缺少中文译名或封面的游戏（推荐）</span>
          </label>
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="applyCover" type="checkbox" :disabled="running || previewing" class="accent-indigo-600" />
            <span>自动下载缺失的高清封面图</span>
          </label>
        </div>

        <div class="space-y-1.5">
          <span class="text-zinc-500">启用数据源</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="s in sourceOptions"
              :key="s.key"
              type="button"
              :disabled="running || previewing"
              class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] transition-colors disabled:opacity-60"
              :class="
                selectedSources.includes(s.key)
                  ? 'border-indigo-500/40 bg-indigo-500/12 text-indigo-600 dark:text-indigo-300'
                  : 'border-zinc-200 text-zinc-400 dark:border-white/10'
              "
              @click="toggleSource(s.key)"
            >
              <span>{{ s.label }}</span>
              <span class="rounded px-1 text-[10px] font-medium" :class="s.tagClass">{{ s.tag }}</span>
            </button>
          </div>
        </div>

        <!-- 预览与冲突确认区 -->
        <div v-if="preview" class="space-y-3 rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
          <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
            <span>
              预览完成：可安全应用 {{ preview.ready }} · 疑似冲突 {{ preview.needs_confirm }} · 跳过 {{ preview.skipped }}
            </span>
            <span class="text-indigo-600 dark:text-indigo-400">已选 {{ selectedApplyList.length }} 款</span>
          </div>
          <div
            v-if="preview.source_errors && Object.keys(preview.source_errors).length > 0"
            class="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300"
          >
            部分数据源连接异常（可检查网络/代理或取消勾选对应源）：
            {{ Object.entries(preview.source_errors).map(([k, v]) => `${k} (${v})`).join('；') }}
          </div>

          <div class="max-h-60 space-y-2 overflow-y-auto">
            <div
              v-for="item in preview.items"
              :key="item.project_id"
              class="rounded-md border border-zinc-200 bg-white p-2.5 dark:border-white/10 dark:bg-zinc-900"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-medium text-zinc-800 dark:text-zinc-100">{{ item.name }}</span>
                <span
                  class="rounded px-1.5 py-0.5 text-[10px]"
                  :class="
                    item.status === 'ready'
                      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                      : item.status === 'needs_confirm'
                        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
                        : 'bg-zinc-200 text-zinc-600 dark:bg-white/10 dark:text-zinc-300'
                  "
                >
                  {{ item.status === 'ready' ? '安全匹配' : item.status === 'needs_confirm' ? '疑似冲突' : '跳过' }}
                </span>
              </div>

              <div v-if="item.status === 'ready' && item.selected" class="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-zinc-500">
                <span class="truncate">
                  将补全：{{ Object.keys(item.proposed).concat(item.cover_url ? ['cover'] : []).join('、') }}
                  （{{ item.selected.title_zh || item.selected.original_title }}）
                </span>
                <label class="inline-flex shrink-0 cursor-pointer items-center gap-1">
                  <input
                    type="checkbox"
                    :checked="Boolean(pickedCandidates[item.project_id])"
                    @change="(e) => { pickedCandidates[item.project_id] = (e.target as HTMLInputElement).checked ? (item.selected || null) : null }"
                  />
                  <span>应用</span>
                </label>
              </div>

              <div v-else-if="item.status === 'needs_confirm'" class="mt-2 space-y-1.5">
                <p class="flex items-center gap-1 text-[11px] text-amber-700 dark:text-amber-300">
                  <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
                  <span>{{ item.reason }}</span>
                </p>
                <div class="space-y-1">
                  <label class="flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-500">
                    <input
                      type="radio"
                      :name="`pick_${item.project_id}`"
                      :checked="pickedCandidates[item.project_id] === null"
                      @change="pickedCandidates[item.project_id] = null"
                    />
                    <span>跳过此游戏（推荐）</span>
                  </label>
                  <label
                    v-for="(cand, ci) in item.candidates"
                    :key="`${item.project_id}_${ci}`"
                    class="flex cursor-pointer items-start gap-1.5 text-[11px]"
                  >
                    <input
                      type="radio"
                      :name="`pick_${item.project_id}`"
                      :checked="pickedCandidates[item.project_id] === cand"
                      @change="pickedCandidates[item.project_id] = cand"
                    />
                    <span>
                      <strong>{{ cand.title_zh || cand.original_title }}</strong>
                      <span class="text-zinc-400"> · {{ cand.source }}{{ cand.developer ? ` · ${cand.developer}` : '' }}</span>
                      <span v-if="cand.reasons.length" class="block text-[10px] text-amber-600 dark:text-amber-400">
                        {{ cand.reasons.join('；') }}
                      </span>
                    </span>
                  </label>
                </div>
              </div>
              <p v-else-if="item.reason" class="mt-1 text-[11px] text-zinc-500 dark:text-zinc-400">
                {{ item.reason }}
              </p>
            </div>
          </div>
        </div>

        <!-- 实时进度 -->
        <div v-if="taskState" class="space-y-2 rounded-lg border border-indigo-500/30 bg-indigo-500/8 p-3">
          <div class="flex items-center justify-between font-mono text-[11px]">
            <span class="truncate text-indigo-700 dark:text-indigo-300">
              {{ running ? `正在刮削：${String(progressObj.current_name || '准备中...')}` : taskState.status === 'done' ? '批量刮削已完成' : `任务状态：${taskState.status}` }}
            </span>
            <span class="shrink-0 font-semibold">{{ getTaskPercent(taskState) }}%</span>
          </div>
          <div class="h-1.5 w-full overflow-hidden rounded-full bg-indigo-500/20">
            <div class="h-full rounded-full bg-indigo-500 transition-all" :style="{ width: `${getTaskPercent(taskState)}%` }" />
          </div>
          <p class="font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
            进度 {{ Number(progressObj.done || 0) }} / {{ Number(progressObj.total || 0) }} ·
            更新 {{ Number(progressObj.updated || 0) }} · 待确认 {{ Number(progressObj.needs_confirm || 0) }} ·
            跳过 {{ Number(progressObj.skipped || 0) }} · 失败 {{ Number(progressObj.failed || 0) }}
          </p>
        </div>
      </div>

      <footer class="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200 px-5 py-3 dark:border-white/10">
        <button
          v-if="latestUndoable"
          type="button"
          :disabled="undoing || running || applying"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleUndo"
        >
          <Loader2 v-if="undoing" class="h-3.5 w-3.5 animate-spin" />
          <RotateCcw v-else class="h-3.5 w-3.5" />
          <span>撤销上次批量刮削 ({{ latestUndoable.count }} 款)</span>
        </button>
        <div v-else />

        <div class="flex items-center gap-2">
          <button
            v-if="running"
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-medium text-rose-500 hover:bg-rose-500/10"
            @click="handleCancel"
          >
            <Square class="h-3.5 w-3.5" />
            <span>停止任务</span>
          </button>
          <button
            v-else
            type="button"
            class="rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
            @click="emit('close')"
          >
            关闭
          </button>

          <button
            type="button"
            :disabled="running || previewing || applying || app.projects.length === 0"
            class="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 px-3 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-500/10 disabled:opacity-50 dark:text-indigo-300"
            @click="handlePreview"
          >
            <Loader2 v-if="previewing" class="h-3.5 w-3.5 animate-spin" />
            <Eye v-else class="h-3.5 w-3.5" />
            <span>预览匹配</span>
          </button>

          <button
            v-if="preview"
            type="button"
            :disabled="applying || selectedApplyList.length === 0"
            class="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            @click="handleApplyPreview"
          >
            <Loader2 v-if="applying" class="h-3.5 w-3.5 animate-spin" />
            <Check v-else class="h-3.5 w-3.5" />
            <span>确认应用 ({{ selectedApplyList.length }})</span>
          </button>

          <button
            v-else
            type="button"
            :disabled="running || previewing || app.projects.length === 0"
            class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleStart"
          >
            <Loader2 v-if="running" class="h-3.5 w-3.5 animate-spin" />
            <Play v-else class="h-3.5 w-3.5" />
            <span>{{ running ? '刮削中...' : '直接批量刮削' }}</span>
          </button>
        </div>
      </footer>
    </div>
  </div>
</template>
