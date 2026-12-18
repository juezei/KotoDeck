<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  BarChart3, FolderSearch, Gamepad2, Globe, LayoutGrid, Loader2, Play, Plus, RefreshCw, Search, SlidersHorizontal, Star, Trash2,
} from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import { browsePath, deleteProject, getProjectDisplayTitle, getProjectSubtitle, launchProject, openProject } from '@/api/projects'
import BatchScrapeModal from '@/components/BatchScrapeModal.vue'
import LibraryCollectionsBar from '@/components/LibraryCollectionsBar.vue'
import LibraryStatsModal from '@/components/LibraryStatsModal.vue'
import ScanModal from '@/components/ScanModal.vue'
import type { SmartCollectionItem } from '@/api/libraryOrg'
import {
  PLAY_STATUS_LIST,
  getPlayStatusMeta,
  normalizePlayStatus,
  type PlayStatusKey,
} from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

type StatusFilterKey = 'all' | PlayStatusKey | 'favorite'

const app = useAppStore()
const toast = useToastStore()

const searchQuery = ref('')
const selectedEngine = ref('all')
const selectedStatus = ref<StatusFilterKey>('all')
const activeCollection = ref<SmartCollectionItem | null>(null)
const batchMode = ref(false)
const selectedBatchIds = ref<string[]>([])
const portraitMode = ref(false)
const showScanModal = ref(false)
const showStatsModal = ref(false)
const showBatchScrapeModal = ref(false)
const addingGame = ref(false)
const launchingId = ref<string | null>(null)

const engineFilters = [
  { key: 'all', label: '全部引擎' }, { key: 'renpy', label: "Ren'Py" }, { key: 'rpgmaker', label: 'RPGM' },
  { key: 'unity', label: 'Unity' }, { key: 'tyrano', label: 'Tyrano' }, { key: 'generic', label: '通用' },
]

const statusCounts = computed(() => {
  const counts: Record<StatusFilterKey, number> = {
    all: app.projects.length, unplayed: 0, playing: 0, completed: 0, dropped: 0, favorite: 0,
  }
  for (const p of app.projects) {
    counts[normalizePlayStatus(p.play_status)] += 1
    if (p.favorite) counts.favorite += 1
  }
  return counts
})

const statusFilters: { key: StatusFilterKey; label: string }[] = [
  { key: 'all', label: '全部状态' },
  ...PLAY_STATUS_LIST.map((x) => ({ key: x.key as StatusFilterKey, label: x.label })),
  { key: 'favorite', label: '收藏' },
]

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
    const hay = `${p.title_zh || ''} ${p.name || ''} ${p.original_title || ''} ${aliasStr} ${p.rj_code || ''} ${p.id || ''} ${p.game_dir || ''} ${p.note || ''}`.toLowerCase()
    return hay.includes(q)
  })
})

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

function getMountStatus(p: ProjectSummary): string {
  if (p.translation_mode === 'official_zh') return '官中'
  if (p.hook_installed) return '已挂载'
  if ((p.translated_lines || 0) > 0) return '已翻译'
  return '未翻译'
}

