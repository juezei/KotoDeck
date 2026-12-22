<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { FolderSearch, Loader2, X } from 'lucide-vue-next'
import { browsePath, scanGamesRoot, type ScannedGameItem } from '@/api/projects'
import { batchOpenProjects, type BatchOpenItem } from '@/api/libraryOrg'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const emit = defineEmits<{ close: [] }>()

function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))

const app = useAppStore()
const toast = useToastStore()

const rootDir = ref('')
const scanning = ref(false)
const importing = ref(false)
const foundGames = ref<ScannedGameItem[]>([])
const selectedDirs = ref<Set<string>>(new Set())
const autoGroupVersions = ref(true)
const bingCoverFallback = ref(true)

const selectableCount = computed(() => selectedDirs.value.size)

function isAlreadyInstalled(g: ScannedGameItem): boolean {
  if (g.status === 'installed') return true
  if (g.status === 'upgrade_candidate' || g.status === 'new') return false
  return Boolean(g.matched)
}

async function pickFolder() {
  try {
    const res = await browsePath('folder')
    if (res.path) {
      rootDir.value = res.path
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开目录选择框失败')
  }
}

async function runScan() {
  if (!rootDir.value.trim()) {
    toast.info('请先选择或输入游戏存放根目录')
    return
  }
  scanning.value = true
  try {
    const res = await scanGamesRoot(rootDir.value.trim(), 5)
    foundGames.value = res.games || []
    const next = new Set<string>()
    for (const g of foundGames.value) {
      if (!isAlreadyInstalled(g)) next.add(g.game_dir)
    }
    selectedDirs.value = next
    if (foundGames.value.length === 0) {
      toast.info('未在该目录下扫描到受支持的游戏')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '扫盘失败')
  } finally {
    scanning.value = false
  }
}

function toggleSelect(dir: string) {
  const next = new Set(selectedDirs.value)
  if (next.has(dir)) next.delete(dir)
  else next.add(dir)
  selectedDirs.value = next
}

async function importSelected() {
  if (selectedDirs.value.size === 0) return
  importing.value = true
  app.setBatchImporting(true)
  try {
    const items: BatchOpenItem[] = []
    for (const dir of selectedDirs.value) {
      const item = foundGames.value.find((g) => g.game_dir === dir)
      if (autoGroupVersions.value && item?.status === 'upgrade_candidate' && item.matched_project_id) {
        items.push({
          game_dir: dir,
          engine: item.engine,
          attach_to_project_id: item.matched_project_id,
        })
      } else {
        items.push({
          game_dir: dir,
          engine: item?.engine,
          force_new: !autoGroupVersions.value,
        })
      }
    }
    const res = await batchOpenProjects({
      items,
      auto_group_versions: autoGroupVersions.value,
    })
    if (Array.isArray(res.projects)) {
      app.setProjects(res.projects)
    }
    const bingFallbackIds = bingCoverFallback.value
      ? (res.touched_ids ?? (res.projects || []).map((p) => p.id))
      : []
    const newCount = res.imported || 0
    const mergedCount = res.merged || 0
    const skippedCount = (res.skipped || 0) + (res.failed || 0)
    const failSuffix = skippedCount > 0 ? `（${skippedCount} 项跳过）` : ''
    if (mergedCount > 0) {
      toast.success(`已入库 ${newCount} 款新游戏，归并 ${mergedCount} 个同作品版本${failSuffix}，正在后台分批补全中文名与封面...`)
    } else {
      toast.success(`已成功入库 ${newCount} 款游戏${failSuffix}，正在后台分批补全中文名与封面...`)
    }
    app.setBatchImporting(false)
    await app.refreshProjects({ bingFallbackIds, preserveOrder: true })
    emit('close')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量入库失败')
  } finally {
    app.setBatchImporting(false)
    importing.value = false
  }
}
</script>

<template>
  <div
    class="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
    @click.self="emit('close')"
  >
    <div class="kt-surface kt-border flex max-h-[80vh] w-full max-w-2xl flex-col rounded-xl border shadow-lg">
      <div class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <FolderSearch class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">批量扫盘入库</h3>
        </div>
        <button
          type="button"
          class="kt-text-muted hover:text-[var(--text-primary)]"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="space-y-4 overflow-y-auto p-5">
        <div class="flex gap-2">
          <input
            v-model="rootDir"
            type="text"
            placeholder="输入或选择存放游戏的根目录，例如 D:\Games"
            class="kt-border min-w-0 flex-1 rounded-lg border bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-[var(--accent)]"
          />
          <button
            type="button"
            class="kt-border rounded-lg border px-3 py-1.5 text-sm hover:bg-[var(--bg-hover)]"
            @click="pickFolder"
          >
            浏览目录
          </button>
          <button
            type="button"
            :disabled="scanning"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium disabled:opacity-50"
            @click="runScan"
          >
            <Loader2 v-if="scanning" class="h-4 w-4 animate-spin" />
            <span>{{ scanning ? '扫描中' : '开始扫描' }}</span>
          </button>
        </div>

        <div v-if="foundGames.length > 0" class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="kt-text-sec text-xs">
              共发现 {{ foundGames.length }} 款游戏，已勾选 {{ selectableCount }} 款待入库：
            </p>
            <div class="flex flex-wrap items-center gap-4">
              <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1.5 text-xs">
                <input
                  v-model="autoGroupVersions"
                  type="checkbox"
                  class="kt-border h-3.5 w-3.5 rounded accent-[var(--accent)]"
                />
                <span>自动归并同作品的不同版本（共享词库）</span>
              </label>
              <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1.5 text-xs">
                <input
                  v-model="bingCoverFallback"
                  type="checkbox"
                  class="kt-border h-3.5 w-3.5 rounded accent-[var(--accent)]"
                />
                <span>权威库未命中时用 Bing 搜图兜底封面</span>
              </label>
            </div>
          </div>
          <div class="kt-border divide-y divide-[var(--border-subtle)] rounded-lg border">
            <label
              v-for="g in foundGames"
              :key="g.game_dir"
              class="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-[var(--bg-hover)]"
            >
              <input
                type="checkbox"
                :checked="selectedDirs.has(g.game_dir)"
                class="kt-border h-4 w-4 rounded accent-[var(--accent)]"
                @change="toggleSelect(g.game_dir)"
              />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="truncate font-medium">{{ g.name }}</span>
                  <span class="kt-elevated kt-text-sec rounded px-1.5 py-0.5 font-mono text-[11px]">
                    {{ g.engine_display || g.engine }}
                  </span>
                  <span
                    v-if="isAlreadyInstalled(g)"
                    class="rounded bg-[var(--emerald)]/15 px-1.5 py-0.5 text-[11px] text-[var(--emerald)]"
                  >
                    已入库
                  </span>
                  <span
                    v-else-if="g.status === 'upgrade_candidate'"
                    class="rounded bg-[var(--amber)]/15 px-1.5 py-0.5 text-[11px] text-[var(--amber)]"
                  >
                    同作品新版本 → {{ g.matched_project_name || g.matched_project_id }}
                  </span>
                </div>
                <p class="kt-text-muted truncate font-mono text-xs">{{ g.game_dir }}</p>
              </div>
            </label>
          </div>
        </div>
      </div>

      <div class="kt-border flex items-center justify-end gap-2 border-t px-5 py-3">
        <button
          type="button"
          class="kt-border rounded-lg border px-3.5 py-1.5 text-sm hover:bg-[var(--bg-hover)]"
          @click="emit('close')"
        >
          关闭
        </button>
        <button
          type="button"
          :disabled="importing || selectableCount === 0"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-medium disabled:opacity-50"
          @click="importSelected"
        >
          <Loader2 v-if="importing" class="h-4 w-4 animate-spin" />
          <span>入库选中 ({{ selectableCount }})</span>
        </button>
      </div>
    </div>
  </div>
</template>
