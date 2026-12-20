<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Check, FolderSearch, Gamepad2, Loader2, Play, Star } from 'lucide-vue-next'
import { getCoverUrl, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import {
  fetchSmartCollections,
  translateLibraryTitles,
  type SmartCollectionItem,
} from '@/api/libraryOrg'
import {
  browsePath,
  deleteProject,
  getProjectDisplayTitle,
  getProjectSubtitle,
  launchProject,
  openProject,
} from '@/api/projects'
import BatchScrapeModal from '@/components/BatchScrapeModal.vue'
import LibraryCollectionsBar from '@/components/LibraryCollectionsBar.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import LibraryStatsModal from '@/components/LibraryStatsModal.vue'
import LibraryToolbar, {
  type MountFilterKey,
  type StatusFilterKey,
} from '@/components/LibraryToolbar.vue'
import ScanModal from '@/components/ScanModal.vue'
import VersionMatchModal, { type VersionMatchContext } from '@/components/VersionMatchModal.vue'
import { getPlayStatusMeta, normalizePlayStatus } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const app = useAppStore()
const toast = useToastStore()

const searchQuery = ref('')
const selectedEngine = ref('all')
const selectedStatus = ref<StatusFilterKey>('all')
const selectedMount = ref<MountFilterKey>('all')
const activeCollection = ref<SmartCollectionItem | null>(null)
const smartCollections = ref<SmartCollectionItem[]>([])
const batchMode = ref(false)
const selectedBatchIds = ref<string[]>([])
const portraitMode = ref(false)

const showScanModal = ref(false)
const showStatsModal = ref(false)
const showBatchScrapeModal = ref(false)
const versionMatchCtx = ref<VersionMatchContext | null>(null)
const addingGame = ref(false)
const translatingZh = ref(false)
const launchingId = ref<string | null>(null)

const isDesktopApp = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window

const activeFilterCount = computed(
  () =>
    (selectedEngine.value !== 'all' ? 1 : 0) +
    (selectedStatus.value !== 'all' ? 1 : 0) +
    (selectedMount.value !== 'all' ? 1 : 0)
)

const filteredProjects = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const colIds = activeCollection.value ? new Set(activeCollection.value.project_ids) : null
  return app.projects.filter((p) => {
    if (colIds && !colIds.has(p.id)) return false
    if (selectedStatus.value === 'favorite') {
      if (!p.favorite) return false
    } else if (selectedStatus.value !== 'all') {
      if (normalizePlayStatus(p.play_status) !== selectedStatus.value) return false
    }
    if (selectedMount.value === 'official' && p.translation_mode !== 'official_zh') return false
    if (selectedMount.value === 'mounted' && !p.hook_installed) return false
    if (
      selectedMount.value === 'unmounted' &&
      (p.hook_installed || p.translation_mode === 'official_zh')
    ) {
      return false
    }
    const eng = (p.engine || '').toLowerCase()
    if (selectedEngine.value !== 'all') {
      if (selectedEngine.value === 'rpgmaker') {
        if (!eng.startsWith('rpgmaker')) return false
      } else if (eng !== selectedEngine.value) {
        return false
      }
    }
    if (!q) return true
    const aliasStr = Array.isArray(p.aliases) ? p.aliases.join(' ') : ''
    const hay =
      `${p.title_zh || ''} ${p.name || ''} ${p.original_title || ''} ${aliasStr} ${p.rj_code || ''} ${p.id || ''} ${p.game_dir || ''} ${p.note || ''}`.toLowerCase()
    return hay.includes(q)
  })
})

const drawerProject = computed<ProjectSummary | null>(() => {
  if (filteredProjects.value.length === 0) return null
  return (
    filteredProjects.value.find((p) => p.id === app.drawerProjectId) ||
    filteredProjects.value[0] ||
    null
  )
})

async function loadCollections() {
  try {
    const res = await fetchSmartCollections()
    smartCollections.value = res.collections || []
  } catch {
    smartCollections.value = []
  }
}

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

function getMountStatus(p: ProjectSummary): string {
  if (p.translation_mode === 'official_zh') return '官中'
  if (p.hook_installed) return '已挂载'
  if (getProjectTranslatedLines(p) > 0 || (p.cache_size || 0) > 0) return '已翻译'
  if (p.has_external_translation) return '含汉化包'
  return '未翻译'
}

function resetAllFilters() {
  selectedStatus.value = 'all'
  selectedEngine.value = 'all'
  selectedMount.value = 'all'
  activeCollection.value = null
  searchQuery.value = ''
}

