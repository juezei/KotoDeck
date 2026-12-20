<script setup lang="ts">
import { computed, ref } from 'vue'
import { FolderSearch, Loader2, X } from 'lucide-vue-next'
import { browsePath, openProject, scanGamesRoot, type ScannedGameItem } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const toast = useToastStore()

const rootDir = ref('')
const scanning = ref(false)
const importing = ref(false)
const foundGames = ref<ScannedGameItem[]>([])
const selectedDirs = ref<Set<string>>(new Set())
const autoGroupVersions = ref(true)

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
  let newCount = 0
  let mergedCount = 0
  try {
    for (const dir of selectedDirs.value) {
      const item = foundGames.value.find((g) => g.game_dir === dir)
      if (autoGroupVersions.value && item?.status === 'upgrade_candidate' && item.matched_project_id) {
        const res = await openProject({
          game_dir: dir,
          engine: item.engine,
          attach_to_project_id: item.matched_project_id,
        })
        if (res.project) {
          app.upsertProject(res.project)
          mergedCount += 1
        }
        continue
      }

      const res = await openProject({
        game_dir: dir,
        engine: item?.engine,
        force_new: !autoGroupVersions.value,
        auto_scrape: true,
      })
      if (autoGroupVersions.value && res.need_confirm && res.matched_project) {
        const merged = await openProject({
          game_dir: dir,
          engine: item?.engine,
          attach_to_project_id: res.matched_project.id,
        })
        if (merged.project) {
          app.upsertProject(merged.project)
          mergedCount += 1
        }
      } else if (res.project) {
        app.upsertProject(res.project)
        newCount += 1
      }
    }
    if (mergedCount > 0) {
      toast.success(`已入库 ${newCount} 款新游戏，归并 ${mergedCount} 个同作品版本`)
    } else {
      toast.success(`已成功入库 ${newCount} 款游戏`)
    }
    app.setBatchImporting(false)
    await app.refreshProjects()
    window.setTimeout(() => { void app.refreshProjects(); app.bumpCoverRev() }, 4000)
    window.setTimeout(() => { void app.refreshProjects(); app.bumpCoverRev() }, 10000)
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
    <div class="flex max-h-[80vh] w-full max-w-2xl flex-col rounded-xl border border-zinc-200 bg-white shadow-lg dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex items-center gap-2">
          <FolderSearch class="h-4 w-4 text-indigo-500" />
          <h3 class="text-sm font-semibold">批量扫盘入库</h3>
        </div>
        <button
          type="button"
          class="text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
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
            class="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
          />
          <button
            type="button"
            class="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="pickFolder"
          >
            浏览目录
          </button>
          <button
            type="button"
            :disabled="scanning"
            class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="runScan"
          >
            <Loader2 v-if="scanning" class="h-4 w-4 animate-spin" />
            <span>{{ scanning ? '扫描中' : '开始扫描' }}</span>
          </button>
        </div>

        <div v-if="foundGames.length > 0" class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="text-xs text-zinc-500 dark:text-zinc-400">
              共发现 {{ foundGames.length }} 款游戏，已勾选 {{ selectableCount }} 款待入库：
            </p>
            <label class="inline-flex cursor-pointer items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-300">
              <input
                v-model="autoGroupVersions"
                type="checkbox"
                class="h-3.5 w-3.5 rounded border-zinc-300 accent-indigo-600"
              />
              <span>自动归并同作品的不同版本（共享词库）</span>
            </label>
          </div>
          <div class="divide-y divide-zinc-200 rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
            <label
              v-for="g in foundGames"
              :key="g.game_dir"
              class="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-zinc-50 dark:hover:bg-white/5"
            >
              <input
                type="checkbox"
                :checked="selectedDirs.has(g.game_dir)"
                class="h-4 w-4 rounded border-zinc-300 accent-indigo-600"
                @change="toggleSelect(g.game_dir)"
              />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="truncate font-medium">{{ g.name }}</span>
                  <span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300">
                    {{ g.engine_display || g.engine }}
                  </span>
                  <span
                    v-if="isAlreadyInstalled(g)"
                    class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] text-emerald-600 dark:text-emerald-400"
                  >
                    已入库
                  </span>
                  <span
                    v-else-if="g.status === 'upgrade_candidate'"
                    class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] text-amber-600 dark:text-amber-400"
                  >
                    同作品新版本 → {{ g.matched_project_name || g.matched_project_id }}
                  </span>
                </div>
                <p class="truncate font-mono text-xs text-zinc-500">{{ g.game_dir }}</p>
              </div>
            </label>
          </div>
        </div>
      </div>

      <div class="flex items-center justify-end gap-2 border-t border-zinc-200 px-5 py-3 dark:border-white/10">
        <button
          type="button"
          class="rounded-lg border border-zinc-200 px-3.5 py-1.5 text-sm hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="emit('close')"
        >
          关闭
        </button>
        <button
          type="button"
          :disabled="importing || selectableCount === 0"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="importSelected"
        >
          <Loader2 v-if="importing" class="h-4 w-4 animate-spin" />
          <span>入库选中 ({{ selectableCount }})</span>
        </button>
      </div>
    </div>
  </div>
</template>