async function handleAddSingleGame() {
  addingGame.value = true
  try {
    const picked = await browsePath('folder')
    if (!picked.path) return
    const res = await openProject({ game_dir: picked.path })
    if (res.need_confirm && res.matched_project) {
      const matchedName = getProjectDisplayTitle(res.matched_project)
      const verHint = res.parsed?.version ? `（检测到版本 v${res.parsed.version}）` : ''
      const ok = await toast.confirm({
        title: '检测到疑似同一作品的不同版本',
        message: `${res.reason || '识别到已有作品'}${verHint}。\n是否作为新版本归入作品「${matchedName}」（保留旧版本并共享词库）？\n（点击取消将作为全新作品单独入库）`,
        confirmText: '归入同作品',
        cancelText: '单独入库',
      })
      const finalRes = ok
        ? await openProject({ game_dir: picked.path, attach_to_project_id: res.matched_project.id })
        : await openProject({ game_dir: picked.path, force_new: true })
      if (finalRes.project) {
        app.upsertProject(finalRes.project)
        toast.success(
          ok
            ? `已作为新版本归入：${getProjectDisplayTitle(finalRes.project)}`
            : `已入库：${getProjectDisplayTitle(finalRes.project)}`
        )
      }
      return
    }
    if (res.project) {
      app.upsertProject(res.project)
      toast.success(`已入库：${res.project.name}`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加游戏失败')
  } finally {
    addingGame.value = false
  }
}

function handleCardClick(proj: ProjectSummary) {
  if (!batchMode.value) {
    app.openWorkbench(proj.id)
    return
  }
  const exists = selectedBatchIds.value.includes(proj.id)
  selectedBatchIds.value = exists
    ? selectedBatchIds.value.filter((x) => x !== proj.id)
    : [...selectedBatchIds.value, proj.id]
}

const isDesktopApp = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window

async function handleLaunch(p: ProjectSummary) {
  launchingId.value = p.id
  try {
    const res = await launchProject(p.id)
    if (res.project) app.upsertProject(res.project)
    toast.success(`已启动：${p.name}`)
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
</script>

<template>
  <div class="space-y-4">
    <!-- 顶部主工具栏 -->
    <div class="flex flex-wrap items-center gap-3">
      <div class="relative min-w-[220px] flex-1 max-w-sm">
        <Search class="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-zinc-400" />
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索游戏名 / RJ号 / 路径 / 备注..."
          class="w-full rounded-lg border border-zinc-200 bg-transparent py-1.5 pr-3 pl-9 text-sm outline-none focus:border-indigo-500 dark:border-white/10"
        />
      </div>

      <!-- 右侧主操作 -->
      <div class="ml-auto flex items-center gap-2">
        <button
          type="button"
          :disabled="!app.backendReady"
          title="游玩时长排行榜与年度热力图"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="showStatsModal = true"
        >
          <BarChart3 class="h-3.5 w-3.5 text-indigo-500" />
          <span>游玩看板</span>
        </button>

        <button
          type="button"
          :disabled="!app.backendReady || app.projects.length === 0"
          title="一键批量刮削缺失中文译名与封面"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="showBatchScrapeModal = true"
        >
          <Globe class="h-3.5 w-3.5 text-emerald-500" />
          <span>批量刮削</span>
        </button>

        <button
          type="button"
          :title="portraitMode ? '切换 4:3 横版封面' : '切换 3:4 竖版海报'"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="portraitMode = !portraitMode"
        >
          <LayoutGrid class="h-3.5 w-3.5" />
          <span>{{ portraitMode ? '3:4' : '4:3' }}</span>
        </button>

        <button
          type="button"
          :disabled="app.loadingProjects"
          class="rounded-lg border border-zinc-200 p-1.5 text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          title="刷新游戏库"
          @click="app.refreshProjects()"
        >
          <RefreshCw class="h-4 w-4" :class="{ 'animate-spin': app.loadingProjects }" />
        </button>

        <button
          type="button"
          :disabled="addingGame || !app.backendReady"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-700 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-200 dark:hover:bg-white/5"
          @click="handleAddSingleGame"
        >
          <Plus class="h-4 w-4" />
          <span>添加游戏</span>
        </button>

        <button
          type="button"
          :disabled="!app.backendReady"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="showScanModal = true"
        >
          <FolderSearch class="h-4 w-4" />
          <span>扫盘入库</span>
        </button>
      </div>
    </div>

    <!-- 游玩状态 + 引擎双筛选条 -->
    <div class="flex flex-wrap items-center justify-between gap-2.5">
      <div class="flex flex-wrap items-center gap-1 rounded-lg border border-zinc-200 p-0.5 dark:border-white/10">
        <button
          v-for="s in statusFilters"
          :key="s.key"
          type="button"
          class="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            selectedStatus === s.key
              ? 'bg-indigo-600 font-medium text-white'
              : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'
          "
          @click="selectedStatus = s.key"
        >
          <Star v-if="s.key === 'favorite'" class="h-3 w-3" />
          <span>{{ s.label }}</span>
          <span
            class="font-mono text-[10px] tabular-nums"
            :class="selectedStatus === s.key ? 'text-indigo-100' : 'text-zinc-400'"
          >
            {{ statusCounts[s.key] }}
          </span>
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-1 rounded-lg border border-zinc-200 p-0.5 dark:border-white/10">
        <button
          v-for="f in engineFilters"
          :key="f.key"
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            selectedEngine === f.key
              ? 'bg-zinc-800 font-medium text-white dark:bg-zinc-200 dark:text-zinc-900'
              : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'
          "
          @click="selectedEngine = f.key"
        >
          {{ f.label }}
        </button>
      </div>
    </div>

    <!-- 智能集合与批量整理栏 -->
    <LibraryCollectionsBar
      :active-collection-id="activeCollection?.id || ''"
      :batch-mode="batchMode"
      :selected-ids="selectedBatchIds"
      @select-collection="(c) => { activeCollection = c }"
      @toggle-batch-mode="batchMode = !batchMode; if (!batchMode) selectedBatchIds = []"
      @clear-selection="selectedBatchIds = []"
    />

    <!-- 后端启动连接中提示 -->
    <div
      v-if="app.connecting && !app.backendReady && !app.backendError"
      class="flex items-center gap-2.5 rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-4 text-sm text-indigo-600 dark:text-indigo-300"
    >
      <Loader2 class="h-4 w-4 animate-spin" />
      <span>正在启动并连接本地后端服务，请稍候...</span>
    </div>

    <!-- 后端未连接提示 -->
    <div
      v-else-if="app.backendError"
      class="flex items-center justify-between gap-4 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-600 dark:text-rose-400"
    >
      <span v-if="isDesktopApp">{{ app.backendError }}（后台正在自动重连，也可点击右侧立即重试）</span>
      <span v-else>{{ app.backendError }}（请先在根目录运行 <code class="font-mono">python run_server.py</code>）</span>
      <button
        type="button"
        class="shrink-0 rounded-lg border border-rose-500/30 px-3 py-1 text-xs font-medium hover:bg-rose-500/10"
        @click="app.connect()"
      >
        重试连接
      </button>
    </div>

    <!-- 空状态引导 -->
    <div
      v-else-if="!app.loadingProjects && filteredProjects.length === 0"
      class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 py-16 text-center dark:border-white/10"
    >
      <Gamepad2 class="h-10 w-10 text-zinc-400 dark:text-zinc-600" :stroke-width="1.5" />
      <p class="mt-3 text-sm text-zinc-600 dark:text-zinc-400">
        {{ app.projects.length === 0 ? '游戏库还是空的，去扫描本地游戏目录吧' : '没有符合当前状态/筛选条件的游戏' }}
      </p>
      <button
        v-if="app.projects.length === 0"
        type="button"
        class="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
        @click="showScanModal = true"
      >
        <FolderSearch class="h-4 w-4" />
        <span>去扫盘入库</span>
      </button>
      <button
        v-else
        type="button"
        class="mt-4 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
        @click="selectedStatus = 'all'; selectedEngine = 'all'; searchQuery = ''"
      >
        重置筛选
      </button>
    </div>

    <!-- 自适应封面海报墙 -->
    <div v-else class="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-5">
      <article
        v-for="proj in filteredProjects"
        :key="proj.id"
        class="group cursor-pointer overflow-hidden rounded-xl border bg-white transition-colors dark:bg-zinc-900"
        :class="
          batchMode && selectedBatchIds.includes(proj.id)
            ? 'border-indigo-500 ring-2 ring-indigo-500/30'
            : 'border-zinc-200 hover:border-zinc-300 dark:border-white/10 dark:hover:border-white/20'
        "
        @click="handleCardClick(proj)"
      >
        <div
          class="relative overflow-hidden bg-zinc-100 dark:bg-zinc-800"
          :class="portraitMode ? 'aspect-[3/4]' : 'aspect-[4/3]'"
        >
          <img v-if="proj.cover" :src="getCoverUrl(proj.id, app.coverRev)" :alt="proj.name" class="h-full w-full object-cover" />
          <div v-else class="flex h-full w-full items-center justify-center text-zinc-400 dark:text-zinc-600">
            <Gamepad2 class="h-8 w-8" :stroke-width="1.5" />
          </div>

          <!-- 左上角：游玩状态 + 收藏角标 -->
          <div class="absolute top-2 left-2 flex items-center gap-1">
            <span
              class="rounded-md px-2 py-0.5 text-[11px] font-medium backdrop-blur-sm"
              :class="getPlayStatusMeta(proj.play_status).badgeClass"
            >
              {{ getPlayStatusMeta(proj.play_status).label }}
            </span>
            <span
              v-if="proj.favorite"
              class="flex h-5 w-5 items-center justify-center rounded-md bg-black/60 text-amber-400 backdrop-blur-sm"
            >
              <Star class="h-3 w-3 fill-current" />
            </span>
          </div>

          <!-- 右上角：引擎 + 多版本徽章 -->
          <div class="absolute top-2 right-2 flex items-center gap-1">
            <span
              v-if="(proj.installations?.length || proj.version_count || 0) > 1"
              class="rounded-md bg-indigo-600/85 px-1.5 py-0.5 font-mono text-[10px] font-medium text-white backdrop-blur-sm"
            >
              {{ proj.installations?.length || proj.version_count }}版本
            </span>
            <span
              class="rounded-md bg-black/60 px-2 py-0.5 font-mono text-[11px] text-zinc-100 backdrop-blur-sm"
            >
              {{ proj.engine || 'unknown' }}
            </span>
          </div>

          <!-- 悬停操作层 -->
          <div
            class="absolute inset-0 flex items-center justify-center gap-2 bg-black/55 opacity-0 transition-opacity group-hover:opacity-100"
          >
            <button
              type="button"
              :disabled="launchingId === proj.id"
              class="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-60"
              @click.stop="handleLaunch(proj)"
            >
              <Play class="h-3.5 w-3.5" />
              <span>{{ launchingId === proj.id ? '启动中' : '开始游戏' }}</span>
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-lg bg-zinc-900/90 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-800"
              @click.stop="app.openWorkbench(proj.id)"
            >
              <SlidersHorizontal class="h-3.5 w-3.5" />
              <span>工作台</span>
            </button>
            <button
              type="button"
              title="移出游戏库（不删游戏文件）"
              class="inline-flex items-center justify-center rounded-lg bg-rose-600/90 p-1.5 text-white hover:bg-rose-500"
              @click.stop="handleDeleteCard(proj)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div class="space-y-1 p-3">
          <h2 class="line-clamp-2 text-sm font-medium leading-snug">
            {{ getProjectDisplayTitle(proj) }}
          </h2>
          <p
            v-if="getProjectSubtitle(proj)"
            class="truncate text-[11px] text-zinc-400 dark:text-zinc-500"
          >
            {{ getProjectSubtitle(proj) }}
          </p>
          <p class="flex items-center gap-1.5 font-mono text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
            <span>{{ formatHours(proj.play_seconds) }}</span>
            <span>·</span>
            <span
              :class="
                proj.hook_installed || proj.translation_mode === 'official_zh'
                  ? 'text-emerald-600 dark:text-emerald-400'
                  : ''
              "
            >
              {{ getMountStatus(proj) }}
            </span>
          </p>
        </div>
      </article>
    </div>

    <ScanModal v-if="showScanModal" @close="showScanModal = false" />
    <LibraryStatsModal v-if="showStatsModal" @close="showStatsModal = false" />
    <BatchScrapeModal v-if="showBatchScrapeModal" @close="showBatchScrapeModal = false" />
  </div>
</template>
