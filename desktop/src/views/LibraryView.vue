<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { FolderSearch, Gamepad2, Loader2, PanelRightClose, PanelRightOpen } from 'lucide-vue-next'
import { ApiError, getTranslationProgress, type ProjectSummary } from '@/api/client'
import { verifiedOfficial } from '@/api/chineseLocalization'
import { coverLayout } from '@/api/coverLayout'
import {
  fetchSmartCollections,
  translateLibraryTitles,
  type SmartCollectionItem,
} from '@/api/libraryOrg'
import {
  browsePath,
  deleteProject,
  getProjectDisplayTitle,
  getProjectCapabilities,
  launchMessage,
  launchProject,
  openProject,
  type TaskItem,
} from '@/api/projects'
import { reportLaunchFailure } from '@/api/launchHelper'
import { restoreTrashedProject } from '@/api/projectTrash'
import { visibleWorkCards } from '@/api/workGroups'
import { namedAsync } from '@/components/asyncView'
import LibraryCollectionsBar from '@/components/LibraryCollectionsBar.vue'
import LibraryGuide from '@/components/LibraryGuide.vue'
import { useFirstGuide } from '@/stores/firstGuide'
import LibraryGameCard from '@/components/LibraryGameCard.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import LibraryToolbar, {
  type MountFilterKey,
  type StatusFilterKey,
} from '@/components/LibraryToolbar.vue'
import type { VersionMatchContext } from '@/components/VersionMatchModal.vue'

const BatchScrapeModal = namedAsync('BatchScrapeModal', () => import('@/components/BatchScrapeModal.vue'))
const LibraryStatsModal = namedAsync('LibraryStatsModal', () => import('@/components/LibraryStatsModal.vue'))
const ScanModal = namedAsync('ScanModal', () => import('@/components/ScanModal.vue'))
const ProjectTrashModal = namedAsync('ProjectTrashModal', () => import('@/components/ProjectTrashModal.vue'))
const ChineseMigrationModal = namedAsync('ChineseMigrationModal', () => import('@/components/ChineseMigrationModal.vue'))
const WorkGroupModal = namedAsync('WorkGroupModal', () => import('@/components/WorkGroupModal.vue'))
const VersionMatchModal = namedAsync('VersionMatchModal', () => import('@/components/VersionMatchModal.vue'))
import { normalizePlayStatus } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { matchesProjectSearch } from '@/utils/projectSearch'

const app = useAppStore()
const runningTranslations = computed(() => {
  const byProject = new Map<string, TaskItem>()
  for (const task of app.tasks) {
    if (task.project_id && task.type === 'translate' && task.status === 'running') byProject.set(task.project_id, task)
  }
  return byProject
})
const guide = useFirstGuide()
const libraryContent = ref<HTMLElement | null>(null)

async function openGuide() {
  batchMode.value = false
  selectedBatchIds.value = []
  if (!filteredProjects.value.length) resetAllFilters()
  guide.setActive(true)
  await nextTick()
  if (libraryContent.value) {
    libraryContent.value.scrollTop = 0
    libraryContent.value.querySelector<HTMLElement>('section[aria-label="首次成功向导"]')?.focus()
  }
}
const toast = useToastStore()

const searchQuery = ref('')
const selectedEngine = ref('all')
const selectedStatus = ref<StatusFilterKey>('all')
const selectedMount = ref<MountFilterKey>('all')
const sortOrder = ref<'recent' | 'name' | 'coverage' | 'created'>('recent')
const activeCollection = ref<SmartCollectionItem | null>(null)
const smartCollections = ref<SmartCollectionItem[]>([])
const batchMode = ref(false)
const selectedBatchIds = ref<string[]>([])
const portraitMode = ref(coverLayout.portrait)
watch(portraitMode, value => { coverLayout.portrait = value }, { flush: 'sync' })
const DRAWER_COLLAPSE_KEY = 'kotodeck_library_drawer_collapsed_v1'
function readInitialDrawerCollapsed(): boolean {
  if (typeof window === 'undefined') return false
  try {
    const saved = localStorage.getItem(DRAWER_COLLAPSE_KEY)
    if (saved === '1') return true
    if (saved === '0') return false
  } catch {
    // ignore storage errors
  }
  return window.innerWidth < 1280
}
const drawerCollapsed = ref(readInitialDrawerCollapsed())
function toggleDrawerCollapsed() {
  drawerCollapsed.value = !drawerCollapsed.value
  try {
    localStorage.setItem(DRAWER_COLLAPSE_KEY, drawerCollapsed.value ? '1' : '0')
  } catch {
    // ignore storage errors
  }
}

