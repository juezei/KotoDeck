<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ListTodo,
  Loader2,
  Play,
  RefreshCw,
  Square,
  Trash2,
  XCircle,
} from 'lucide-vue-next'
import {
  fetchTaskQueue,
  removeQueueTask,
  resumeQueueTask,
  type PersistedQueueItem,
} from '@/api/budgetQueue'
import {
  cancelTask,
  describeMountResponse,
  getTaskDisplayTitle,
  getTaskFailureSummary,
  getTaskPercent,
  getTaskProgressDetail,
  getTaskStatusLabel,
  isTaskPartialFailure,
  getProjectCapabilities,
  mountProject,
  type TaskItem,
} from '@/api/projects'
import { buildTaskCompletionReport } from '@/api/taskReport'
import { startRetranslate } from '@/api/workbench'
import { wolfTranslationBlock, wolfSourceWarning } from '@/api/wolf'
import TaskReportSummary from '@/components/TaskReportSummary.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const app = useAppStore()
const toast = useToastStore()

const refreshing = ref(false)
const cancellingId = ref<string | null>(null)
const retryingId = ref<string | null>(null)
const mountingId = ref<string | null>(null)
const resumingQueueId = ref<string | null>(null)
const queueItems = ref<PersistedQueueItem[]>([])
const expandedErrors = ref<Set<string>>(new Set())

const wolfBlocks = computed(() => new Map(app.projects.filter(p => p.engine === 'wolf').map(p => [
  p.id, wolfTranslationBlock(p) || wolfSourceWarning(p.wolf_summary),
])))
const resumableQueue = computed(() =>
  queueItems.value.filter((q) => q.status === 'paused_budget' || q.status === 'interrupted' || q.status === 'queued')
    .map(q => ({ ...q, blocked: wolfBlocks.value.get(q.project_id) }))
)

const runningTasks = computed(() =>
  app.tasks.filter((t) => t.status === 'running')
)

const historyTasks = computed(() => {
  const mountable = new Set(app.projects.filter(p => getProjectCapabilities(p).canMount).map(p => p.id))
  return app.tasks.filter(t => t.status !== 'running').map(t => {
    const report = buildTaskCompletionReport(t)
    if (!t.project_id || !mountable.has(t.project_id)) report.canContinueMount = false
    if (t.project_id && wolfBlocks.value.get(t.project_id)) report.canRetryFailed = false
    return { ...t, report }
  })
})

function toggleError(id: string) {
  const next = new Set(expandedErrors.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedErrors.value = next
}

function formatPct(t: TaskItem): number {
  return getTaskPercent(t)
}

function statusBadge(t: TaskItem): string {
  return getTaskStatusLabel(t)
}

function errorDetail(t: TaskItem): string {
  return getTaskFailureSummary(t)
}

function formatTime(ts?: number): string {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false })
}

async function loadQueue() {
  try {
    const res = await fetchTaskQueue()
    queueItems.value = res.items || []
  } catch {
    queueItems.value = []
  }
}

async function handleRefresh() {
  refreshing.value = true
  try {
    await Promise.all([app.refreshStatus(), loadQueue()])
  } finally {
    refreshing.value = false
  }
}

async function handleResumeQueue(item: PersistedQueueItem) {
  if (wolfBlocks.value.get(item.project_id)) return
  resumingQueueId.value = item.id
  try {
    const nextBudget = item.status === 'paused_budget' ? 0 : undefined
    await resumeQueueTask(item.id, nextBudget)
    toast.success(`已续传任务：${item.title}`)
    await Promise.all([app.refreshStatus(), loadQueue()])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '续传任务失败')
  } finally {
    resumingQueueId.value = null
  }
}

async function handleRemoveQueue(item: PersistedQueueItem) {
  try {
    await removeQueueTask(item.id)
    await loadQueue()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移除队列项失败')
  }
}

async function handleCancel(tid: string) {
  cancellingId.value = tid
  try {
    await cancelTask(tid)
    toast.info('已发送取消任务请求')
    await app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '取消失败')
  } finally {
    cancellingId.value = null
  }
}

