<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import {
  Archive,
  BarChart3,
  Eye,
  Gamepad2,
  ListTodo,
  LogOut,
  Palette,
  ScanText,
  Search,
  Settings,
} from 'lucide-vue-next'
import { isTauriRuntime, quitDesktopApp, toggleOverlayWindow } from '@/api/overlay'
import { useAppStore } from '@/stores/app'
import { matchesProjectSearch } from '@/utils/projectSearch'
import { getProjectDisplayTitle } from '@/api/projects'

const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const query = ref('')
const activeIdx = ref(0)
const inputEl = ref<HTMLInputElement | null>(null)

interface CmdItem {
  id: string
  label: string
  meta: string
  searchText?: string
  icon: typeof Gamepad2
  run: () => void
}

const commands = computed<CmdItem[]>(() => {
  const rawQ = query.value.trim()
  const q = rawQ.toLowerCase()
  const gameItems: CmdItem[] = app.projects
    .filter((p) => !rawQ || matchesProjectSearch(p, rawQ))
    .map((p) => ({
      id: `proj:${p.id}`,
      label: `打开作品：${getProjectDisplayTitle(p)}`,
      meta: [p.rj_code, p.engine].filter(Boolean).join(' · ') || p.name,
      icon: Gamepad2,
      run: () => app.openWorkbench(p.id, 'overview'),
    }))

  const actionItems: CmdItem[] = [
    {
      id: 'nav:library',
      label: '跳转：游戏库首页',
      meta: '主导航',
      icon: Gamepad2,
      run: () => {
        app.navigate('library')
        app.backToLibrary()
      },
    },
    {
      id: 'nav:saves',
      label: '跳转：存档中心与云同步',
      meta: '主导航',
      icon: Archive,
      run: () => app.navigate('saves'),
    },
    {
      id: 'nav:tasks',
      label: '跳转：任务中心与续传队列',
      meta: '主导航',
      icon: ListTodo,
      run: () => app.navigate('tasks'),
    },
    {
      id: 'nav:settings',
      label: '跳转：全局设置',
      meta: '主导航',
      icon: Settings,
      run: () => app.navigate('settings'),
    },
    {
      id: 'act:stats',
      label: '动作：打开游玩统计与活跃热力图',
      meta: '统计弹窗',
      icon: BarChart3,
      run: () => {
        app.showGlobalStatsModal = true
      },
    },
    {
      id: 'act:overlay',
      label: '动作：唤起 / 隐藏局内连续 OCR 伴随窗',
      meta: 'Alt + Q',
      icon: ScanText,
      run: () => {
        void toggleOverlayWindow()
      },
    },
    {
      id: 'act:privacy',
      label: app.privacyMode ? '动作：关闭封面隐私模糊' : '动作：开启封面隐私防窥模糊',
      meta: 'Ctrl + Shift + H',
      icon: Eye,
      run: () => app.togglePrivacyMode(),
    },
    {
      id: 'theme:obsidian',
      label: '主题：深曜石 Obsidian（默认暗色工作台）',
      meta: '外观主题',
      icon: Palette,
      run: () => app.setThemePreset('obsidian'),
    },
    {
      id: 'theme:warm-ink',
      label: '主题：暖墨炭 Warm Ink（低蓝光长文护眼校对）',
      meta: '外观主题',
      icon: Palette,
      run: () => app.setThemePreset('warm-ink'),
    },
    {
      id: 'theme:paper',
      label: '主题：暖纸白 Paper（浅色编目图录）',
      meta: '外观主题',
      icon: Palette,
      run: () => app.setThemePreset('paper'),
    },
    ...(isTauriRuntime()
      ? [
          {
            id: 'act:quit',
            label: '动作：彻底退出 KotoDeck（关闭后台服务与托盘）',
            meta: '退出应用',
            searchText: 'quit exit close',
            icon: LogOut,
            run: () => {
              void quitDesktopApp()
            },
          },
        ]
      : []),
  ]
  const matchedActions = actionItems.filter((x) => `${x.label} ${x.meta} ${x.searchText || ''}`.toLowerCase().includes(q))
  return [...gameItems, ...matchedActions].slice(0, 24)
})

watch(query, () => {
  activeIdx.value = 0
})

function executeItem(item?: CmdItem) {
  if (!item) return
  emit('close')
  item.run()
}

function handleKeydown(e: KeyboardEvent) {
  const len = commands.value.length
  if (e.key === 'Escape') {
    e.preventDefault()
    emit('close')
  } else if (e.key === 'ArrowDown' && len > 0) {
    e.preventDefault()
    activeIdx.value = (activeIdx.value + 1) % len
  } else if (e.key === 'ArrowUp' && len > 0) {
    e.preventDefault()
    activeIdx.value = (activeIdx.value - 1 + len) % len
  } else if (e.key === 'Enter' && len > 0) {
    e.preventDefault()
    executeItem(commands.value[activeIdx.value])
  }
}

onMounted(() => {
  nextTick(() => inputEl.value?.focus())
})
</script>

<template>
  <div
    class="fixed inset-0 z-50 flex items-start justify-center bg-black/65 px-4 pt-[11vh]"
    @click.self="emit('close')"
    @keydown="handleKeydown"
  >
    <div
      role="dialog"
      aria-modal="true"
      aria-label="全局命令面板"
      class="kt-surface kt-border-strong w-full max-w-xl overflow-hidden rounded-xl border shadow-2xl"
    >
      <div class="kt-border flex items-center gap-2.5 border-b px-4 py-3">
        <Search class="kt-text-muted h-4 w-4 shrink-0" :stroke-width="1.75" />
        <input
          ref="inputEl"
          v-model="query"
          type="text"
          placeholder="搜索已入库游戏、跳转模块或切换主题..."
          class="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-[var(--text-muted)]"
        />
        <kbd class="kt-elevated kt-border kt-text-muted rounded border px-1.5 py-0.5 font-mono text-[11px]">
          Esc
        </kbd>
      </div>

      <div class="max-h-80 overflow-y-auto p-1.5">
        <div v-if="commands.length === 0" class="kt-text-muted py-8 text-center text-xs">
          没有匹配的已入库游戏或命令
        </div>
        <button
          v-for="(item, idx) in commands"
          :key="item.id"
          type="button"
          class="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs transition-colors"
          :class="
            idx === activeIdx
              ? 'bg-[var(--bg-elevated)] text-[var(--text-primary)]'
              : 'kt-text-sec hover:bg-[var(--bg-hover)]'
          "
          @mouseenter="activeIdx = idx"
          @click="executeItem(item)"
        >
          <component :is="item.icon" class="h-4 w-4 shrink-0 text-[var(--accent)]" :stroke-width="1.75" />
          <span class="min-w-0 flex-1 truncate font-medium">{{ item.label }}</span>
          <span class="kt-text-muted shrink-0 font-mono text-[11px]">{{ item.meta }}</span>
        </button>
      </div>
    </div>
  </div>
</template>