const showScanModal = ref(false)
const trashSelection = ref<string | null>(null)
const showChineseMigration = ref(false)
const workGroupSelection = ref<string | null>(null)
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
  const matching = app.projects.filter((p) => {
    if (colIds && !colIds.has(p.id)) return false
    if (selectedStatus.value === 'favorite') {
      if (!p.favorite) return false
    } else if (selectedStatus.value !== 'all') {
      if (normalizePlayStatus(p.play_status) !== selectedStatus.value) return false
    }
    if (selectedMount.value === 'official' && !verifiedOfficial(p.chinese_localization)) return false
    const mounted = p.hook_installed && getProjectCapabilities(p).canMount
    if (selectedMount.value === 'mounted' && !mounted) return false
    if (selectedMount.value === 'unmounted' && mounted) return false
    const eng = (p.engine || '').toLowerCase()
    if (selectedEngine.value !== 'all') {
      if (selectedEngine.value === 'rpgmaker') {
        if (eng !== 'rpgmaker' && eng !== 'rpgmaker_mv' && eng !== 'rpgmaker_mz') return false
      } else if (eng !== selectedEngine.value) {
        return false
      }
    }
    if (!q) return true
    return matchesProjectSearch(p, q)
  })
  const stamp = (p: ProjectSummary, key: 'last_launched_at' | 'created_at' | 'updated_at') => Number(p[key] || 0)
  return visibleWorkCards(matching, app.projects).sort((a, b) => {
    if (sortOrder.value === 'name') return getProjectDisplayTitle(a).localeCompare(getProjectDisplayTitle(b), 'zh-CN')
    if (sortOrder.value === 'coverage') {
      return getTranslationProgress(b).ratio - getTranslationProgress(a).ratio
    }
    if (sortOrder.value === 'created') return stamp(b, 'created_at') - stamp(a, 'created_at')
    return Math.max(stamp(b, 'last_launched_at'), stamp(b, 'updated_at'), stamp(b, 'created_at')) -
      Math.max(stamp(a, 'last_launched_at'), stamp(a, 'updated_at'), stamp(a, 'created_at'))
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

watch(
  filteredProjects,
  (list) => {
    if (list.length === 0) return
    if (!app.drawerProjectId || !list.some((p) => p.id === app.drawerProjectId)) {
      app.drawerProjectId = list[0].id
    }
  },
  { immediate: true },
)

async function loadCollections() {
  try {
    const res = await fetchSmartCollections()
    smartCollections.value = res.collections || []
  } catch {
    smartCollections.value = []
  }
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
    const similar = res.trash_match === 'similar' ? res.trash_projects?.[0] : undefined
    if (similar) toast.info('回收站有名称相似的项目，请核对。', {
      durationMs: 9000,
      action: { label: '打开回收站', onClick: () => { trashSelection.value = similar.id } },
    })
    if (res.need_confirm) {
      versionMatchCtx.value = {
        pickedPath: picked.path,
        matchedProject: res.matched_project,
        candidates: res.candidate_projects,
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
          void app.refreshProjects({ preserveOrder: true })
          app.bumpCoverRev()
        }, 3500)
      }
    }
  } catch (err) {
    const trashedId = err instanceof ApiError ? err.data.trashed_project_id : undefined
    if (typeof trashedId === 'string') {
      toast.info('该安装已在回收站，可恢复原有记录与词库。', {
        durationMs: 9000,
        action: { label: '打开回收站', onClick: () => { trashSelection.value = trashedId } },
      })
    } else {
      toast.error(err instanceof Error ? err.message : '添加游戏失败')
    }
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
    if (res.projects) app.mergeProjects(res.projects)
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
    toast.success(launchMessage(res.result, `已启动：${getProjectDisplayTitle(p)}`))
    app.refreshStatus()
  } catch (err) {
    reportLaunchFailure(err, toast, app, '启动游戏失败')
  } finally {
    launchingId.value = null
  }
}

async function handleDeleteCard(p: ProjectSummary) {
  const title = getProjectDisplayTitle(p)
  const ok = await toast.confirm({
    title: '移出游戏库',
    message: `将「${title}」移入回收站？\n项目记录和词库可恢复，游戏原文件保持原样。`,
    confirmText: '确认移出',
    danger: true,
  })
  if (!ok) return
  try {
    await deleteProject(p.id)
    app.removeProject(p.id)
    selectedBatchIds.value = selectedBatchIds.value.filter((id) => id !== p.id)
    void loadCollections()
    toast.info(`已移入回收站「${title}」`, {
      durationMs: 9000,
      action: { label: '撤销', onClick: () => void undoRemove(p.id) },
    })
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移出游戏失败')
  }
}

