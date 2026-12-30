<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { Loader2, RotateCcw, Search, Trash2, X } from 'lucide-vue-next'
import { ApiError } from '@/api/client'
import {
  applyTrashBatch, fetchTrashedProjects, getTrashCoverUrl, restoreTrashedProject,
  type TrashBatchAction, type TrashBatchResult, type TrashedProject,
} from '@/api/projectTrash'
import { getProjectDisplayTitle } from '@/api/projects'
import CoverImage from './CoverImage.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { matchesProjectSearch } from '@/utils/projectSearch'

const props = defineProps<{ highlightId?: string }>()
const emit = defineEmits<{ close: []; restored: [] }>()
const app = useAppStore()
const toast = useToastStore()
const dialog = ref<HTMLDialogElement | null>(null)
const projects = ref<TrashedProject[]>([])
const search = ref('')
const loading = ref(false)
const loadError = ref('')
const restoringId = ref('')
type TrashFailure = Extract<TrashBatchResult, { ok: false }>
const errors = ref<Record<string, TrashFailure & { action: TrashBatchAction }>>({})
const selected = ref<string[]>([])
const batchAction = ref<TrashBatchAction | ''>('')
const pendingDelete = ref<TrashedProject[]>([])
const cancelDelete = ref<HTMLButtonElement | null>(null)
const actionReport = ref('')
const requestError = ref('')
const busy = computed(() => Boolean(restoringId.value || batchAction.value))
const visibleProjects = computed(() => projects.value.filter((p) => matchesProjectSearch(p, search.value)))
const selectedProjects = computed(() => projects.value.filter((p) => selected.value.includes(p.id)))
const restorable = computed(() => selectedProjects.value.filter((p) => !p.purge_started))
const allVisibleSelected = computed(() => visibleProjects.value.every((p) => selected.value.includes(p.id)))
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

function formatDate(seconds: number) {
  return Number.isFinite(seconds) && seconds > 0 ? dateFormat.format(seconds * 1000) : '时间未知'
}

async function load() {
  if (busy.value || loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await fetchTrashedProjects()
    projects.value = res.projects
    selected.value = []
    errors.value = {}
    requestError.value = ''
    actionReport.value = ''
    const highlighted = res.projects.find((p) => p.id === props.highlightId)
    if (highlighted) search.value = highlighted.game_dir || getProjectDisplayTitle(highlighted)
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '读取回收站失败'
  } finally {
    loading.value = false
  }
}

async function restore(p: TrashedProject, confirmSimilar = false) {
  if (busy.value || p.purge_started) return
  restoringId.value = p.id
  delete errors.value[p.id]
  try {
    const { project } = await restoreTrashedProject(p.id, confirmSimilar, p.trash_revision)
    app.upsertProject(project)
    removeRows([p.id])
    toast.success(`已恢复「${getProjectDisplayTitle(project)}」`)
    emit('restored')
  } catch (err) {
    const code = err instanceof ApiError ? String(err.data.code || '') : ''
    errors.value[p.id] = {
      action: 'batch-restore', project_id: p.id, ok: false, code,
      error: err instanceof Error ? err.message : '恢复失败',
      retryable: !['purge_in_progress', 'trash_record_changed', 'trash_unsupported_version'].includes(code),
      conflicting_projects: err instanceof ApiError && Array.isArray(err.data.conflicting_projects)
        ? err.data.conflicting_projects : undefined,
    }
  } finally {
    restoringId.value = ''
  }
}

function removeRows(ids: string[]) {
  const removed = new Set(ids)
  projects.value = projects.value.filter((p) => !removed.has(p.id))
  selected.value = selected.value.filter((id) => !removed.has(id))
  for (const id of removed) delete errors.value[id]
}

function toggleVisible() {
  const visible = new Set(visibleProjects.value.map((p) => p.id))
  selected.value = allVisibleSelected.value
    ? selected.value.filter((id) => !visible.has(id))
    : [...new Set([...selected.value, ...visible])]
}

async function runBatch(action: TrashBatchAction, rows: TrashedProject[], confirmSimilar = false) {
  if (busy.value || !rows.length) return
  batchAction.value = action
  actionReport.value = ''
  requestError.value = ''
  const completed: string[] = []
  let refreshLibrary = false
  let failed = 0
  try {
    for (let offset = 0; offset < rows.length; offset += 100) {
      const items = rows.slice(offset, offset + 100).map((p) => ({
        project_id: p.id, trash_revision: p.trash_revision, confirm_similar: confirmSimilar,
      }))
      const report = await applyTrashBatch(action, items)
      for (const result of report.results) {
        if (result.ok) {
          completed.push(result.project_id)
          if (result.project) app.upsertProject(result.project)
          else if (action === 'batch-restore') refreshLibrary = true
        } else {
          errors.value[result.project_id] = { ...result, action }
          if (result.code === 'purge_in_progress' || result.purge_started) {
            const project = projects.value.find((p) => p.id === result.project_id)
            if (project) project.purge_started = true
          }
          failed++
        }
      }
    }
  } catch (err) {
    requestError.value = err instanceof Error ? err.message : '请求失败，请重试'
  } finally {
    removeRows(completed)
    const verb = action === 'batch-restore' ? '恢复' : '彻底删除'
    if (completed.length || failed) actionReport.value = `${verb}成功 ${completed.length} 项，失败 ${failed} 项`
    if (completed.length) {
      if (refreshLibrary) {
        try {
          await app.refreshProjects({ preserveOrder: true })
        } catch {
          requestError.value ||= '项目已恢复，游戏库刷新失败'
        }
      }
      toast.success(`已${verb} ${completed.length} 项`)
      emit('restored')
    }
    batchAction.value = ''
  }
}

