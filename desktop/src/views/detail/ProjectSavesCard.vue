<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Archive, Cloud, FolderOpen, HardDrive, Loader2, Save, Settings } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { openProjectDirectory, openProjectSaveDir } from '@/api/libraryOrg'
import { browsePath } from '@/api/projects'
import {
  createSaveBackup,
  fetchProjectSaveDirs,
  fetchSaves,
  updateProjectSaveDir,
  type SaveBackupItem,
  type SaveDirCandidateItem,
} from '@/api/system'
import SaveDeleteActions from '@/components/SaveDeleteActions.vue'
import SaveSyncFeedback from '@/components/SaveSyncFeedback.vue'
import { formatBackupTime, useSaveCloud } from '@/components/saveSnapshots'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const loading = ref(false)
const busy = ref<'backup' | 'save_dir' | 'open_save' | 'open_game' | ''>('')
const saveDirInput = ref('')
const candidates = ref<SaveDirCandidateItem[]>([])
const snapshots = ref<SaveBackupItem[]>([])
const hasSnapshots = computed(() => snapshots.value.length > 0)
const { configured, settingsHint, syncing, deleting, syncResult, cloudError, sync, removeBackup } =
  useSaveCloud(() => props.project.id, loadSnapshots)
const pending = computed(() => Boolean(busy.value) || syncing.value || deleting.value || loading.value)

