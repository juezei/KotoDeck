<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, Eye, Globe, Languages, Loader2, Play, RotateCcw, Square, X } from 'lucide-vue-next'
import BatchScrapePreviewPanel from '@/components/BatchScrapePreviewPanel.vue'
import BatchCoverReport from '@/components/BatchCoverReport.vue'
import BatchScrapeTiming from '@/components/BatchScrapeTiming.vue'
import CatalogConflicts from '@/components/CatalogConflicts.vue'
import TitleBatchReport from '@/components/TitleBatchReport.vue'
import {
  applyBatchScrape,
  fetchBatchScrapeHistory,
  previewBatchScrape,
  undoBatchScrape,
  type BatchScrapeHistoryItem,
  type BatchScrapePreviewResult,
  type BatchScrapeSelection,
  type ScrapeCandidate,
  type BatchCoverReportItem,
  type TitleBatchReport as TitleReport,
} from '@/api/batchScrape'
import { hasRealChineseTitle, translateLibraryTitles } from '@/api/libraryOrg'
import { cancelTask, startBatchScrape, type TaskItem } from '@/api/projects'
import { subscribeTaskStream } from '@/api/workbench'
import { pendingMetadata, clearPendingMetadata } from '@/stores/appAutoMetadata'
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
  'steamgriddb',
])

const running = ref(false)
const previewing = ref(false)
const applying = ref(false)
const undoing = ref(false)
const translatingZh = ref(false)
const busy = computed(() => running.value || applying.value || translatingZh.value || previewing.value || undoing.value)
const taskId = ref('')
const taskState = ref<TaskItem | null>(null)
const details = ref<BatchCoverReportItem[]>([])
const timing = ref<BatchScrapePreviewResult['timing']>()
const titleReport = ref<TitleReport>()
const preview = ref<BatchScrapePreviewResult | null>(null)
const pickedCandidates = ref<Record<string, ScrapeCandidate | null>>({})
const history = ref<BatchScrapeHistoryItem[]>([])
const legacyMachineTitles = computed(() => app.projects.filter(project => project.title_machine_review))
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
  { key: 'steamgriddb', label: 'SteamGridDB', tag: '可选', tagClass: 'kt-text-muted' },
]

