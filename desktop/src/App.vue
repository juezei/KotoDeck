<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { getTaskDisplayTitle, getTaskPercent } from '@/api/projects'
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Gamepad2,
  ListTodo,
  Moon,
  ScanText,
  Settings,
  Sun,
} from 'lucide-vue-next'
import { toggleOverlayWindow } from '@/api/overlay'
import ToastHost from '@/components/ToastHost.vue'
import LibraryView from '@/views/LibraryView.vue'
import SavesView from '@/views/SavesView.vue'
import SettingsView from '@/views/SettingsView.vue'
import TasksView from '@/views/TasksView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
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
          <WorkbenchView v-if="app.selectedProject" :project="app.selectedProject" />
          <LibraryView v-else />
        </template>
        <TasksView v-else-if="app.activeNav === 'tasks'" />
        <SavesView v-else-if="app.activeNav === 'saves'" />
        <SettingsView v-else-if="app.activeNav === 'settings'" />
      </main>
    </div>

    <!-- 底部常驻细状态栏（32px） -->
    <footer class="flex h-8 shrink-0 items-center justify-between gap-4 border-t border-zinc-200 bg-zinc-50 px-4 text-xs text-zinc-500 dark:border-white/10 dark:bg-zinc-900/80 dark:text-zinc-400">
      <div class="flex items-center gap-2">
        <span
          class="inline-block h-2 w-2 rounded-full"
          :class="app.backendReady ? 'bg-emerald-500' : 'bg-rose-500'"
        />
        <span>{{ app.backendReady ? `后端已连接 (v${app.appVersion})` : '后端已离线' }}</span>
        <button
          v-if="!app.backendReady"
          type="button"
          class="rounded border border-rose-500/30 px-1.5 py-0.5 text-[11px] text-rose-500 hover:bg-rose-500/10"
          @click="app.connect()"
        >
          重连
        </button>
        <button
          v-if="app.updateInfo?.has_update"
          type="button"
          class="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[11px] text-emerald-600 hover:bg-emerald-500/25 dark:text-emerald-400"
          @click="app.openSettingsTab('general')"
        >
          发现新版本 v{{ app.updateInfo.latest_version }}
        </button>
      </div>

      <div v-if="app.runningGames.length > 0" class="truncate font-mono tabular-nums text-emerald-600 dark:text-emerald-400">
        正在运行：{{ app.runningGames[0].name || app.runningGames[0].project_id }}
        ({{ formatElapsed(app.runningGames[0].elapsed_sec || 0) }})
      </div>

      <div class="flex items-center gap-3">
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-zinc-500 hover:bg-zinc-200/70 hover:text-indigo-600 dark:text-zinc-400 dark:hover:bg-white/10 dark:hover:text-indigo-400"
          title="唤起/隐藏局内半透明悬浮窗（支持截屏 OCR 与局内修译）"
          @click="toggleOverlayWindow()"
        >
          <ScanText class="h-3.5 w-3.5" />
          <span>悬浮窗</span>
        </button>

        <button
          v-if="app.runningTask"
          type="button"
          class="flex items-center gap-2 font-mono tabular-nums text-indigo-600 hover:underline dark:text-indigo-400"
          @click="app.navigate('tasks')"
        >
          <span>{{ getTaskDisplayTitle(app.runningTask) }} {{ getTaskPercent(app.runningTask) }}%</span>
        </button>
        <div v-else class="font-mono tabular-nums">
          已入库 {{ app.projects.length }} 款游戏
        </div>
      </div>
    </footer>

    <ToastHost />
  </div>
</template>
