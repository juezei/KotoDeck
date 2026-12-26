<script setup lang="ts">
import { invoke } from '@tauri-apps/api/core'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Archive,
  BarChart3,
  Check,
  Eye,
  EyeOff,
  Gamepad2,
  ListTodo,
  Minus,
  Palette,
  ScanText,
  Search,
  Settings,
  Square,
  X,
} from 'lucide-vue-next'
import { broadcastActiveProject, toggleOverlayWindow } from '@/api/overlay'
import { getProjectDisplayTitle, getTaskDisplayTitle, getTaskPercent } from '@/api/projects'
import CommandPaletteModal from '@/components/CommandPaletteModal.vue'
import ToastHost from '@/components/ToastHost.vue'
import { useAppStore, type NavKey, type ThemePresetKey } from '@/stores/app'
import { useFirstGuide } from '@/stores/firstGuide'
import { useToastStore } from '@/stores/toast'
import LibraryView from '@/views/LibraryView.vue'

import { namedAsync } from '@/components/asyncView'

const WorkbenchView = namedAsync('WorkbenchView', () => import('@/views/WorkbenchView.vue'))
const SavesView = namedAsync('SavesView', () => import('@/views/SavesView.vue'))
const TasksView = namedAsync('TasksView', () => import('@/views/TasksView.vue'))
const SettingsView = namedAsync('SettingsView', () => import('@/views/SettingsView.vue'))
const LibraryStatsModal = namedAsync('LibraryStatsModal', () => import('@/components/LibraryStatsModal.vue'))
const app = useAppStore()
const toast = useToastStore()
const guide = useFirstGuide()
watch(
  () => app.backendReady && !app.connecting && !app.loadingProjects && !app.backendError,
  (ready) => { if (ready) guide.initialize(app.projects.length === 0) },
)
watch(() => app.selectedProjectId || app.drawerProjectId, (id) => {
  void broadcastActiveProject(id || '')
})

const isDesktopApp = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
const showThemePop = ref(false)

const topNavItems: { key: NavKey; label: string; icon: typeof Gamepad2 }[] = [
  { key: 'library', label: '游戏库', icon: Gamepad2 },
  { key: 'saves', label: '存档', icon: Archive },
  { key: 'tasks', label: '任务中心', icon: ListTodo },
  { key: 'settings', label: '设置', icon: Settings },
]

const themeOptions: { key: ThemePresetKey; label: string; desc: string }[] = [
  { key: 'obsidian', label: '深曜石 Obsidian', desc: '默认高对比深色工作台' },
  { key: 'warm-ink', label: '暖墨炭 Warm Ink', desc: '低蓝光长文护眼校对' },
  { key: 'paper', label: '暖纸白 Paper', desc: '日系作品图录浅色模式' },
]

const runningTaskCount = computed(() => app.tasks.filter((t) => t.status === 'running').length)

function formatElapsed(sec: number): string {
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function handleNavClick(key: NavKey) {
  showThemePop.value = false
  if (key === 'library') {
    app.navigate('library')
    app.backToLibrary()
  } else {
    app.navigate(key)
  }
}

function handleTogglePrivacy() {
  app.togglePrivacyMode()
  toast.info(app.privacyMode ? '已开启封面隐私模糊 (Ctrl+Shift+H)' : '已恢复显示游戏封面')
}

async function handleToggleOverlay() {
  if (!isDesktopApp) {
    toast.info('局内伴随窗仅在桌面客户端中可用')
    return
  }
  try {
    await toggleOverlayWindow()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : `伴随窗操作失败：${String(err)}`)
  }
}

async function handleWinAction(action: 'minimize' | 'maximize' | 'close') {
  if (!isDesktopApp) return
  try {
    const cmd =
      action === 'minimize'
        ? 'window_minimize'
        : action === 'maximize'
          ? 'window_toggle_maximize'
          : 'window_close'
    await invoke(cmd)
  } catch (err) {
    toast.error(err instanceof Error ? `窗口操作失败：${err.message}` : `窗口操作失败：${String(err)}`)
  }
}

function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    if (!app.showCommandPalette && document.querySelector('.fixed.inset-0')) return
    showThemePop.value = false
    app.showCommandPalette = !app.showCommandPalette
  } else if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'h') {
    e.preventDefault()
    handleTogglePrivacy()
  } else if (e.key === 'Escape' && showThemePop.value) {
    showThemePop.value = false
  }
}

function onGlobalClick() {
  if (showThemePop.value) showThemePop.value = false
}

onMounted(() => {
  app.initTheme()
  app.connect()
  window.addEventListener('keydown', onGlobalKeydown)
  window.addEventListener('click', onGlobalClick)
})

onBeforeUnmount(() => {
  app.stopPolling()
  window.removeEventListener('keydown', onGlobalKeydown)
  window.removeEventListener('click', onGlobalClick)
})
</script>

