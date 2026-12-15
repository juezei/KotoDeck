<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  Archive,
  Gamepad2,
  ListTodo,
  Moon,
  RefreshCw,
  Settings,
  Sun,
} from 'lucide-vue-next'
import {
  fetchProjects,
  getCoverUrl,
  waitForBackendReady,
  type ProjectSummary,
} from '@/api/client'

type NavKey = 'library' | 'tasks' | 'saves' | 'settings'

const activeNav = ref<NavKey>('library')
const isDark = ref(true)
const backendReady = ref(false)
const backendVersion = ref('')
const backendError = ref('')
const loading = ref(false)
const projects = ref<ProjectSummary[]>([])

const navItems: { key: NavKey; label: string; icon: typeof Gamepad2 }[] = [
  { key: 'library', label: '游戏库', icon: Gamepad2 },
  { key: 'tasks', label: '任务中心', icon: ListTodo },
  { key: 'saves', label: '存档中心', icon: Archive },
  { key: 'settings', label: '设置', icon: Settings },
]

function toggleTheme() {
  isDark.value = !isDark.value
  document.documentElement.classList.toggle('dark', isDark.value)
}

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

async function connectAndLoad() {
  loading.value = true
  backendError.value = ''
  try {
    const hs = await waitForBackendReady(6000)
    backendReady.value = true
    backendVersion.value = hs.version
    const res = await fetchProjects()
    projects.value = res.projects || []
  } catch (err) {
    backendReady.value = false
    backendError.value = err instanceof Error ? err.message : '连接后端失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  document.documentElement.classList.toggle('dark', isDark.value)
  connectAndLoad()
})
</script>

<template>
  <div class="flex h-screen flex-col bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
    <!-- 主体：左窄右宽 -->
    <div class="flex min-h-0 flex-1">
      <!-- 左侧导航栏（200px，仅 4 入口 + 主题切换） -->
      <aside class="flex w-52 shrink-0 flex-col border-r border-zinc-200 bg-zinc-50/70 p-3 dark:border-white/10 dark:bg-zinc-900/60">
        <div class="mb-4 flex items-center gap-2 px-2 py-1.5">
          <Gamepad2 class="h-5 w-5 text-indigo-500" :stroke-width="1.75" />
          <span class="text-sm font-semibold tracking-tight">KotoDeck</span>
          <span v-if="backendVersion" class="ml-auto font-mono text-[11px] text-zinc-400">
            v{{ backendVersion }}
          </span>
        </div>

        <nav class="flex flex-1 flex-col gap-1">
          <button
            v-for="item in navItems.slice(0, 3)"
            :key="item.key"
            type="button"
            class="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors"
            :class="
              activeNav === item.key
                ? 'bg-indigo-500/12 font-medium text-indigo-600 dark:text-indigo-400'
                : 'text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5'
            "
            @click="activeNav = item.key"
          >
            <component :is="item.icon" class="h-4 w-4" :stroke-width="1.75" />
            <span>{{ item.label }}</span>
          </button>

          <div class="my-2 border-t border-zinc-200 dark:border-white/10" />

          <button
            type="button"
            class="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors"
            :class="
              activeNav === 'settings'
                ? 'bg-indigo-500/12 font-medium text-indigo-600 dark:text-indigo-400'
                : 'text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5'
            "
            @click="activeNav = 'settings'"
          >
            <Settings class="h-4 w-4" :stroke-width="1.75" />
            <span>设置</span>
          </button>
        </nav>

        <button
          type="button"
          class="mt-auto flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-600 transition-colors hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5"
          @click="toggleTheme"
        >
          <Sun v-if="isDark" class="h-4 w-4" :stroke-width="1.75" />
          <Moon v-else class="h-4 w-4" :stroke-width="1.75" />
          <span>{{ isDark ? '切换浅色' : '切换深色' }}</span>
        </button>
      </aside>

      <!-- 右侧主内容区 -->
      <main class="min-w-0 flex-1 overflow-y-auto p-6">
        <div v-if="activeNav === 'library'" class="space-y-5">
          <div class="flex items-center justify-between gap-4">
            <h1 class="text-lg font-semibold">游戏库</h1>
            <button
              type="button"
              :disabled="loading"
              class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-700 transition-colors hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
              @click="connectAndLoad"
            >
              <RefreshCw class="h-4 w-4" :class="{ 'animate-spin': loading }" :stroke-width="1.75" />
              <span>刷新</span>
            </button>
          </div>

          <div
            v-if="backendError"
            class="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-600 dark:text-rose-400"
          >
            {{ backendError }}（请先在根目录运行 <code class="font-mono">python run_server.py</code>）
          </div>

          <div
            v-else-if="!loading && projects.length === 0"
            class="rounded-xl border border-dashed border-zinc-300 p-10 text-center text-sm text-zinc-500 dark:border-white/10"
          >
            当前游戏库为空，后端已就绪，Phase 3 将在此接入扫盘入库与完整卡片交互。
          </div>

          <div
            v-else
            class="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-5"
          >
            <article
              v-for="proj in projects"
              :key="proj.id"
              class="overflow-hidden rounded-xl border border-zinc-200 bg-white transition-colors hover:border-zinc-300 dark:border-white/10 dark:bg-zinc-900 dark:hover:border-white/20"
            >
              <div class="relative aspect-[4/3] bg-zinc-100 dark:bg-zinc-800">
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
              </div>
              <div class="space-y-1 p-3">
                <h2 class="line-clamp-2 text-sm font-medium leading-snug">
                  {{ proj.name }}
                </h2>
                <p class="font-mono text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
                  {{ formatHours(proj.play_seconds) }} ·
                  {{ proj.hook_installed ? '已挂载' : '未挂载' }}
                </p>
              </div>
            </article>
          </div>
        </div>

        <div v-else class="rounded-xl border border-dashed border-zinc-300 p-10 text-center text-sm text-zinc-500 dark:border-white/10">
          该页面将在 Phase 3 按 <code class="font-mono">docs/UI_DESIGN.md</code> 补全。
        </div>
      </main>
    </div>

    <!-- 底部常驻细状态栏（32px） -->
    <footer class="flex h-8 shrink-0 items-center justify-between border-t border-zinc-200 bg-zinc-50 px-4 text-xs text-zinc-500 dark:border-white/10 dark:bg-zinc-900/80 dark:text-zinc-400">
      <div class="flex items-center gap-2">
        <span
          class="inline-block h-2 w-2 rounded-full"
          :class="backendReady ? 'bg-emerald-500' : 'bg-rose-500'"
        />
        <span>{{ backendReady ? '后端已连接' : '后端未连接' }}</span>
      </div>
      <div class="font-mono tabular-nums">
        已入库 {{ projects.length }} 款游戏
      </div>
    </footer>
  </div>
</template>
