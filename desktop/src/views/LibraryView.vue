<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  FolderSearch,
  Gamepad2,
  LayoutGrid,
  Play,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import { browsePath, launchProject, openProject } from '@/api/projects'
import ScanModal from '@/components/ScanModal.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const app = useAppStore()
const toast = useToastStore()

const searchQuery = ref('')
const selectedEngine = ref('all')
const portraitMode = ref(false)
const showScanModal = ref(false)
const addingGame = ref(false)
const launchingId = ref<string | null>(null)

const engineFilters = [
  { key: 'all', label: '全部' },
  { key: 'renpy', label: "Ren'Py" },
  { key: 'rpgmaker', label: 'RPGM' },
  { key: 'unity', label: 'Unity' },
  { key: 'tyrano', label: 'Tyrano' },
  { key: 'generic', label: '通用' },
]

const filteredProjects = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return app.projects.filter((p) => {
    const eng = (p.engine || '').toLowerCase()
    if (selectedEngine.value !== 'all') {
      if (selectedEngine.value === 'rpgmaker') {
        if (!eng.startsWith('rpgmaker')) return false
      } else if (eng !== selectedEngine.value) {
        return false
      }
    }
    if (!q) return true
    const hay = `${p.name || ''} ${p.id || ''} ${p.game_dir || ''}`.toLowerCase()
    return hay.includes(q)
  })
})

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

function getMountStatus(p: ProjectSummary): string {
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
      const ok = await toast.confirm({
        title: '检测到疑似同款游戏旧版本',
        message: `${res.reason || '识别到已有项目'}。\n是否将其关联更新到已有项目「${res.matched_project.name}」？\n（点击取消将作为全新游戏单独入库）`,
        confirmText: '关联升级',
        cancelText: '单独入库',
      })
      const finalRes = ok
        ? await openProject({ game_dir: picked.path, relocate_project_id: res.matched_project.id })
        : await openProject({ game_dir: picked.path, force_new: true })
      if (finalRes.project) {
        app.upsertProject(finalRes.project)
        toast.success(`已入库：${finalRes.project.name}`)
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
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部工具栏 -->
    <div class="flex flex-wrap items-center gap-3">
      <div class="relative min-w-[220px] flex-1 max-w-sm">
        <Search class="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-zinc-400" />
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索游戏名 / RJ号 / 路径..."
          class="w-full rounded-lg border border-zinc-200 bg-transparent py-1.5 pr-3 pl-9 text-sm outline-none focus:border-indigo-500 dark:border-white/10"
        />
      </div>

      <!-- 引擎筛选胶囊 -->
      <div class="flex flex-wrap items-center gap-1 rounded-lg border border-zinc-200 p-0.5 dark:border-white/10">
        <button
          v-for="f in engineFilters"
          :key="f.key"
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            selectedEngine === f.key
              ? 'bg-indigo-600 font-medium text-white'
              : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'
          "
          @click="selectedEngine = f.key"
        >
          {{ f.label }}
        </button>
      </div>

      <!-- 右侧主操作 -->
      <div class="ml-auto flex items-center gap-2">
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

    <!-- 后端未连接提示 -->
    <div
      v-if="app.backendError"
      class="flex items-center justify-between gap-4 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-600 dark:text-rose-400"
    >
      <span>{{ app.backendError }}（请先在根目录运行 <code class="font-mono">python run_server.py</code>）</span>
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
        {{ app.projects.length === 0 ? '游戏库还是空的，去扫描本地游戏目录吧' : '没有符合当前筛选条件的游戏' }}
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
    </div>

    <!-- 自适应封面海报墙 -->
    <div v-else class="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-5">
      <article
        v-for="proj in filteredProjects"
        :key="proj.id"
        class="group cursor-pointer overflow-hidden rounded-xl border border-zinc-200 bg-white transition-colors hover:border-zinc-300 dark:border-white/10 dark:bg-zinc-900 dark:hover:border-white/20"
        @click="app.openWorkbench(proj.id)"
      >
        <div
          class="relative overflow-hidden bg-zinc-100 dark:bg-zinc-800"
          :class="portraitMode ? 'aspect-[3/4]' : 'aspect-[4/3]'"
        >
          <img
            v-if="proj.cover"
            :src="getCoverUrl(proj.id)"
            :alt="proj.name"
            class="h-full w-full object-cover"
          />
          <div
            v-else
            class="flex h-full w-full items-center justify-center text-zinc-400 dark:text-zinc-600"
          >
            <Gamepad2 class="h-8 w-8" :stroke-width="1.5" />
          </div>

          <span
            class="absolute top-2 right-2 rounded-md bg-black/60 px-2 py-0.5 font-mono text-[11px] text-zinc-100 backdrop-blur-sm"
          >
            {{ proj.engine || 'unknown' }}
          </span>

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
          </div>
        </div>

        <div class="space-y-1 p-3">
          <h2 class="line-clamp-2 text-sm font-medium leading-snug">
            {{ proj.name }}
          </h2>
          <p class="flex items-center gap-1.5 font-mono text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
            <span>{{ formatHours(proj.play_seconds) }}</span>
            <span>·</span>
            <span :class="proj.hook_installed ? 'text-emerald-600 dark:text-emerald-400' : ''">
              {{ getMountStatus(proj) }}
            </span>
          </p>
        </div>
      </article>
    </div>

    <ScanModal v-if="showScanModal" @close="showScanModal = false" />
  </div>
</template>