async function handleRetryFailed(t: TaskItem) {
  if (!t.project_id || wolfBlocks.value.get(t.project_id)) return
  retryingId.value = t.id
  try {
    await startRetranslate(t.project_id, 'failed')
    toast.success('已启动「仅重试失败项」任务')
    await app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动失败重试失败')
  } finally {
    retryingId.value = null
  }
}

async function handleContinueMount(t: TaskItem) {
  if (!t.project_id) return
  mountingId.value = t.id
  try {
    const res = await mountProject(t.project_id)
    if (res.project) app.upsertProject(res.project)
    const fb = describeMountResponse(res, false, res.project?.engine)
    if (fb.kind === 'info') toast.info(fb.message)
    else toast.success(fb.message)
    await app.refreshProjects()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '挂载失败')
  } finally {
    mountingId.value = null
  }
}

onMounted(() => {
  app.refreshStatus()
  void loadQueue()
})
</script>

<template>
  <div class="mx-auto max-w-4xl space-y-6">
    <div class="flex items-center justify-between gap-4">
      <h1 class="text-lg font-semibold">任务中心</h1>
      <button
        type="button"
        :disabled="refreshing"
        class="kt-elevated kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs disabled:opacity-50"
        @click="handleRefresh"
      >
        <RefreshCw class="h-3.5 w-3.5" :class="{ 'animate-spin': refreshing }" />
        <span>刷新</span>
      </button>
    </div>

    <!-- 上半区：正在运行 -->
    <section class="space-y-3">
      <h2 class="text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
        正在运行 ({{ runningTasks.length }})
      </h2>

      <div
        v-if="runningTasks.length === 0"
        class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 py-10 text-center text-sm text-zinc-500 dark:border-white/10"
      >
        <ListTodo class="h-8 w-8 text-zinc-400 dark:text-zinc-600" :stroke-width="1.5" />
        <p class="mt-2">当前没有正在运行的后台任务</p>
      </div>

      <div v-else class="space-y-3">
        <div
          v-for="t in runningTasks"
          :key="t.id"
          class="kt-surface kt-border rounded-xl border p-4"
        >
          <div class="flex items-center justify-between gap-3">
            <div class="flex min-w-0 items-center gap-2">
              <Loader2 class="h-4 w-4 shrink-0 animate-spin text-[var(--accent)]" />
              <span class="truncate text-sm font-medium">
                {{ getTaskDisplayTitle(t) }}
              </span>
              <span
                v-if="getTaskProgressDetail(t)"
                class="hidden font-mono text-[11px] text-zinc-500 sm:inline"
              >
                {{ getTaskProgressDetail(t) }}
              </span>
              <span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] text-zinc-500 dark:bg-white/10 dark:text-zinc-400">
                {{ t.id.slice(0, 8) }}
              </span>
            </div>

            <button
              type="button"
              :disabled="cancellingId === t.id"
              class="inline-flex shrink-0 items-center gap-1 rounded-lg border border-rose-500/30 px-2.5 py-1 text-xs text-rose-600 hover:bg-rose-500/10 disabled:opacity-50 dark:text-rose-400"
              @click="handleCancel(t.id)"
            >
              <Square class="h-3 w-3" />
              <span>取消</span>
            </button>
          </div>

          <div class="mt-3 flex items-center gap-3">
            <div class="kt-elevated h-1.5 flex-1 overflow-hidden rounded-full">
              <div
                class="h-full rounded-full bg-[var(--accent)] transition-all"
                :style="{ width: `${formatPct(t)}%` }"
              />
            </div>
            <span class="font-mono text-xs tabular-nums text-zinc-500">
              {{ formatPct(t) }}%
            </span>
          </div>
        </div>
      </div>
    </section>

    <!-- 待续传 / 预算暂停队列 -->
    <section v-if="resumableQueue.length > 0" class="space-y-3">
      <h2 class="text-xs font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400">
        可续传队列 ({{ resumableQueue.length }})
      </h2>
      <div class="space-y-2">
        <div
          v-for="q in resumableQueue"
          :key="q.id"
          class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-3.5 text-xs"
        >
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium text-zinc-800 dark:text-zinc-100">{{ q.title }}</span>
              <span class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300">
                {{ q.status === 'paused_budget' ? '预算暂停' : q.status === 'interrupted' ? '重启中断' : '排队中' }}
              </span>
              <span v-if="q.actual_cost_cny > 0" class="font-mono text-[11px] text-zinc-500">
                已用 ¥{{ q.actual_cost_cny.toFixed(4) }}
              </span>
            </div>
            <p v-if="q.pause_reason" class="text-[11px] text-amber-700 dark:text-amber-300">
              {{ q.pause_reason }}
            </p>
            <p v-if="q.blocked" class="text-[var(--amber)]">{{ q.blocked }} 请前往翻译流水线核对。</p>
          </div>
          <div class="flex items-center gap-2">
            <button
              type="button"
              :disabled="resumingQueueId === q.id || !!q.blocked"
              class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-3 py-1.5 font-semibold disabled:opacity-50"
              @click="handleResumeQueue(q)"
            >
              <Loader2 v-if="resumingQueueId === q.id" class="h-3.5 w-3.5 animate-spin" />
              <Play v-else class="h-3.5 w-3.5" />
              <span>{{ q.status === 'paused_budget' ? '放开预算续传' : '断点续传' }}</span>
            </button>
            <button
              type="button"
              title="移除队列记录"
              class="rounded-lg border border-zinc-200 p-1.5 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500 dark:border-white/10"
              @click="handleRemoveQueue(q)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- 下半区：历史记录 -->
    <section class="space-y-3">
      <h2 class="text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
        历史记录 ({{ historyTasks.length }})
      </h2>

      <div
        v-if="historyTasks.length === 0"
        class="kt-surface kt-border kt-text-muted rounded-xl border py-10 text-center text-xs"
      >
        暂无后台任务历史记录（仅记录翻译、批量刮削等异步长任务）
      </div>

      <div
        v-else
        class="kt-surface kt-border divide-y divide-[var(--border-subtle)] overflow-hidden rounded-xl border"
      >
        <div v-for="t in historyTasks" :key="t.id" class="p-3.5 text-sm">
          <div class="flex items-center justify-between gap-3">
            <div class="flex min-w-0 items-center gap-2">
              <AlertCircle
                v-if="t.status === 'done' && isTaskPartialFailure(t)"
                class="h-4 w-4 shrink-0 text-amber-500"
              />
              <CheckCircle2 v-else-if="t.status === 'done'" class="h-4 w-4 shrink-0 text-emerald-500" />
              <XCircle v-else-if="t.status === 'error'" class="h-4 w-4 shrink-0 text-rose-500" />
              <AlertCircle v-else class="h-4 w-4 shrink-0 text-amber-500" />
              <span class="truncate text-sm">
                {{ getTaskDisplayTitle(t) }}
              </span>
              <span class="rounded bg-zinc-100 px-1.5 py-0.5 text-[11px] text-zinc-500 dark:bg-white/10 dark:text-zinc-400">
                {{ statusBadge(t) }}
              </span>
              <span class="font-mono text-[11px] text-zinc-400">
                {{ t.id.slice(0, 8) }}
              </span>
            </div>

            <div class="flex shrink-0 items-center gap-3">
              <span class="font-mono text-xs tabular-nums text-zinc-400">
                {{ formatTime(t.created_at) }}
              </span>
              <button
                v-if="errorDetail(t)"
                type="button"
                class="inline-flex items-center gap-1 text-xs text-rose-600 hover:underline dark:text-rose-400"
                @click="toggleError(t.id)"
              >
                <ChevronDown v-if="expandedErrors.has(t.id)" class="h-3.5 w-3.5" />
                <ChevronRight v-else class="h-3.5 w-3.5" />
                <span>报错详情</span>
              </button>
            </div>
          </div>

          <TaskReportSummary
            v-if="t.report.hasReport"
            :report="t.report"
            :retrying="retryingId === t.id"
            :mounting="mountingId === t.id"
            compact
            @retry-failed="handleRetryFailed(t)"
            @continue-mount="handleContinueMount(t)"
          />

          <pre
            v-if="errorDetail(t) && expandedErrors.has(t.id)"
            class="mt-2.5 overflow-x-auto rounded-lg border border-rose-500/20 bg-rose-500/5 p-3 font-mono text-xs whitespace-pre-wrap text-rose-600 dark:text-rose-300"
          >{{ errorDetail(t) }}</pre>
        </div>
      </div>
    </section>
  </div>
</template>