async function undoRemove(id: string) {
  try {
    const { project } = await restoreTrashedProject(id)
    app.upsertProject(project)
    refreshWorkGroups()
    toast.success(`已恢复「${getProjectDisplayTitle(project)}」`)
  } catch (err) {
    if (err instanceof ApiError && err.data.code === 'restore_similar_conflict') trashSelection.value = id
    toast.error(err instanceof Error ? err.message : '恢复失败')
  }
}

function refreshWorkGroups() {
  void loadCollections()
  void app.refreshProjects({ preserveOrder: true }).catch(() => toast.error('归并状态刷新失败，请刷新游戏库'))
}

onMounted(loadCollections)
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
        v-model:sort-order="sortOrder"
        @toggle-batch="batchMode = !batchMode; if (!batchMode) selectedBatchIds = []"
        @reset-filters="resetAllFilters"
        @reload-collections="loadCollections"
        @add-single="handleAddSingleGame"
        @open-scan="showScanModal = true"
        @open-guide="openGuide"
        @open-batch-scrape="showBatchScrapeModal = true"
        @open-stats="showStatsModal = true"
        @open-trash="trashSelection = ''"
        @open-chinese-migration="showChineseMigration = true"
        @open-work-group="workGroupSelection = drawerProject?.id ?? app.projects[0]?.id ?? ''"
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
          @open-trash="trashSelection = ''"
          @set-selection="(ids) => { selectedBatchIds = ids }"
        />
      </div>

      <div ref="libraryContent" class="min-h-0 flex-1 overflow-y-auto p-5">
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

        <LibraryGuide
          v-if="guide.active && app.backendReady && !batchMode && (drawerProject || !app.projects.length)"
          :project="drawerProject"
          :adding="addingGame"
          @scan="showScanModal = true"
          @add="handleAddSingleGame"
        />
        <div
          v-else-if="!app.backendError && !app.loadingProjects && filteredProjects.length === 0"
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
          v-if="filteredProjects.length > 0"
          class="grid gap-4.5"
          :class="
            portraitMode
              ? 'grid-cols-[repeat(auto-fill,minmax(184px,1fr))]'
              : 'grid-cols-[repeat(auto-fill,minmax(236px,1fr))]'
          "
        >
          <LibraryGameCard
            v-for="proj in filteredProjects"
            :key="proj.id"
            :project="proj"
            :translation-task="runningTranslations.get(proj.id)"
            :portrait-mode="portraitMode"
            :can-load-covers="app.canLoadCovers"
            :cover-rev="app.coverRev"
            :selected="batchMode ? selectedBatchIds.includes(proj.id) : drawerProject?.id === proj.id"
            :batch-mode="batchMode"
            :launching="launchingId === proj.id"
            @click="handleCardClick(proj)"
            @dblclick="!batchMode && app.openWorkbench(proj.id, 'overview')"
            @launch="handleLaunch(proj)"
            @open-work-group="workGroupSelection = proj.id"
          />
        </div>
      </div>
    </div>

    <div
      v-if="drawerProject && !batchMode"
      class="kt-border hidden shrink-0 border-l lg:flex"
    >
      <button
        type="button"
        class="kt-bar kt-text-muted flex w-6 items-center justify-center transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        :title="drawerCollapsed ? '展开右侧详情抽屉' : '折叠右侧详情抽屉（查看更多卡片）'"
        @click="toggleDrawerCollapsed"
      >
        <PanelRightOpen v-if="drawerCollapsed" class="h-3.5 w-3.5" />
        <PanelRightClose v-else class="h-3.5 w-3.5" />
      </button>
      <LibraryQuickDrawer
        v-if="!drawerCollapsed"
        :project="drawerProject"
        @delete-project="handleDeleteCard"
      />
    </div>

    <ScanModal v-if="showScanModal" @close="showScanModal = false" @open-trash="showScanModal = false; trashSelection = $event" />
    <ProjectTrashModal v-if="trashSelection !== null" :highlight-id="trashSelection" @close="trashSelection = null" @restored="refreshWorkGroups" />
    <ChineseMigrationModal v-if="showChineseMigration" @close="showChineseMigration = false" />
    <WorkGroupModal v-if="workGroupSelection !== null" :initial-project-id="workGroupSelection" @close="workGroupSelection = null" />
    <LibraryStatsModal v-if="showStatsModal" @close="showStatsModal = false" />
    <BatchScrapeModal v-if="showBatchScrapeModal" @close="showBatchScrapeModal = false" />
    <VersionMatchModal
      v-if="versionMatchCtx"
      :context="versionMatchCtx"
      @close="versionMatchCtx = null"
    />
  </div>
</template>