<template>
  <div class="kt-app flex h-screen flex-col overflow-hidden select-none">
    <!-- 全站唯一 48px 无边框一体化主顶栏（取消左侧常驻侧边栏） -->
    <header
      data-tauri-drag-region
      class="kt-bar relative z-30 flex h-12 shrink-0 items-center gap-1.5 border-b px-3.5"
    >
      <!-- 品牌入口 -->
      <button
        type="button"
        title="返回游戏库首页"
        class="mr-1 inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-2 py-1 text-sm font-semibold tracking-tight transition-colors hover:bg-[var(--bg-hover)]"
        @click="handleNavClick('library')"
      >
        <img src="/favicon.svg" alt="" class="h-6 w-6 shrink-0 rounded-md shadow-2xs" />
        <span class="hidden sm:inline">KotoDeck</span>
      </button>

      <!-- 4 个一级平铺入口 -->
      <nav aria-label="主导航" class="flex shrink-0 items-center gap-1">
        <button
          v-for="item in topNavItems"
          :key="item.key"
          type="button"
          class="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 text-xs font-medium transition-colors"
          :class="
            app.activeNav === item.key
              ? 'bg-[var(--bg-elevated)] text-[var(--text-primary)] shadow-2xs'
              : 'kt-text-sec hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'
          "
          @click="handleNavClick(item.key)"
        >
          <component :is="item.icon" class="h-3.5 w-3.5 shrink-0" :stroke-width="1.75" />
          <span>{{ item.label }}</span>
          <span
            v-if="item.key === 'library' && app.projects.length > 0"
            class="kt-surface kt-border kt-text-sec rounded-full border px-1.5 py-0.2 font-mono text-[10px] tabular-nums"
          >
            {{ app.projects.length }}
          </span>
          <span
            v-if="item.key === 'tasks' && runningTaskCount > 0"
            class="rounded-full bg-[var(--amber)]/20 px-1.5 py-0.2 font-mono text-[10px] font-semibold tabular-nums text-[var(--amber)]"
          >
            {{ runningTaskCount }}
          </span>
        </button>
      </nav>

      <!-- 单游戏页上下文面包屑 -->
      <div
        v-if="app.activeNav === 'library' && app.selectedProject"
        class="ml-1 hidden max-w-[200px] items-center gap-1.5 truncate rounded-md bg-[var(--accent)]/12 px-2.5 py-1 text-xs font-medium text-[var(--accent)] xl:inline-flex"
      >
        <span class="opacity-60">/</span>
        <span class="truncate">{{ getProjectDisplayTitle(app.selectedProject) }}</span>
      </div>

      <!-- 空白拖拽区（双击切换最大化） -->
      <div
        data-tauri-drag-region
        class="h-full min-w-2 flex-1"
      />

      <!-- 右侧全局工具区 -->
      <button
        type="button"
        title="全局命令面板 (Ctrl+K)"
        class="kt-surface kt-border kt-text-muted hover:kt-border-strong inline-flex h-7.5 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border px-2.5 text-xs transition-colors hover:text-[var(--text-secondary)]"
        @click="app.showCommandPalette = true"
      >
        <Search class="h-3.5 w-3.5 shrink-0" :stroke-width="1.75" />
        <span class="hidden xl:inline">搜游戏、跳模块…</span>
        <kbd class="kt-elevated kt-border hidden rounded border px-1.5 py-0.5 font-mono text-[10px] lg:inline">
          Ctrl K
        </kbd>
      </button>

      <button
        type="button"
        :disabled="!app.backendReady"
        title="游玩时长统计与活跃热力图"
        class="kt-text-sec inline-flex h-7.5 w-7.5 items-center justify-center rounded-lg transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
        @click="app.showGlobalStatsModal = true"
      >
        <BarChart3 class="h-4 w-4" :stroke-width="1.75" />
      </button>

      <button
        type="button"
        title="封面隐私模糊开关 (Ctrl+Shift+H)"
        class="inline-flex h-7.5 w-7.5 items-center justify-center rounded-lg transition-colors"
        :class="
          app.privacyMode
            ? 'bg-[var(--accent)]/15 text-[var(--accent)]'
            : 'kt-text-sec hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'
        "
        @click="handleTogglePrivacy"
      >
        <EyeOff v-if="app.privacyMode" class="h-4 w-4" :stroke-width="1.75" />
        <Eye v-else class="h-4 w-4" :stroke-width="1.75" />
      </button>

      <button
        type="button"
        title="唤起/隐藏局内连续 OCR 伴随窗 (Alt+Q)"
        class="kt-text-sec inline-flex h-7.5 items-center gap-1.5 rounded-lg px-2 text-xs transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        @click="handleToggleOverlay"
      >
        <ScanText class="h-3.5 w-3.5" :stroke-width="1.75" />
        <span class="hidden lg:inline">伴随窗</span>
      </button>

      <!-- 三套主题快切 Popover -->
      <div class="relative" @click.stop>
        <button
          type="button"
          title="切换外观主题预设（深曜石 / 暖墨炭 / 暖纸白）"
          class="kt-text-sec inline-flex h-7.5 w-7.5 items-center justify-center rounded-lg transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          @click="showThemePop = !showThemePop"
        >
          <Palette class="h-4 w-4" :stroke-width="1.75" />
        </button>

        <div
          v-if="showThemePop"
          class="kt-surface kt-border-strong absolute top-9 right-0 z-50 w-56 rounded-xl border p-1.5 shadow-2xl"
        >
          <div class="kt-text-muted px-2.5 py-1 text-[11px] font-semibold">外观主题预设</div>
          <button
            v-for="th in themeOptions"
            :key="th.key"
            type="button"
            class="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-[var(--bg-hover)]"
            @click="app.setThemePreset(th.key); showThemePop = false"
          >
            <div>
              <div class="font-medium text-[var(--text-primary)]">{{ th.label }}</div>
              <div class="kt-text-muted text-[11px]">{{ th.desc }}</div>
            </div>
            <Check
              v-if="app.themePreset === th.key"
              class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]"
              :stroke-width="2.2"
            />
          </button>
        </div>
      </div>

      <!-- Tauri v2 无边框窗口控制键（桌面端自动显示，省去 Windows 原生 32px 标题栏） -->
      <div v-if="isDesktopApp" class="kt-border ml-1 flex items-center gap-0.5 border-l pl-2">
        <button
          type="button"
          title="最小化"
          class="kt-text-muted grid h-7 w-7 place-items-center rounded-md hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          @click="handleWinAction('minimize')"
        >
          <Minus class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          title="最大化 / 还原"
          class="kt-text-muted grid h-7 w-7 place-items-center rounded-md hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          @click="handleWinAction('maximize')"
        >
          <Square class="h-3 w-3" />
        </button>
        <button
          type="button"
          title="关闭至系统托盘"
          class="kt-text-muted grid h-7 w-7 place-items-center rounded-md hover:bg-[var(--rose)] hover:text-white"
          @click="handleWinAction('close')"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </header>

    <!-- 主内容舞台（无左侧栏，100% 水平画布） -->
    <main class="min-h-0 flex-1 overflow-hidden select-text">
      <template v-if="app.activeNav === 'library'">
        <WorkbenchView v-if="app.selectedProject" :project="app.selectedProject" @toggle-overlay="handleToggleOverlay" />
        <LibraryView v-else />
      </template>
      <div v-else-if="app.activeNav === 'tasks'" class="h-full overflow-y-auto p-5 sm:p-6">
        <TasksView />
      </div>
      <div v-else-if="app.activeNav === 'saves'" class="h-full overflow-y-auto p-5 sm:p-6">
        <SavesView />
      </div>
      <div v-else-if="app.activeNav === 'settings'" class="h-full overflow-y-auto p-5 sm:p-6">
        <SettingsView />
      </div>
    </main>

    <!-- 底部 28px 常驻极细状态栏 -->
    <footer
      class="kt-bar kt-text-sec flex h-7 shrink-0 items-center justify-between gap-4 border-t px-3.5 text-[11.5px]"
    >
      <div class="flex items-center gap-2">
        <span
          class="inline-block h-2 w-2 rounded-full"
          :class="app.backendReady ? 'bg-[var(--emerald)]' : 'bg-[var(--rose)]'"
        />
        <span>{{ app.backendReady ? `后端已连接 (v${app.appVersion})` : '后端已离线' }}</span>
        <button
          v-if="!app.backendReady"
          type="button"
          class="rounded border border-[var(--rose)]/35 px-1.5 py-0.5 text-[10.5px] text-[var(--rose)] hover:bg-[var(--rose)]/10"
          @click="app.connect()"
        >
          重连
        </button>
        <button
          v-if="app.updateInfo?.has_update"
          type="button"
          class="rounded bg-[var(--emerald)]/15 px-1.5 py-0.5 font-mono text-[10.5px] text-[var(--emerald)] hover:bg-[var(--emerald)]/25"
          @click="app.openSettingsTab('general')"
        >
          发现新版本 v{{ app.updateInfo.latest_version }}
        </button>
      </div>

      <div
        v-if="app.runningGames.length > 0"
        class="truncate font-mono tabular-nums text-[var(--emerald)]"
      >
        正在运行：{{ app.runningGames[0].name || app.runningGames[0].project_id }}
        ({{ formatElapsed(app.runningGames[0].elapsed_sec || 0) }})
      </div>

      <div class="flex items-center gap-3">
        <button
          v-if="app.runningTask"
          type="button"
          class="flex items-center gap-1.5 font-mono tabular-nums text-[var(--accent)] hover:underline"
          @click="app.navigate('tasks')"
        >
          <span class="inline-block h-1.5 w-1.5 rounded-full bg-[var(--accent)]" />
          <span>{{ getTaskDisplayTitle(app.runningTask) }} {{ getTaskPercent(app.runningTask) }}%</span>
        </button>
        <div v-else class="kt-text-muted font-mono tabular-nums">
          已入库 {{ app.projects.length }} 款游戏
        </div>
      </div>
    </footer>

    <CommandPaletteModal v-if="app.showCommandPalette" @close="app.showCommandPalette = false" />
    <LibraryStatsModal v-if="app.showGlobalStatsModal" @close="app.showGlobalStatsModal = false" />
    <ToastHost />
  </div>
</template>