function formatSize(bytes?: number): string {
  const n = Number(bytes || 0)
  if (n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}

const matchedCandidate = computed(() => {
  const cur = saveDirInput.value.trim().toLowerCase()
  if (!cur) return null
  return candidates.value.find((c) => c.path.toLowerCase() === cur) || null
})

const activeCandidate = computed(() => matchedCandidate.value || candidates.value[0] || null)

const hasBackupableSaves = computed(() => {
  if (!saveDirInput.value.trim()) return false
  if (!matchedCandidate.value) return true
  return Boolean(matchedCandidate.value.exists) && Number(matchedCandidate.value.file_count || 0) > 0
})

const backupDisabledTip = computed(() => {
  if (!saveDirInput.value.trim()) return '请先探测或手动指定存档目录'
  if (matchedCandidate.value && !matchedCandidate.value.exists) {
    return '尚未生成存档目录，请先进入游戏保存一次后再备份'
  }
  if (matchedCandidate.value && Number(matchedCandidate.value.file_count || 0) <= 0) {
    return '存档目录为空，尚无可备份的存档文件'
  }
  return ''
})

async function loadSaveDirs() {
  const projectId = props.project.id
  loading.value = true
  try {
    const [res] = await Promise.all([fetchProjectSaveDirs(projectId), loadSnapshots()])
    if (props.project.id !== projectId) return
    const normalized: SaveDirCandidateItem[] = (res.candidates || []).map((c) =>
      typeof c === 'string' ? { path: c, label: c, exists: true } : c
    )
    candidates.value = normalized
    saveDirInput.value = res.primary || normalized[0]?.path || ''
  } catch {
    if (props.project.id === projectId) candidates.value = []
  } finally {
    if (props.project.id === projectId) loading.value = false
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
  const projectId = props.project.id
  busy.value = 'backup'
  try {
    const res = await createSaveBackup(projectId, '详情页手动备份', saveDirInput.value.trim())
    if (props.project.id === projectId) snapshots.value.unshift(res.backup)
    toast.success(`存档已备份（共 ${res.backup.file_count ?? 0} 个文件）`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '备份存档失败（请确认已产生游戏存档）')
  } finally {
    busy.value = ''
  }
}

async function loadSnapshots() {
  const projectId = props.project.id
  try {
    const { backups } = await fetchSaves(projectId)
    if (projectId === props.project.id) snapshots.value = backups || []
  } catch (err) {
    if (projectId !== props.project.id) return
    snapshots.value = []
    toast.error(err instanceof Error ? err.message : '加载存档快照失败')
  }
}

watch(() => props.project.id, () => {
  candidates.value = []
  saveDirInput.value = ''
  snapshots.value = []
  void loadSaveDirs()
})
onMounted(() => void loadSaveDirs())
</script>

<template>
  <section class="kt-surface kt-border space-y-3.5 rounded-xl border p-5 md:col-span-2">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="flex items-center gap-2 text-sm font-semibold">
          <HardDrive class="h-4 w-4 text-[var(--accent)]" />
          <span>游戏目录、存档位置自动探测与 WebDAV 云存档</span>
        </h3>
        <p class="kt-text-sec mt-0.5 font-mono text-xs break-all">
          游戏路径：{{ project.game_dir }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="pending"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleOpenGameFolder"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开游戏目录</span>
        </button>
        <button
          type="button"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          @click="app.navigate('saves')"
        >
          <Archive class="h-3.5 w-3.5 text-[var(--accent)]" />
          <span>存档历史与恢复</span>
        </button>
      </div>
    </div>

    <!-- 自动探测到的存档路径 -->
    <div class="kt-elevated kt-border space-y-2.5 rounded-xl border p-3.5 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-medium">探测到的存档位置</span>
          <span v-if="loading" class="kt-text-muted inline-flex items-center gap-1">
            <Loader2 class="h-3 w-3 animate-spin" />
            <span>探测中...</span>
          </span>
          <span
            v-else-if="activeCandidate?.exists && (activeCandidate.file_count || 0) > 0"
            class="rounded bg-[var(--emerald)]/15 px-2 py-0.5 font-mono text-[11px] text-[var(--emerald)]"
          >
            已定位 · {{ activeCandidate.file_count }} 个文件 ({{ formatSize(activeCandidate.size) }})
          </span>
          <span
            v-else-if="activeCandidate?.exists"
            class="rounded bg-[var(--amber)]/15 px-2 py-0.5 text-[11px] text-[var(--amber)]"
          >
            目录已存在（尚无存档文件）
          </span>
          <span
            v-else
            class="kt-surface kt-border kt-text-muted rounded border px-2 py-0.5 text-[11px]"
          >
            尚未生成存档（进游戏保存一次后自动创建）
          </span>
        </div>

        <select
          v-if="candidates.length > 1"
          :value="saveDirInput"
          class="kt-surface kt-border max-w-xs rounded border px-2 py-0.5 text-[11px] outline-none"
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
          class="kt-surface kt-border min-w-[200px] flex-1 rounded-lg border px-3 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]"
          @keydown.enter.prevent="handleSaveCustomDir"
        />
        <button
          type="button"
          class="kt-surface kt-border rounded-lg border px-2.5 py-1.5 hover:bg-[var(--bg-hover)]"
          @click="handlePickCustomSaveDir"
        >
          手动指定目录
        </button>
        <button
          type="button"
          :disabled="pending || !saveDirInput.trim()"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--accent)]/40 bg-[var(--accent)]/10 px-3 py-1.5 font-medium text-[var(--accent)] hover:bg-[var(--accent)]/18 disabled:opacity-40"
          @click="handleOpenSaveFolder"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开存档文件夹</span>
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          :disabled="pending || !hasBackupableSaves"
          :title="backupDisabledTip || undefined"
          class="kt-play-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium disabled:cursor-not-allowed disabled:opacity-50"
          @click="handleBackupNow"
        >
          <Loader2 v-if="busy === 'backup'" class="h-3.5 w-3.5 animate-spin" />
          <Save v-else class="h-3.5 w-3.5" />
          <span>立即备份存档</span>
        </button>

        <button
          type="button"
          :disabled="pending || !hasSnapshots"
          :title="hasSnapshots ? undefined : '请先备份本游戏存档，或到存档中心下载云端快照'"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium disabled:opacity-50"
          @click="sync"
        >
          <Loader2 v-if="syncing" class="h-3.5 w-3.5 animate-spin" />
          <Cloud v-else class="h-3.5 w-3.5" />
          <span>WebDAV 云同步</span>
        </button>

        <button
          type="button"
          class="kt-surface kt-border kt-text-sec inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)]"
          @click="app.openSettingsTab('general')"
        >
          <Settings class="h-3.5 w-3.5 text-[var(--accent)]" />
          <span>WebDAV 云存档设置</span>
        </button>
      </div>
      <p v-if="settingsHint" class="kt-text-sec">{{ settingsHint }}</p>
      <SaveSyncFeedback :result="syncResult" :error="cloudError" />
      <details v-if="hasSnapshots" class="kt-border border-t pt-2">
        <summary class="cursor-pointer">管理本地快照（{{ snapshots.length }}）</summary>
        <div class="max-h-60 divide-y divide-[var(--border-subtle)] overflow-auto">
          <div v-for="snap in snapshots" :key="snap.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
            <div class="min-w-0 flex-1">
              <p class="truncate">{{ formatBackupTime(snap.created_at) }} · {{ snap.note || (snap.auto ? '自动备份' : '手动备份') }}</p>
              <p class="kt-text-sec truncate font-mono" :title="snap.id">{{ snap.id }}</p>
            </div>
            <div class="flex flex-wrap gap-1">
              <SaveDeleteActions :configured="configured" :disabled="pending" @delete="both => removeBackup(snap, both)" />
            </div>
          </div>
        </div>
      </details>
    </div>
  </section>
</template>
