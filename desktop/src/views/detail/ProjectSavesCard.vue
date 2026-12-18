<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Archive, Cloud, FolderOpen, HardDrive, Loader2, Save, Settings } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { openProjectDirectory, openProjectSaveDir } from '@/api/libraryOrg'
import { browsePath } from '@/api/projects'
import {
  createSaveBackup,
  fetchProjectSaveDirs,
  syncSavesCloud,
  updateProjectSaveDir,
  type SaveDirCandidateItem,
} from '@/api/system'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const loading = ref(false)
const busy = ref<'backup' | 'cloud' | 'save_dir' | 'open_save' | 'open_game' | ''>('')
const saveDirInput = ref('')
const candidates = ref<SaveDirCandidateItem[]>([])

function formatSize(bytes?: number): string {
  const n = Number(bytes || 0)
  if (n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}

const activeCandidate = computed(() =>
  candidates.value.find((c) => c.path.toLowerCase() === saveDirInput.value.trim().toLowerCase()) || candidates.value[0] || null
)

async function loadSaveDirs() {
  loading.value = true
  try {
    const res = await fetchProjectSaveDirs(props.project.id)
    const normalized: SaveDirCandidateItem[] = (res.candidates || []).map((c) =>
      typeof c === 'string' ? { path: c, label: c, exists: true } : c
    )
    candidates.value = normalized
    saveDirInput.value = res.primary || normalized[0]?.path || ''
  } catch {
    candidates.value = []
  } finally {
    loading.value = false
  }
}

async function handleOpenSaveFolder() {
  busy.value = 'open_save'
  try {
    const res = await openProjectSaveDir(props.project.id, saveDirInput.value.trim())
    if (!res.result.exact) {
      toast.info(`存档文件夹尚未生成，已为你打开上级目录：${res.result.opened}`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开存档目录失败')
  } finally {
    busy.value = ''
  }
}

async function handleOpenGameFolder() {
  busy.value = 'open_game'
  try {
    await openProjectDirectory(props.project.id)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开游戏目录失败')
  } finally {
    busy.value = ''
  }
}

async function handlePickCustomSaveDir() {
  try {
    const picked = await browsePath('folder')
    if (!picked.path) return
    saveDirInput.value = picked.path
    await handleSaveCustomDir()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择存档目录失败')
  }
}

async function handleSaveCustomDir() {
  busy.value = 'save_dir'
  try {
    await updateProjectSaveDir(props.project.id, saveDirInput.value.trim())
    await loadSaveDirs()
    toast.success('已更新本游戏存档目录位置')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存存档路径失败')
  } finally {
    busy.value = ''
  }
}

async function handleBackupNow() {
  busy.value = 'backup'
  try {
    const res = await createSaveBackup(props.project.id, '详情页手动备份', saveDirInput.value.trim())
    toast.success(`存档已备份（共 ${res.backup.file_count ?? 0} 个文件）`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '备份存档失败（请确认已产生游戏存档）')
  } finally {
    busy.value = ''
  }
}

async function handleCloudSync() {
  busy.value = 'cloud'
  try {
    await syncSavesCloud(props.project.id, 'both')
    toast.success('本游戏存档已与 WebDAV 云端双向同步')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : 'WebDAV 同步失败，请点击「云存档设置」检查配置')
  } finally {
    busy.value = ''
  }
}

watch(() => props.project.id, () => void loadSaveDirs())
onMounted(() => void loadSaveDirs())
</script>

<template>
  <section class="space-y-3.5 rounded-xl border border-zinc-200 bg-white p-5 md:col-span-2 dark:border-white/10 dark:bg-zinc-900">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="flex items-center gap-2 text-sm font-semibold">
          <HardDrive class="h-4 w-4 text-indigo-500" />
          <span>游戏目录、存档位置自动探测与 WebDAV 云存档</span>
        </h3>
        <p class="mt-0.5 font-mono text-xs break-all text-zinc-500 dark:text-zinc-400">
          游戏路径：{{ project.game_dir }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="Boolean(busy)"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleOpenGameFolder"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开游戏目录</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="app.navigate('saves')"
        >
          <Archive class="h-3.5 w-3.5 text-indigo-500" />
          <span>存档历史与恢复</span>
        </button>
      </div>
    </div>

    <!-- 自动探测到的存档路径 -->
    <div class="space-y-2.5 rounded-xl border border-zinc-200 bg-zinc-50 p-3.5 text-xs dark:border-white/10 dark:bg-zinc-950">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-medium text-zinc-700 dark:text-zinc-200">探测到的存档位置</span>
          <span v-if="loading" class="inline-flex items-center gap-1 text-zinc-400">
            <Loader2 class="h-3 w-3 animate-spin" />
            <span>探测中...</span>
          </span>
          <span
            v-else-if="activeCandidate?.exists && (activeCandidate.file_count || 0) > 0"
            class="rounded bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] text-emerald-600 dark:text-emerald-400"
          >
            已定位 · {{ activeCandidate.file_count }} 个文件 ({{ formatSize(activeCandidate.size) }})
          </span>
          <span
            v-else-if="activeCandidate?.exists"
            class="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-600 dark:text-amber-400"
          >
            目录已存在（尚无存档文件）
          </span>
          <span
            v-else
            class="rounded bg-zinc-200 px-2 py-0.5 text-[11px] text-zinc-500 dark:bg-white/10 dark:text-zinc-400"
          >
            尚未生成存档（进游戏保存一次后自动创建）
          </span>
        </div>

        <select
          v-if="candidates.length > 1"
          :value="saveDirInput"
          class="max-w-xs rounded border border-zinc-200 bg-white px-2 py-0.5 text-[11px] outline-none dark:border-white/10 dark:bg-zinc-900"
          @change="(e) => { saveDirInput = (e.target as HTMLSelectElement).value }"
        >
          <option v-for="c in candidates" :key="c.path" :value="c.path">
            {{ c.label || c.path }} ({{ c.file_count || 0 }}个文件)
          </option>
        </select>
      </div>

      <div class="flex flex-wrap gap-2">
        <input
          v-model="saveDirInput"
          type="text"
          placeholder="自动探测或手动填写本游戏存档文件夹路径..."
          class="min-w-[200px] flex-1 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
          @keydown.enter.prevent="handleSaveCustomDir"
        />
        <button
          type="button"
          class="rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900 dark:hover:bg-white/5"
          @click="handlePickCustomSaveDir"
        >
          手动指定目录
        </button>
        <button
          type="button"
          :disabled="Boolean(busy) || !saveDirInput.trim()"
          class="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3 py-1.5 font-medium text-indigo-600 hover:bg-indigo-500/15 disabled:opacity-40 dark:text-indigo-300"
          @click="handleOpenSaveFolder"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开存档文件夹</span>
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          :disabled="Boolean(busy) || !saveDirInput.trim()"
          class="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          @click="handleBackupNow"
        >
          <Loader2 v-if="busy === 'backup'" class="h-3.5 w-3.5 animate-spin" />
          <Save v-else class="h-3.5 w-3.5" />
          <span>立即备份存档</span>
        </button>

        <button
          type="button"
          :disabled="Boolean(busy)"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="handleCloudSync"
        >
          <Loader2 v-if="busy === 'cloud'" class="h-3.5 w-3.5 animate-spin" />
          <Cloud v-else class="h-3.5 w-3.5" />
          <span>WebDAV 云同步</span>
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-zinc-700 hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="app.openSettingsTab('general')"
        >
          <Settings class="h-3.5 w-3.5 text-indigo-500" />
          <span>WebDAV 云存档设置</span>
        </button>
      </div>
    </div>
  </section>
</template>
