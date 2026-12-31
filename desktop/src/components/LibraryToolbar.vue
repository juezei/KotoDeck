<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import {
  BarChart3,
  CheckSquare,
  Compass,
  ChevronDown,
  Filter,
  FolderKanban,
  FolderSearch,
  GitMerge,
  Globe,
  Languages,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-vue-next'
import type { SmartCollectionItem } from '@/api/libraryOrg'
import { PLAY_STATUS_LIST, type PlayStatusKey } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'

export type StatusFilterKey = 'all' | PlayStatusKey | 'favorite'
export type MountFilterKey = 'all' | 'mounted' | 'official' | 'unmounted'

defineProps<{
  searchQuery: string
  selectedEngine: string
  selectedStatus: StatusFilterKey
  selectedMount: MountFilterKey
  activeCollection: SmartCollectionItem | null
  smartCollections: SmartCollectionItem[]
  activeFilterCount: number
  portraitMode: boolean
  batchMode: boolean
  addingGame: boolean
  translatingZh: boolean
  visibleCount: number
  sortOrder: 'recent' | 'name' | 'coverage' | 'created'
}>()

const emit = defineEmits<{
  'update:searchQuery': [val: string]
  'update:selectedEngine': [val: string]
  'update:selectedStatus': [val: StatusFilterKey]
  'update:selectedMount': [val: MountFilterKey]
  'update:activeCollection': [val: SmartCollectionItem | null]
  'update:portraitMode': [val: boolean]
  'update:sortOrder': [val: 'recent' | 'name' | 'coverage' | 'created']
  toggleBatch: []
  resetFilters: []
  reloadCollections: []
  addSingle: []
  openScan: []
  openGuide: []
  openBatchScrape: []
  openStats: []
  openTrash: []
  openChineseMigration: []
  openWorkGroup: []
  refreshTitles: []
}>()

const app = useAppStore()
const openPop = ref<'col' | 'filter' | 'more' | null>(null)

const engineFilters = [
  { key: 'all', label: '全部' },
  { key: 'renpy', label: "Ren'Py" },
  { key: 'rpgmaker', label: 'RPGM' },
  { key: 'rpgmaker_rgss', label: 'RGSS' },
  { key: 'unity', label: 'Unity' },
  { key: 'tyrano', label: 'Tyrano' },
  { key: 'godot', label: 'Godot' },
  { key: 'wolf', label: 'Wolf' },
  { key: 'kirikiri', label: '吉里吉里' },
  { key: 'nscripter', label: 'NScripter' },
  { key: 'generic', label: '通用' },
]

const statusFilters: { key: StatusFilterKey; label: string }[] = [
  { key: 'all', label: '全部' },
  ...PLAY_STATUS_LIST.map((x) => ({ key: x.key as StatusFilterKey, label: x.label })),
  { key: 'favorite', label: '收藏' },
]

const mountFilters: { key: MountFilterKey; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'mounted', label: '已挂载' },
  { key: 'official', label: '已核验官中' },
  { key: 'unmounted', label: '未挂载' },
]

function closePops() {
  openPop.value = null
}

function toggleColPop() {
  openPop.value = openPop.value === 'col' ? null : 'col'
  if (openPop.value === 'col') emit('reloadCollections')
}

onMounted(() => window.addEventListener('click', closePops))
onBeforeUnmount(() => window.removeEventListener('click', closePops))
</script>