async function handleAddSingleGame() {
  addingGame.value = true
  try {
    const picked = await browsePath('folder')
    if (!picked.path) return
    const res = await openProject({ game_dir: picked.path, auto_scrape: true })
    if (res.need_confirm && res.matched_project) {
      versionMatchCtx.value = {
        pickedPath: picked.path,
        matchedProject: res.matched_project,
        reason: res.reason,
        matchType: res.match_type,
        confidence: res.confidence,
        version: res.parsed?.version,
        engine: res.engine,
      }
      return
    }
    if (res.project) {
      app.upsertProject(res.project)
      app.drawerProjectId = res.project.id
      toast.success(`已入库：${getProjectDisplayTitle(res.project)}`)
      if (!res.project.cover || res.project.cover_is_icon || !res.project.title_zh) {
        window.setTimeout(() => {
          void app.refreshProjects()
          app.bumpCoverRev()
        }, 3500)
      }
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加游戏失败')
  } finally {
    addingGame.value = false
  }
}

async function handleRefreshZhTitles() {
  const ids = filteredProjects.value.map((p) => p.id)
  if (!ids.length) return
  translatingZh.value = true
  try {
    const res = await translateLibraryTitles({ project_ids: ids, force: true, use_online_db: true })
    if (res.projects) app.setProjects(res.projects)
    toast.success(`已刷新 ${res.result.updated} 款作品的公认中文译名`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '刷新中文译名失败')
  } finally {
    translatingZh.value = false
  }
}

function handleCardClick(proj: ProjectSummary) {
  if (batchMode.value) {
    const exists = selectedBatchIds.value.includes(proj.id)
    selectedBatchIds.value = exists
      ? selectedBatchIds.value.filter((x) => x !== proj.id)
      : [...selectedBatchIds.value, proj.id]
    return
  }
  app.drawerProjectId = proj.id
  if (typeof window !== 'undefined' && window.innerWidth < 1024) {
    app.openWorkbench(proj.id, 'overview')
  }
}

async function handleLaunch(p: ProjectSummary) {
  launchingId.value = p.id
  try {
    const res = await launchProject(p.id)
    if (res.project) app.upsertProject(res.project)
    toast.success(`已启动：${getProjectDisplayTitle(p)}`)
    app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动游戏失败')
  } finally {
    launchingId.value = null
  }
}

async function handleDeleteCard(p: ProjectSummary) {
  const title = getProjectDisplayTitle(p)
  const ok = await toast.confirm({
    title: '移出游戏库',
    message: `确定从 KotoDeck 中移出「${title}」吗？\n（仅删除 KotoDeck 记录与词库，不会删除游戏本体文件）`,
    confirmText: '确认移出',
    danger: true,
  })
  if (!ok) return
  try {
    await deleteProject(p.id)
    app.removeProject(p.id)
    selectedBatchIds.value = selectedBatchIds.value.filter((id) => id !== p.id)
    toast.success(`已移出：${title}`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移出游戏失败')
  }
}

onMounted(() => {
  void loadCollections()
})
</script>

<template>
  <div class="flex h-full min-h-0">
    <div class="flex min-h-0 min-w-0 flex-1 flex-col">
      <LibraryToolbar
        v-model:search-query="searchQuery"
        v-model:selected-engine="selectedEngine"
        v-model:selected-status="selectedStatus"
        v-model:selected-mount="selectedMount"
        v-model:active-collection="activeCollection"
        v-model:portrait-mode="portraitMode"
        :smart-collections="smartCollections"
        :active-filter-count="activeFilterCount"
        :batch-mode="batchMode"
        :adding-game="addingGame"
        :translating-zh="translatingZh"
        :visible-count="filteredProjects.length"
        @toggle-batch="batchMode = !batchMode; if (!batchMode) selectedBatchIds = []"
        @reset-filters="resetAllFilters"
        @reload-collections="loadCollections"
        @add-single="handleAddSingleGame"
        @open-scan="showScanModal = true"
        @open-batch-scrape="showBatchScrapeModal = true"
        @open-stats="showStatsModal = true"
        @refresh-titles="handleRefreshZhTitles"
      />

      <div v-if="batchMode" class="kt-border border-b px-5 py-2">
        <LibraryCollectionsBar
          :active-collection-id="activeCollection?.id || ''"
          :batch-mode="batchMode"
          :selected-ids="selectedBatchIds"
          :visible-ids="filteredProjects.map((p) => p.id)"
          @select-collection="(c) => { activeCollection = c }"
          @toggle-batch-mode="batchMode = !batchMode; if (!batchMode) selectedBatchIds = []"
          @clear-selection="selectedBatchIds = []"
          @set-selection="(ids) => { selectedBatchIds = ids }"
        />
      </div>

      <div class="min-h-0 flex-1 overflow-y-auto p-5">
        <div
          v-if="app.connecting && !app.backendReady && !app.backendError"
          class="mb-4 flex items-center gap-2 rounded-xl border border-[var(--accent)]/30 bg-[var(--accent)]/10 px-3.5 py-2 text-xs text-[var(--accent)]"
        >
          <Loader2 class="h-3.5 w-3.5 animate-spin" />
          <span>正在唤醒本地服务...（游戏库已从本地快照秒开）</span>
        </div>

        <div
          v-if="app.backendError"
          class="mb-4 flex items-center justify-between gap-4 rounded-xl border border-[var(--rose)]/35 bg-[var(--rose)]/10 p-4 text-sm text-[var(--rose)]"
        >
          <span v-if="isDesktopApp">{{ app.backendError }}（后台正在自动重连，也可点击右侧立即重试）</span>
          <span v-else>{{ app.backendError }}（请先在根目录运行 <code class="font-mono">python run_server.py</code>）</span>
          <button
            type="button"
            class="shrink-0 rounded-lg border border-[var(--rose)]/35 px-3 py-1 text-xs font-medium hover:bg-[var(--rose)]/15"
            @click="app.connect()"
          >
            重试连接
          </button>
        </div>

        <div
          v-if="!app.backendError && !app.loadingProjects && filteredProjects.length === 0"
          class="kt-border flex flex-col items-center justify-center rounded-xl border border-dashed py-18 text-center"
        >
          <Gamepad2 class="kt-text-muted h-10 w-10" :stroke-width="1.5" />
          <p class="kt-text-sec mt-3 text-sm">
            {{ app.projects.length === 0 ? '游戏库还是空的，去扫描本地游戏目录吧' : '没有符合当前筛选条件的游戏' }}
          </p>
          <button
            v-if="app.projects.length === 0"
            type="button"
            class="kt-accent-btn mt-4 inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold"
            @click="showScanModal = true"
          >
            <FolderSearch class="h-4 w-4" />
            <span>去扫盘入库</span>
          </button>
          <button
            v-else
            type="button"
            class="kt-elevated kt-border mt-4 rounded-lg border px-3.5 py-1.5 text-xs"
            @click="resetAllFilters"
          >
            重置筛选
          </button>
        </div>

        <div
          v-else-if="filteredProjects.length > 0"
          class="grid gap-4.5"
          :class="
            portraitMode
              ? 'grid-cols-[repeat(auto-fill,minmax(184px,1fr))]'
              : 'grid-cols-[repeat(auto-fill,minmax(216px,1fr))]'
          "
        >
          <article
            v-for="proj in filteredProjects"
            :key="proj.id"
            class="kt-surface group cursor-pointer overflow-hidden rounded-xl border transition-all"
            :class="
              (batchMode ? selectedBatchIds.includes(proj.id) : drawerProject?.id === proj.id)
                ? 'border-[var(--accent)] ring-1 ring-[var(--accent)]'
                : 'kt-border hover:kt-border-strong'
            "
            @click="handleCardClick(proj)"
            @dblclick="!batchMode && app.openWorkbench(proj.id, 'overview')"
          >
            <div
              class="kt-elevated relative overflow-hidden"
              :class="portraitMode ? 'aspect-[3/4]' : 'aspect-[4/3]'"
            >
              <div
                v-if="(proj.cover || proj.has_cover) && app.canLoadCovers && proj.cover_is_icon"
                class="flex h-full w-full items-center justify-center bg-[radial-gradient(circle_at_50%_35%,var(--bg-surface),var(--bg-app))]"
              >
                <img
                  :src="getCoverUrl(proj.id, `${proj.updated_at || 0}_${app.coverRev}`)"
                  :alt="proj.name"
                  class="kt-cover-media h-16 w-16 rounded-xl object-contain drop-shadow-lg transition-transform group-hover:scale-105"
                />
              </div>
              <img
                v-else-if="(proj.cover || proj.has_cover) && app.canLoadCovers"
                :src="getCoverUrl(proj.id, `${proj.updated_at || 0}_${app.coverRev}`)"
                :alt="proj.name"
                class="kt-cover-media h-full w-full object-cover object-[50%_20%] transition-all"
              />
              <div v-else class="kt-text-muted flex h-full w-full items-center justify-center">
                <Gamepad2 class="h-8 w-8" :stroke-width="1.5" />
              </div>

              <div class="absolute top-2 left-2 flex items-center gap-1">
                <span
                  class="rounded-md px-2 py-0.5 text-[10.5px] font-medium backdrop-blur-xs"
                  :class="getPlayStatusMeta(proj.play_status).badgeClass"
                >
                  {{ getPlayStatusMeta(proj.play_status).label }}
                </span>
                <span
                  v-if="proj.favorite"
                  class="flex h-5 w-5 items-center justify-center rounded-md bg-black/60 text-amber-400 backdrop-blur-xs"
                >
                  <Star class="h-3 w-3 fill-current" />
                </span>
              </div>

              <div class="absolute top-2 right-2 flex items-center gap-1">
                <span
                  v-if="(proj.installations?.length || proj.version_count || 0) > 1"
                  class="rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[10px] font-medium text-sky-300 backdrop-blur-xs"
                >
                  {{ proj.installations?.length || proj.version_count }}版本
                </span>
                <span
                  class="rounded-md bg-black/65 px-2 py-0.5 font-mono text-[10.5px] text-slate-100 backdrop-blur-xs"
                >
                  {{ proj.engine || 'unknown' }}
                </span>
              </div>

              <div
                v-if="batchMode"
                class="absolute right-2.5 bottom-2.5 flex h-6 w-6 items-center justify-center rounded-full border shadow-xs"
                :class="
                  selectedBatchIds.includes(proj.id)
                    ? 'border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]'
                    : 'border-white/60 bg-black/50 text-transparent'
                "
              >
                <Check class="h-3.5 w-3.5" :stroke-width="2.75" />
              </div>

              <div
                v-else
                class="absolute right-2 bottom-2 flex items-center gap-1.5 opacity-0 transition-opacity group-hover:opacity-100"
              >
                <button
                  type="button"
                  :disabled="launchingId === proj.id"
                  class="kt-play-btn inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-semibold shadow-md disabled:opacity-60"
                  @click.stop="handleLaunch(proj)"
                >
                  <Play class="h-3 w-3 fill-current" />
                  <span>{{ launchingId === proj.id ? '启动中' : '启动' }}</span>
                </button>
              </div>
            </div>

            <div class="space-y-0.5 p-2.5">
              <h2 class="line-clamp-1 text-xs font-semibold">
                {{ getProjectDisplayTitle(proj) }}
              </h2>
              <p v-if="getProjectSubtitle(proj)" class="kt-text-muted truncate text-[11px]">
                {{ getProjectSubtitle(proj) }}
              </p>
              <div
                class="kt-text-muted flex items-center justify-between pt-1 font-mono text-[11px] tabular-nums"
              >
                <span class="truncate">{{ proj.rj_code || formatHours(proj.play_seconds) }}</span>
                <span
                  class="inline-flex items-center gap-1"
                  :class="
                    proj.hook_installed || proj.translation_mode === 'official_zh'
                      ? 'text-[var(--emerald)]'
                      : proj.has_external_translation
                        ? 'text-[var(--amber)]'
                        : ''
                  "
                  :title="proj.external_translation_hint || undefined"
                >
                  <span
                    class="inline-block h-1.5 w-1.5 rounded-full"
                    :class="
                      proj.hook_installed || proj.translation_mode === 'official_zh'
                        ? 'bg-[var(--emerald)]'
                        : proj.has_external_translation
                          ? 'bg-[var(--amber)]'
                          : 'bg-[var(--text-muted)]/50'
                    "
                  />
                  {{ getMountStatus(proj) }}
                </span>
              </div>
            </div>
          </article>
        </div>
      </div>
    </div>

    <LibraryQuickDrawer
      v-if="drawerProject && !batchMode"
      :project="drawerProject"
      @delete-project="handleDeleteCard"
    />

    <ScanModal v-if="showScanModal" @close="showScanModal = false" />
    <LibraryStatsModal v-if="showStatsModal" @close="showStatsModal = false" />
    <BatchScrapeModal v-if="showBatchScrapeModal" @close="showBatchScrapeModal = false" />
    <VersionMatchModal
      v-if="versionMatchCtx"
      :context="versionMatchCtx"
      @close="versionMatchCtx = null"
    />
  </div>
</template>
