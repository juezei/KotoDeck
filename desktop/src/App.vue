<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Gamepad2,
  ListTodo,
  Moon,
  Settings,
  Sun,
} from 'lucide-vue-next'
import ToastHost from '@/components/ToastHost.vue'
import LibraryView from '@/views/LibraryView.vue'
import { useAppStore, type NavKey } from '@/stores/app'

const app = useAppStore()

const topNavItems: { key: NavKey; label: string; icon: typeof Gamepad2 }[] = [
  { key: 'library', label: '游戏库', icon: Gamepad2 },
  { key: 'tasks', label: '任务中心', icon: ListTodo },
  { key: 'saves', label: '存档中心', icon: Archive },
]

function formatElapsed(sec: number): string {
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

onMounted(() => {
  app.initTheme()
  app.connect()
})

onBeforeUnmount(() => {
  app.stopPolling()
})
</script>

<template>
  <div class="flex h-screen flex-col bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
    <!-- 主体：左窄右宽 -->
    <div class="flex min-h-0 flex-1">
      <!-- 左侧导航栏（200px / 折叠 64px，仅 4 个一级入口） -->
      <aside
        class="flex shrink-0 flex-col border-r border-zinc-200 bg-zinc-50/70 p-2.5 transition-all dark:border-white/10 dark:bg-zinc-900/60"
        :class="app.sidebarCollapsed ? 'w-16' : 'w-52'"
      >
        <div class="mb-4 flex items-center gap-2 px-2 py-1.5">
          <Gamepad2 class="h-5 w-5 shrink-0 text-indigo-500" :stroke-width="1.75" />
          <span v-if="!app.sidebarCollapsed" class="truncate text-sm font-semibold tracking-tight">
            KotoDeck
          </span>
          <button
            type="button"
            class="ml-auto rounded p-1 text-zinc-400 hover:bg-zinc-200/60 hover:text-zinc-700 dark:hover:bg-white/5 dark:hover:text-zinc-200"
            :title="app.sidebarCollapsed ? '展开侧栏' : '折叠侧栏'"
            @click="app.sidebarCollapsed = !app.sidebarCollapsed"
          >
            <ChevronRight v-if="app.sidebarCollapsed" class="h-3.5 w-3.5" />
            <ChevronLeft v-else class="h-3.5 w-3.5" />
          </button>
        </div>

        <nav class="flex flex-1 flex-col gap-1">
          <button
            v-for="item in topNavItems"
            :key="item.key"
            type="button"
            :title="item.label"
            class="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors"
            :class="[
              app.activeNav === item.key
                ? 'bg-indigo-500/12 font-medium text-indigo-600 dark:text-indigo-400'
                : 'text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5',
              app.sidebarCollapsed ? 'justify-center' : '',
            ]"
            @click="app.navigate(item.key)"
          >
            <component :is="item.icon" class="h-4 w-4 shrink-0" :stroke-width="1.75" />
            <span v-if="!app.sidebarCollapsed" class="truncate">{{ item.label }}</span>
          </button>

          <div class="my-2 border-t border-zinc-200 dark:border-white/10" />

          <button
            type="button"
            title="设置"
            class="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors"
            :class="[
              app.activeNav === 'settings'
                ? 'bg-indigo-500/12 font-medium text-indigo-600 dark:text-indigo-400'
                : 'text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5',
              app.sidebarCollapsed ? 'justify-center' : '',
            ]"
            @click="app.navigate('settings')"
          >
            <Settings class="h-4 w-4 shrink-0" :stroke-width="1.75" />
            <span v-if="!app.sidebarCollapsed" class="truncate">设置</span>
          </button>
        </nav>

        <button
          type="button"
          :title="app.isDark ? '切换浅色' : '切换深色'"
          class="mt-auto flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-zinc-600 transition-colors hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-white/5"
          :class="app.sidebarCollapsed ? 'justify-center' : ''"
          @click="app.toggleTheme()"
        >
          <Sun v-if="app.isDark" class="h-4 w-4 shrink-0" :stroke-width="1.75" />
          <Moon v-else class="h-4 w-4 shrink-0" :stroke-width="1.75" />
          <span v-if="!app.sidebarCollapsed" class="truncate">
            {{ app.isDark ? '切换浅色' : '切换深色' }}
          </span>
        </button>
      </aside>

      <!-- 右侧主内容区 -->
      <main class="min-w-0 flex-1 overflow-y-auto p-6">
        <template v-if="app.activeNav === 'library'">
          <div v-if="app.selectedProject" class="space-y-4">
            <button
              type="button"
              class="text-sm text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
              @click="app.backToLibrary()"
            >
              ← 返回游戏库
            </button>
            <div class="rounded-xl border border-dashed border-zinc-300 p-10 text-center text-sm text-zinc-500 dark:border-white/10">
              「{{ app.selectedProject.name }}」游戏工作台（5 Tab）将在下一切片构建。
            </div>
          </div>
          <LibraryView v-else />
        </template>

        <div
          v-else
          class="rounded-xl border border-dashed border-zinc-300 p-10 text-center text-sm text-zinc-500 dark:border-white/10"
        >
          该页面将在 Phase 3 后续切片按 <code class="font-mono">docs/UI_DESIGN.md</code> 补全。
        </div>
      </main>
    </div>

    <!-- 底部常驻细状态栏（32px） -->
    <footer class="flex h-8 shrink-0 items-center justify-between gap-4 border-t border-zinc-200 bg-zinc-50 px-4 text-xs text-zinc-500 dark:border-white/10 dark:bg-zinc-900/80 dark:text-zinc-400">
      <div class="flex items-center gap-2">
        <span
          class="inline-block h-2 w-2 rounded-full"
          :class="app.backendReady ? 'bg-emerald-500' : 'bg-rose-500'"
        />
        <span>{{ app.backendReady ? `后端已连接 (v${app.backendVersion})` : '后端未连接' }}</span>
      </div>

      <div v-if="app.runningGames.length > 0" class="truncate font-mono tabular-nums text-emerald-600 dark:text-emerald-400">
        正在运行：{{ app.runningGames[0].name || app.runningGames[0].project_id }}
        ({{ formatElapsed(app.runningGames[0].elapsed_sec || 0) }})
      </div>

      <button
        v-if="app.runningTask"
        type="button"
        class="flex items-center gap-2 font-mono tabular-nums text-indigo-600 hover:underline dark:text-indigo-400"
        @click="app.navigate('tasks')"
      >
        <span>任务运行中 {{ Math.round((app.runningTask.progress || 0) * 100) }}%</span>
      </button>
      <div v-else class="font-mono tabular-nums">
        已入库 {{ app.projects.length }} 款游戏
      </div>
    </footer>

    <ToastHost />
  </div>
</template>