async function askDelete(rows: TrashedProject[]) {
  if (busy.value || !rows.length) return
  pendingDelete.value = [...rows]
  await nextTick()
  cancelDelete.value?.focus()
}

function confirmDelete() {
  const rows = pendingDelete.value
  pendingDelete.value = []
  void runBatch('permanent-delete', rows)
}

function closeDialog(event?: Event) {
  if (busy.value || pendingDelete.value.length) {
    event?.preventDefault()
    if (!busy.value) pendingDelete.value = []
    return
  }
  dialog.value?.close()
}

function retry(p: TrashedProject) {
  if (errors.value[p.id]?.action === 'permanent-delete') void askDelete([p])
  else void runBatch('batch-restore', [p])
}

onMounted(() => {
  dialog.value?.showModal()
  void load()
})
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      aria-labelledby="project-trash-title"
      class="kt-surface kt-border fixed inset-0 m-auto max-h-[85vh] w-[calc(100%_-_2rem)] max-w-[44rem] overflow-hidden rounded-xl border p-0 text-[var(--text-primary)] shadow-2xl backdrop:bg-black/50"
      @close="emit('close')"
      @cancel="closeDialog"
    >
      <div class="flex max-h-[85vh] flex-col">
        <header class="kt-border flex shrink-0 items-center justify-between gap-3 border-b px-5 py-3">
          <h2 id="project-trash-title" class="text-base font-semibold">回收站</h2>
          <button type="button" aria-label="关闭回收站" :disabled="busy" class="kt-text-sec rounded-lg p-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-45" @click="closeDialog()">
            <X class="h-4 w-4" />
          </button>
        </header>
        <section v-if="pendingDelete.length" aria-labelledby="trash-confirm-title" class="space-y-3 px-5 py-5">
          <h3 id="trash-confirm-title" class="text-sm font-semibold">确认彻底删除 {{ pendingDelete.length }} 项</h3>
          <p class="kt-text-sec text-sm">只会删除 KotoDeck 项目记录（含项目词库和封面），不会删除游戏原文件。存档备份、另存导出和共享名称库会保留。删除后无法恢复项目记录。</p>
          <ul class="kt-text-sec max-h-32 overflow-auto text-sm">
            <li v-for="p in pendingDelete" :key="p.id" class="truncate" :title="getProjectDisplayTitle(p)">{{ getProjectDisplayTitle(p) }}</li>
          </ul>
          <div class="flex flex-wrap justify-end gap-2">
            <button ref="cancelDelete" type="button" class="kt-border rounded-lg border px-3 py-1.5 text-sm" @click="pendingDelete = []">取消</button>
            <button type="button" class="rounded-lg bg-[var(--rose)] px-3 py-1.5 text-sm font-medium text-white hover:brightness-110" @click="confirmDelete">确认彻底删除</button>
          </div>
        </section>
        <template v-else>
        <div class="kt-border relative shrink-0 border-b px-5 py-3">
          <Search aria-hidden="true" class="kt-text-muted pointer-events-none absolute top-1/2 left-8 h-4 w-4 -translate-y-1/2" />
          <input v-model="search" autofocus aria-label="搜索回收站" placeholder="搜索名称或原路径" class="kt-elevated kt-border w-full rounded-lg border py-2 pr-3 pl-9 text-sm" />
        </div>
        <div v-if="visibleProjects.length || selected.length" class="kt-border flex shrink-0 flex-wrap items-center gap-2 border-b px-5 py-2 text-xs">
          <label v-if="visibleProjects.length" class="inline-flex items-center gap-2">
            <input type="checkbox" :checked="allVisibleSelected" :disabled="busy" @change="toggleVisible" />
            全选当前结果
          </label>
          <span v-if="selected.length" class="kt-text-sec">已选 {{ selected.length }} 项</span>
          <div class="ml-auto flex flex-wrap gap-2">
            <button type="button" :disabled="busy || !restorable.length" class="kt-border rounded-lg border px-2.5 py-1.5 disabled:opacity-45" @click="runBatch('batch-restore', restorable)">批量恢复</button>
            <button type="button" :disabled="busy || !selected.length" class="kt-border rounded-lg border px-2.5 py-1.5 text-[var(--rose)] disabled:opacity-45" @click="askDelete(selectedProjects)">批量彻底删除</button>
          </div>
        </div>
        <div v-if="actionReport || requestError || batchAction" class="kt-border shrink-0 space-y-1 border-b px-5 py-2 text-xs">
          <p v-if="batchAction" role="status" class="kt-text-sec">{{ batchAction === 'batch-restore' ? '正在恢复…' : '正在彻底删除…' }}</p>
          <p v-if="actionReport" role="status" class="kt-text-sec">{{ actionReport }}</p>
          <p v-if="requestError" role="alert" class="text-[var(--rose)]">{{ requestError }} <button type="button" :disabled="busy || loading" class="text-[var(--accent)]" @click="load">刷新回收站</button></p>
        </div>
        <div class="min-h-0 overflow-y-auto px-5 py-3" :aria-busy="loading || busy">
          <p v-if="loading" role="status" class="kt-text-sec py-6 text-sm">正在读取回收站…</p>
          <div v-else-if="loadError" class="space-y-2 py-6 text-sm">
            <p role="alert" class="text-[var(--rose)]">{{ loadError }}</p>
            <button type="button" class="kt-accent-btn rounded-lg px-3 py-1.5" @click="load">重试</button>
          </div>
          <div v-else-if="!visibleProjects.length" class="kt-text-sec py-6 text-sm">
            <p>{{ projects.length ? '没有符合搜索条件的项目' : '回收站是空的' }}</p>
            <button v-if="search" type="button" class="mt-2 text-[var(--accent)]" @click="search = ''">清除搜索</button>
            <button v-else type="button" class="mt-2 text-[var(--accent)]" @click="closeDialog()">返回游戏库</button>
          </div>
          <ul v-else class="divide-y divide-[var(--border-subtle)]">
            <li v-for="p in visibleProjects" :key="p.id" class="flex flex-wrap items-center gap-3 py-3">
              <input v-model="selected" type="checkbox" :value="p.id" :disabled="busy" :aria-label="'选择 ' + getProjectDisplayTitle(p)" />
              <div class="kt-elevated aspect-[16/10] w-16 shrink-0 overflow-hidden rounded-md sm:w-24">
                <CoverImage :src="p.cover || p.has_cover ? getTrashCoverUrl(p.id, p.trashed_at) : ''" :alt="getProjectDisplayTitle(p)" :engine="p.engine" :is-icon="p.cover_is_icon" :complete="p.cover_contain" />
              </div>
              <div class="min-w-0 flex-1">
                <div class="truncate text-sm font-medium" :title="p.original_title || p.name">{{ p.original_title || p.name }}</div>
                <div v-if="p.title_zh && p.title_zh !== (p.original_title || p.name)" class="kt-text-sec truncate text-xs" :title="p.title_zh">{{ p.title_zh }}</div>
                <div class="kt-text-sec truncate font-mono text-xs" :title="p.game_dir">{{ p.game_dir }}</div>
                <div class="kt-text-muted text-xs">移出于 {{ formatDate(p.trashed_at) }}</div>
                <p v-if="p.purge_started" class="text-xs text-[var(--rose)]">彻底删除待完成</p>
                <div v-if="errors[p.id]" class="mt-1 space-y-1 text-xs">
                  <p role="alert" class="break-words text-[var(--rose)]">{{ errors[p.id]?.error }}</p>
                  <template v-if="errors[p.id]?.code === 'restore_similar_conflict'">
                    <p v-for="other in errors[p.id]?.conflicting_projects" :key="other.id" class="kt-text-sec truncate" :title="other.game_dir">{{ other.name }} · {{ other.game_dir }}</p>
                    <button type="button" :disabled="busy" class="text-[var(--accent)]" @click="runBatch('batch-restore', [p], true)">保留两份并恢复</button>
                  </template>
                  <button v-else-if="errors[p.id]?.retryable" type="button" :disabled="busy" class="text-[var(--accent)]" @click="retry(p)">重试{{ errors[p.id]?.action === 'permanent-delete' ? '彻底删除' : '恢复' }}</button>
                  <button v-else-if="errors[p.id]?.code === 'trash_record_changed'" type="button" :disabled="busy" class="text-[var(--accent)]" @click="load">刷新回收站</button>
                </div>
              </div>
              <button v-if="!p.purge_started" type="button" :disabled="busy" :aria-label="'恢复 ' + getProjectDisplayTitle(p)" class="kt-border inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-45" @click="restore(p)">
                <Loader2 v-if="restoringId === p.id" class="h-3.5 w-3.5 animate-spin" />
                <RotateCcw v-else class="h-3.5 w-3.5" />
                恢复
              </button>
              <button type="button" :disabled="busy" :aria-label="'彻底删除 ' + getProjectDisplayTitle(p)" class="kt-border rounded-lg border p-1.5 text-[var(--rose)] hover:bg-[var(--bg-hover)] disabled:opacity-45" @click="askDelete([p])">
                <Trash2 class="h-4 w-4" />
              </button>
            </li>
          </ul>
        </div>
        </template>
      </div>
    </dialog>
  </Teleport>
</template>