<template>
  <div class="kt-border flex shrink-0 flex-wrap items-center gap-2 border-b px-5 py-2.5">
    <div class="relative max-w-xs min-w-[200px] flex-1">
      <Search
        class="kt-text-muted pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2"
      />
      <input
        :value="searchQuery"
        type="text"
        placeholder="搜索中文名 / 原名 / RJ号 / 路径..."
        class="kt-elevated kt-border h-8 w-full rounded-lg border pr-3 pl-8 text-xs outline-none focus:border-[var(--accent)]"
        @input="emit('update:searchQuery', ($event.target as HTMLInputElement).value)"
      />
    </div>

    <!-- 智能合集下拉 Popover -->
    <div class="relative" @click.stop>
      <button
        type="button"
        class="kt-elevated kt-border hover:kt-border-strong inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition-colors"
        @click="toggleColPop"
      >
        <FolderKanban class="h-3.5 w-3.5 text-[var(--accent)]" />
        <span class="max-w-[120px] truncate">{{ activeCollection?.name || '全部合集' }}</span>
        <ChevronDown class="kt-text-muted h-3.5 w-3.5" />
      </button>

      <div
        v-if="openPop === 'col'"
        class="kt-surface kt-border-strong absolute top-9.5 left-0 z-40 w-56 rounded-xl border p-1.5 shadow-2xl"
      >
        <button
          type="button"
          class="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          :class="!activeCollection ? 'font-semibold text-[var(--accent)]' : 'kt-text-sec'"
          @click="emit('update:activeCollection', null); openPop = null"
        >
          <span>全部游戏</span>
          <span class="font-mono text-[11px]">{{ app.projects.length }}</span>
        </button>
        <button
          v-for="col in smartCollections.filter((c) => c.id !== 'builtin:all')"
          :key="col.id"
          type="button"
          class="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          :class="
            activeCollection?.id === col.id ? 'font-semibold text-[var(--accent)]' : 'kt-text-sec'
          "
          @click="emit('update:activeCollection', col); openPop = null"
        >
          <span class="truncate">{{ col.name }}</span>
          <span class="font-mono text-[11px]">{{ col.count }}</span>
        </button>
      </div>
    </div>

    <!-- 筛选 Popover（收拢引擎、游玩状态、挂载状态、画幅比例） -->
    <div class="relative" @click.stop>
      <button
        type="button"
        class="kt-elevated kt-border hover:kt-border-strong inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition-colors"
        @click="openPop = openPop === 'filter' ? null : 'filter'"
      >
        <Filter class="h-3.5 w-3.5" />
        <span>筛选</span>
        <span
          v-if="activeFilterCount > 0"
          class="rounded-full bg-[var(--accent)] px-1.5 py-0.2 font-mono text-[10px] font-semibold text-[var(--accent-fg)]"
        >
          {{ activeFilterCount }}
        </span>
      </button>

      <div
        v-if="openPop === 'filter'"
        class="kt-surface kt-border-strong absolute top-9.5 left-0 z-40 w-76 space-y-3 rounded-xl border p-3 shadow-2xl"
      >
        <div>
          <div class="kt-text-muted mb-1.5 text-[11px] font-medium">游戏引擎</div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="f in engineFilters"
              :key="f.key"
              type="button"
              class="rounded-md border px-2 py-1 text-[11px] transition-colors"
              :class="
                selectedEngine === f.key
                  ? 'border-[var(--accent)] bg-[var(--accent)]/15 font-medium text-[var(--accent)]'
                  : 'kt-elevated kt-border kt-text-sec'
              "
              @click="emit('update:selectedEngine', f.key)"
            >
              {{ f.label }}
            </button>
          </div>
        </div>

        <div>
          <div class="kt-text-muted mb-1.5 text-[11px] font-medium">游玩状态</div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="s in statusFilters"
              :key="s.key"
              type="button"
              class="rounded-md border px-2 py-1 text-[11px] transition-colors"
              :class="
                selectedStatus === s.key
                  ? 'border-[var(--accent)] bg-[var(--accent)]/15 font-medium text-[var(--accent)]'
                  : 'kt-elevated kt-border kt-text-sec'
              "
              @click="emit('update:selectedStatus', s.key)"
            >
              {{ s.label }}
            </button>
          </div>
        </div>

        <div>
          <div class="kt-text-muted mb-1.5 text-[11px] font-medium">汉化挂载状态</div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="m in mountFilters"
              :key="m.key"
              type="button"
              class="rounded-md border px-2 py-1 text-[11px] transition-colors"
              :class="
                selectedMount === m.key
                  ? 'border-[var(--accent)] bg-[var(--accent)]/15 font-medium text-[var(--accent)]'
                  : 'kt-elevated kt-border kt-text-sec'
              "
              @click="emit('update:selectedMount', m.key)"
            >
              {{ m.label }}
            </button>
          </div>
        </div>

        <div class="kt-border flex items-center justify-between border-t pt-2.5 text-xs">
          <span class="kt-text-sec">封面画幅比例</span>
          <button
            type="button"
            class="kt-elevated kt-border rounded-md border px-2.5 py-1 font-mono text-[11px]"
            @click="emit('update:portraitMode', !portraitMode)"
          >
            {{ portraitMode ? '3:4 竖版' : '16:10 横版' }}
          </button>
        </div>

        <div v-if="activeFilterCount > 0" class="flex justify-end">
          <button
            type="button"
            class="text-[11px] text-[var(--accent)] hover:underline"
            @click="emit('resetFilters')"
          >
            重置全部筛选
          </button>
        </div>
      </div>
    </div>

    <!-- 右侧高频入库与更多操作 -->
    <div class="ml-auto flex items-center gap-2">
      <button
        type="button"
        :disabled="app.loadingProjects"
        title="刷新游戏库"
        class="kt-elevated kt-border hover:kt-border-strong grid h-8 w-8 place-items-center rounded-lg border disabled:opacity-50"
        @click="app.refreshProjects()"
      >
        <RefreshCw class="h-3.5 w-3.5" :class="{ 'animate-spin': app.loadingProjects }" />
      </button>

      <button
        type="button"
        :disabled="addingGame || !app.backendReady"
        class="kt-elevated kt-border hover:kt-border-strong inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium disabled:opacity-50"
        @click="openPop = null; emit('addSingle')"
      >
        <Plus class="h-3.5 w-3.5" />
        <span>添加游戏</span>
      </button>

      <button
        type="button"
        :disabled="!app.backendReady"
        class="kt-accent-btn inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-xs font-semibold disabled:opacity-50"
        @click="openPop = null; emit('openScan')"
      >
        <FolderSearch class="h-3.5 w-3.5" />
        <span>扫盘入库</span>
      </button>

      <div class="relative" @click.stop>
        <button
          type="button"
          aria-label="更多操作"
          class="kt-elevated kt-border hover:kt-border-strong grid h-8 w-8 place-items-center rounded-lg border"
          @click="openPop = openPop === 'more' ? null : 'more'"
        >
          <MoreHorizontal class="h-4 w-4" />
        </button>

        <div
          v-if="openPop === 'more'"
          class="kt-surface kt-border-strong absolute top-9.5 right-0 z-40 w-52 rounded-xl border p-1.5 shadow-2xl"
        >
          <div class="kt-border mb-1 border-b px-2.5 py-2">
            <label class="kt-text-muted mb-1 block text-[10px]">游戏排序</label>
            <select
              :value="sortOrder"
              aria-label="游戏排序方式"
              class="kt-elevated kt-border w-full rounded-md border px-2 py-1.5 text-xs"
              @change="emit('update:sortOrder', ($event.target as HTMLSelectElement).value as 'recent' | 'name' | 'coverage' | 'created')"
            >
              <option value="recent">最近游玩 / 更新</option>
              <option value="name">名称</option>
              <option value="coverage">翻译覆盖率</option>
              <option value="created">入库时间</option>
            </select>
          </div>
          <button
            type="button"
            :disabled="!app.backendReady || app.connecting"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
            @click="openPop = null; emit('openGuide')"
          >
            <Compass class="h-3.5 w-3.5 text-[var(--accent)]" />
            <span>首次成功向导</span>
          </button>
          <button
            type="button"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            @click="openPop = null; emit('toggleBatch')"
          >
            <CheckSquare class="h-3.5 w-3.5" />
            <span>{{ batchMode ? '退出批量整理模式' : '开启批量整理模式' }}</span>
          </button>
          <button
            type="button"
            :disabled="!app.backendReady || app.projects.length === 0"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
            @click="openPop = null; emit('openBatchScrape')"
          >
            <Globe class="h-3.5 w-3.5 text-[var(--emerald)]" />
            <span>批量刮削封面与资料</span>
          </button>
          <button
            type="button"
            :disabled="translatingZh || !app.backendReady || visibleCount === 0"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
            @click="openPop = null; emit('refreshTitles')"
          >
            <Languages class="h-3.5 w-3.5 text-[var(--accent)]" />
            <span>重新获取公认中文译名</span>
          </button>
          <button
            type="button"
            :disabled="!app.backendReady || !app.projects.length"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] disabled:opacity-45"
            @click="openPop = null; emit('openChineseMigration')"
          >
            <Languages class="h-3.5 w-3.5 text-[var(--accent)]" />
            <span>中文来源复核</span>
          </button>
          <button type="button" :disabled="!app.backendReady || !app.projects.length"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] disabled:opacity-45"
            @click="openPop = null; emit('openWorkGroup')">
            <GitMerge class="h-3.5 w-3.5" />
            <span>归并同作品卡片</span>
          </button>
          <button
            type="button"
            :disabled="!app.backendReady"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
            @click="openPop = null; emit('openStats')"
          >
            <BarChart3 class="h-3.5 w-3.5" />
            <span>游玩统计与热力图</span>
          </button>
          <button
            type="button"
            :disabled="!app.backendReady"
            class="kt-text-sec flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
            @click="openPop = null; emit('openTrash')"
          >
            <Trash2 class="h-3.5 w-3.5" />
            <span>回收站</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
