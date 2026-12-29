<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Loader2, RotateCcw, Search, X } from 'lucide-vue-next'
import { ApiError } from '@/api/client'
import { fetchTrashedProjects, getTrashCoverUrl, restoreTrashedProject, type TrashedProject } from '@/api/projectTrash'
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
const restoreError = ref<{ id: string; message: string } | null>(null)
const similar = ref<{ id: string; projects: Array<{ id: string; name: string; game_dir: string }> } | null>(null)
const visibleProjects = computed(() => projects.value.filter((p) => matchesProjectSearch(p, search.value)))
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

function formatDate(seconds: number) {
  return Number.isFinite(seconds) && seconds > 0 ? dateFormat.format(seconds * 1000) : '时间未知'
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await fetchTrashedProjects()
    projects.value = res.projects
    const highlighted = res.projects.find((p) => p.id === props.highlightId)
    if (highlighted) search.value = highlighted.game_dir || getProjectDisplayTitle(highlighted)
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '读取回收站失败'
  } finally {
    loading.value = false
  }
}

async function restore(p: TrashedProject, confirmSimilar = false) {
  if (restoringId.value) return
  restoringId.value = p.id
  restoreError.value = null
  similar.value = null
  try {
    const { project } = await restoreTrashedProject(p.id, confirmSimilar)
    app.upsertProject(project)
    projects.value = projects.value.filter((item) => item.id !== p.id)
    toast.success(`已恢复「${getProjectDisplayTitle(project)}」`)
    emit('restored')
  } catch (err) {
    restoreError.value = { id: p.id, message: err instanceof Error ? err.message : '恢复失败' }
    if (err instanceof ApiError && err.data.code === 'restore_similar_conflict' && Array.isArray(err.data.conflicting_projects)) {
      similar.value = { id: p.id, projects: err.data.conflicting_projects }
    }
  } finally {
    restoringId.value = ''
  }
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
    >
      <div class="flex max-h-[85vh] flex-col">
        <header class="kt-border flex shrink-0 items-center justify-between gap-3 border-b px-5 py-3">
          <h2 id="project-trash-title" class="text-base font-semibold">回收站</h2>
          <button type="button" aria-label="关闭回收站" class="kt-text-sec rounded-lg p-1.5 hover:bg-[var(--bg-hover)]" @click="dialog?.close()">
            <X class="h-4 w-4" />
          </button>
        </header>
        <div class="kt-border relative shrink-0 border-b px-5 py-3">
          <Search aria-hidden="true" class="kt-text-muted pointer-events-none absolute top-1/2 left-8 h-4 w-4 -translate-y-1/2" />
          <input v-model="search" autofocus aria-label="搜索回收站" placeholder="搜索名称或原路径" class="kt-elevated kt-border w-full rounded-lg border py-2 pr-3 pl-9 text-sm" />
        </div>
        <div class="min-h-0 overflow-y-auto px-5 py-3" :aria-busy="loading">
          <p v-if="loading" role="status" class="kt-text-sec py-6 text-sm">正在读取回收站…</p>
          <div v-else-if="loadError" class="space-y-2 py-6 text-sm">
            <p role="alert" class="text-[var(--rose)]">{{ loadError }}</p>
            <button type="button" class="kt-accent-btn rounded-lg px-3 py-1.5" @click="load">重试</button>
          </div>
          <div v-else-if="!visibleProjects.length" class="kt-text-sec py-6 text-sm">
            <p>{{ projects.length ? '没有符合搜索条件的项目' : '回收站是空的' }}</p>
            <button v-if="search" type="button" class="mt-2 text-[var(--accent)]" @click="search = ''">清除搜索</button>
            <button v-else type="button" class="mt-2 text-[var(--accent)]" @click="dialog?.close()">返回游戏库</button>
          </div>
          <ul v-else class="divide-y divide-[var(--border-subtle)]">
            <li v-for="p in visibleProjects" :key="p.id" class="flex items-center gap-3 py-3">
              <div class="kt-elevated aspect-[16/10] w-16 shrink-0 overflow-hidden rounded-md sm:w-24">
                <CoverImage :src="p.cover || p.has_cover ? getTrashCoverUrl(p.id, p.trashed_at) : ''" :alt="getProjectDisplayTitle(p)" :engine="p.engine" :is-icon="p.cover_is_icon" :complete="p.cover_contain" />
              </div>
              <div class="min-w-0 flex-1">
                <div class="truncate text-sm font-medium" :title="p.original_title || p.name">{{ p.original_title || p.name }}</div>
                <div v-if="p.title_zh && p.title_zh !== (p.original_title || p.name)" class="kt-text-sec truncate text-xs" :title="p.title_zh">{{ p.title_zh }}</div>
                <div class="kt-text-sec truncate font-mono text-xs" :title="p.game_dir">{{ p.game_dir }}</div>
                <div class="kt-text-muted text-xs">移出于 {{ formatDate(p.trashed_at) }}</div>
                <p v-if="restoreError?.id === p.id" role="alert" class="mt-1 break-words text-xs text-[var(--rose)]">{{ restoreError.message }}</p>
                <div v-if="similar?.id === p.id" class="mt-1 space-y-1 text-xs">
                  <p v-for="other in similar.projects" :key="other.id" class="kt-text-sec truncate" :title="other.game_dir">{{ other.name }} · {{ other.game_dir }}</p>
                  <button type="button" :disabled="Boolean(restoringId)" class="text-[var(--accent)]" @click="restore(p, true)">保留两份并恢复</button>
                </div>
              </div>
              <button type="button" :disabled="Boolean(restoringId)" :aria-label="'恢复 ' + getProjectDisplayTitle(p)" class="kt-border inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-45" @click="restore(p)">
                <Loader2 v-if="restoringId === p.id" class="h-3.5 w-3.5 animate-spin" />
                <RotateCcw v-else class="h-3.5 w-3.5" />
                恢复
              </button>
            </li>
          </ul>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>