const missingCount = computed(() =>
  app.projects.filter(p => (!p.title_zh_confirmed && !hasRealChineseTitle(p.title_zh)) ||
    (!p.cover_manually_cleared && !(p.cover || p.has_cover))).length
)
const missingZhCount = computed(() =>
  app.projects.filter(p => !p.title_zh_confirmed && !hasRealChineseTitle(p.title_zh)).length
)
const latestUndoable = computed(() => history.value.find((h) => !h.undone) || null)
const selectedApplyList = computed(() => {
  if (!preview.value) return []
  const out: BatchScrapeSelection[] = []
  for (const item of preview.value.items) {
    const { project_id, title_source_errors, community_source_errors, cover_source_errors } = item
    const candidate = pickedCandidates.value[project_id]
    if (candidate) out.push({ project_id, candidate, title_source_errors, community_source_errors, cover_source_errors })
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

function resetReports() {
  taskState.value = null
  details.value = []
  timing.value = undefined
  titleReport.value = undefined
  preview.value = null
  pickedCandidates.value = {}
}

function queueReview(items: BatchScrapePreviewResult['items']) {
  preview.value = { total: items.length, ready: 0, needs_confirm: items.length, skipped: 0, failed: 0, cancelled: false, items }
  pickedCandidates.value = Object.fromEntries(items.map(row => [row.project_id, null]))
}

async function handlePreview() {
  previewing.value = true
  resetReports()
  try {
    const res = await previewBatchScrape({
      only_missing: onlyMissing.value,
      apply_cover: applyCover.value,
      sources: selectedSources.value,
    })
    preview.value = res.preview
    details.value = res.preview.items
    timing.value = res.preview.timing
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
    preview.value = null
    const searched = new Map(details.value.map(item => [item.project_id, item]))
    details.value = (res.result.details || []).map(item => {
      const prior = searched.get(item.project_id)
      if (!prior) return item
      const keepLookup = item.cover_status === 'no_result' && ['channel_unavailable', 'needs_review'].includes(prior.cover_status || '')
      return { ...item, ...(keepLookup && { cover_status: prior.cover_status, cover_reason: prior.cover_reason }),
        title_top3: prior.title_top3 ?? item.title_top3, cover_top3: prior.cover_top3 ?? item.cover_top3,
        title_source_errors: { ...prior.title_source_errors, ...item.title_source_errors },
        community_source_errors: { ...prior.community_source_errors, ...item.community_source_errors },
        cover_source_errors: { ...prior.cover_source_errors, ...item.cover_source_errors } }
    })
    timing.value = res.result.timing
    titleReport.value = res.result.title_report
    await app.refreshProjects({ preserveOrder: true })
    app.bumpCoverRev()
    await refreshHistory()
    if (!res.result.failed) clearPendingMetadata(list.map(item => item.project_id))
    if (res.result.failed) {
      const failed = res.result.details?.find((item) => item.status === 'failed')
      toast.error(`已应用 ${res.result.updated} 款，失败 ${res.result.failed} 款。${failed?.reason || '请重新预览'}`)
    } else {
      toast.success(`已应用 ${res.result.updated} 款游戏元数据（可随时撤销）`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用批量刮削失败')
  } finally {
    applying.value = false
  }
}

async function handleBatchTranslateTitles() {
  translatingZh.value = true
  resetReports()
  try {
    const res = await translateLibraryTitles({ force: !onlyMissing.value, use_online_db: true })
    if (res.projects) app.mergeProjects(res.projects)
    titleReport.value = res.result.title_report
    details.value = res.result.details || []
    timing.value = res.result.timing
    const pendingItems = res.result.needs_confirm_items || []
    if (pendingItems.length > 0) {
      queueReview(pendingItems)
      toast.info(
        `中文译名补全完成：更新 ${res.result.updated} 款，另有 ${pendingItems.length} 款低置信结果已进入下方待确认队列`
      )
    } else {
      toast.success(`中文译名补全完成：更新 ${res.result.updated} 款，跳过 ${res.result.skipped} 款`)
    }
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
    if (!res.result.ok) {
      toast.error(`已还原 ${res.result.restored} 款，${res.result.reason || '批次仍可重试'}`)
      return
    }
    toast.success(`已撤销批量刮削，还原 ${res.result.restored} 款游戏元数据`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤销失败')
  } finally {
    undoing.value = false
  }
}

async function handleStart() {
  running.value = true
  resetReports()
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
        if (finalTask.status === 'done') {
          const r = (finalTask.result || {}) as Record<string, unknown>
          titleReport.value = r.title_report as TitleReport | undefined
          const rawDetails = Array.isArray(r.details) ? r.details : []
          details.value = rawDetails
          timing.value = r.timing as BatchScrapePreviewResult['timing']
          const pendingItems = rawDetails.filter(item => item?.status === 'needs_confirm')
          if (pendingItems.length) queueReview(pendingItems)
          const updNum = Number(r.updated || 0)
          const ncNum = Number(r.needs_confirm || 0)
          const skNum = Number(r.skipped || 0)
          const confNote = ncNum ? `，${ncNum} 款低置信/冲突已进入待确认队列` : ''
          const message = `批量刮削完成：更新 ${updNum} 款${confNote}，跳过 ${skNum} 款`
          if (r.failed) toast.error(`${message}，失败 ${r.failed} 款`)
          else toast.success(message)
        } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
          toast.info('已取消批量刮削')
        } else {
          toast.error(finalTask.error || '批量刮削失败')
        }
        running.value = false
        await app.refreshProjects()
        app.bumpCoverRev()
        await refreshHistory()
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

function onEscKey(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault()
    emit('close')
  }
}

function reviewTitle(id: string) {
  app.openWorkbench(id, 'overview')
  emit('close')
}

onMounted(() => {
  const items = pendingMetadata(app.projects)
  if (items.length) queueReview(items)
  window.addEventListener('keydown', onEscKey)
  void refreshHistory()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEscKey)
  unsub?.()
})
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
    <div class="kt-surface kt-border flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border shadow-2xl">
      <header class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <Globe class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">批量刮削元数据与封面</h3>
        </div>
        <button
          type="button"
          class="rounded p-1 kt-text-muted hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </header>

      <div class="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
        <p class="leading-relaxed kt-text-sec">
          当前游戏库共 <strong class="font-mono text-[var(--text-primary)]">{{ app.projects.length }}</strong> 款游戏，
          其中 <strong class="font-mono text-[var(--accent)]">{{ missingCount }}</strong> 款缺少中文译名或封面。
          系统会先按作品编号、原名、续作/FD/重制标识与开发商校验同一作品，疑似冲突交由你确认，并严格保留手工字段与支持撤销。
        </p>

        <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--accent)]/30 bg-[var(--accent)]/8 p-3">
          <div class="space-y-0.5">
            <div class="font-medium text-[var(--accent)]">
              中文游戏名智能补全（当前缺中文名 {{ missingZhCount }} 款）
            </div>
            <div class="text-[11px] kt-text-sec">
              已核验的商店译名可补齐空缺，社区译名可在详情逐条确认。
            </div>
          </div>
          <button
            type="button"
            :disabled="busy || app.projects.length === 0"
            class="kt-accent-btn inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            @click="handleBatchTranslateTitles"
          >
            <Loader2 v-if="translatingZh" class="h-3.5 w-3.5 animate-spin" />
            <Languages v-else class="h-3.5 w-3.5" />
            <span>{{ translatingZh ? '正在获取中文名...' : '一键补全中文名' }}</span>
          </button>
        </div>

        <div class="kt-border space-y-2 rounded-lg border p-3">
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="onlyMissing" type="checkbox" :disabled="busy" class="accent-[var(--accent)]" />
            <span>仅处理缺少中文译名或封面的游戏（推荐）</span>
          </label>
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="applyCover" type="checkbox" :disabled="busy" class="accent-[var(--accent)]" />
            <span>自动下载缺失的高清封面图</span>
          </label>
        </div>

        <BatchScrapeTiming :items="details" :timing="timing" :preview="!!preview?.timing" />
        <TitleBatchReport v-if="preview?.title_report" :report="preview.title_report" :details="details" preview @review="reviewTitle" />
        <TitleBatchReport v-if="titleReport" :report="titleReport" :details="details" @review="reviewTitle" />
        <details v-if="legacyMachineTitles.length" class="kt-border rounded-lg border p-3">
          <summary class="cursor-pointer">历史机翻译名待复核 {{ legacyMachineTitles.length }} 款</summary>
          <ul class="mt-2 max-h-48 overflow-y-auto">
            <li v-for="item in legacyMachineTitles" :key="item.id">
              <button type="button" class="max-w-full truncate p-1 text-[var(--accent)]" @click="reviewTitle(item.id)">
                {{ item.original_title || item.name }}
              </button>
            </li>
          </ul>
        </details>
        <CatalogConflicts />
        <div class="space-y-1.5">
          <span class="text-zinc-500">启用数据源</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="s in sourceOptions"
              :key="s.key"
              type="button"
              :disabled="busy"
              class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] transition-colors disabled:opacity-60"
              :class="
                selectedSources.includes(s.key)
                  ? 'border-[var(--accent)]/40 bg-[var(--accent)]/12 text-[var(--accent)]'
                  : 'kt-border kt-text-muted'
              "
              @click="toggleSource(s.key)"
            >
              <span>{{ s.label }}</span>
              <span class="rounded px-1 text-[10px] font-medium" :class="s.tagClass">{{ s.tag }}</span>
            </button>
          </div>
        </div>

        <BatchScrapePreviewPanel
          :preview="preview"
          :picked-candidates="pickedCandidates"
          :selected-apply-count="selectedApplyList.length"
          :task-state="taskState"
          :running="running"
          @pick="(pid, cand) => { pickedCandidates[pid] = cand }"
          @batch-pick="(updates) => { pickedCandidates = { ...pickedCandidates, ...updates } }"
        />
        <BatchCoverReport :items="details" />
      </div>

      <footer class="kt-border flex flex-wrap items-center justify-between gap-2 border-t px-5 py-3">
        <button
          v-if="latestUndoable"
          type="button"
          :disabled="busy"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-50"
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
            class="kt-border rounded-lg border px-3 py-1.5 text-xs kt-text-sec hover:bg-[var(--bg-hover)]"
            @click="emit('close')"
          >
            关闭
          </button>

          <button
            type="button"
            :disabled="busy || app.projects.length === 0"
            class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/40 px-3 py-1.5 text-xs font-medium text-[var(--accent)] hover:bg-[var(--accent)]/10 disabled:opacity-50"
            @click="handlePreview"
          >
            <Loader2 v-if="previewing" class="h-3.5 w-3.5 animate-spin" />
            <Eye v-else class="h-3.5 w-3.5" />
            <span>预览匹配</span>
          </button>

          <button
            v-if="preview"
            type="button"
            :disabled="busy || selectedApplyList.length === 0"
            class="kt-play-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
            @click="handleApplyPreview"
          >
            <Loader2 v-if="applying" class="h-3.5 w-3.5 animate-spin" />
            <Check v-else class="h-3.5 w-3.5" />
            <span>确认应用 ({{ selectedApplyList.length }})</span>
          </button>

          <button
            v-else
            type="button"
            :disabled="busy || app.projects.length === 0"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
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
