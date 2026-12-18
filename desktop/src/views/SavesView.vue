<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  Archive,
  Cloud,
  FolderOpen,
  Gamepad2,
  Loader2,
  Plus,
  RotateCcw,
  Save,
  Settings,
  Trash2,
} from 'lucide-vue-next'
import { fetchSaveTimeline, type SaveTimelineGroup } from '@/api/libraryOrg'
import { browsePath, getProjectDisplayTitle } from '@/api/projects'
import SaveTimelineList from '@/components/SaveTimelineList.vue'
import {
  createSaveBackup,
  deleteSaveBackup,
  fetchProjectSaveDirs,
  fetchSaves,
  openSavesVault,
  previewSaveRestore,
  restoreSaveBackup,
  syncSavesCloud,
  updateProjectSaveDir,
  type SaveBackupItem,
} from '@/api/system'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const app = useAppStore()
const toast = useToastStore()

const selectedPid = ref<string>('')
const allBackups = ref<SaveBackupItem[]>([])
const vaultDir = ref('')
const saveDirInput = ref('')
const noteInput = ref('')
const restoreMode = ref<'merge' | 'replace'>('merge')
const viewMode = ref<'list' | 'timeline'>('list')
const timelineGroups = ref<SaveTimelineGroup[]>([])
const loadingTimeline = ref(false)
const loading = ref(false)
const backingUp = ref(false)
const syncing = ref(false)
const savingDir = ref(false)

const backupCountByProject = computed(() => {
  const map: Record<string, number> = {}
  for (const b of allBackups.value) {
    map[b.project_id] = (map[b.project_id] || 0) + 1
  }
  return map
})

const currentBackups = computed(() =>
  selectedPid.value
    ? allBackups.value.filter((b) => b.project_id === selectedPid.value)
    : allBackups.value
)

function formatSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '--'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

async function loadAllBackups() {
  loading.value = true
  try {
    const res = await fetchSaves()
    vaultDir.value = res.vault_dir || ''
    allBackups.value = res.backups || []
    if (!selectedPid.value && app.projects.length > 0) {
      selectedPid.value = app.projects[0].id
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载存档快照失败')
  } finally {
    loading.value = false
  }
}

async function loadTimeline() {
  loadingTimeline.value = true
  try {
    const res = await fetchSaveTimeline(selectedPid.value)
    timelineGroups.value = res.groups || []
  } catch {
    timelineGroups.value = []
  } finally {
    loadingTimeline.value = false
  }
}

async function loadSaveDir() {
  if (!selectedPid.value) {
    saveDirInput.value = ''
    return
  }
  try {
    const info = await fetchProjectSaveDirs(selectedPid.value)
    saveDirInput.value = info.custom || info.primary || ''
  } catch {
    saveDirInput.value = ''
  }
}

async function handlePickSaveDir() {
  try {
    const res = await browsePath('folder')
    if (res.path) saveDirInput.value = res.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择目录失败')
  }
}

async function handleSaveDirUpdate() {
  if (!selectedPid.value) return
  savingDir.value = true
  try {
    await updateProjectSaveDir(selectedPid.value, saveDirInput.value.trim())
    toast.success('已更新该游戏的存档目录')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存目录失败')
  } finally {
    savingDir.value = false
  }
}

async function handleBackup() {
  if (!selectedPid.value) {
    toast.info('请先在左侧选择一款游戏')
    return
  }
  backingUp.value = true
  try {
    await createSaveBackup(selectedPid.value, noteInput.value.trim(), saveDirInput.value.trim())
    noteInput.value = ''
    toast.success('存档快照备份完成')
    await loadAllBackups()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '备份失败')
  } finally {
    backingUp.value = false
  }
}

async function handleRestore(snap: SaveBackupItem) {
  const mode = restoreMode.value
  try {
    const { preview } = await previewSaveRestore(snap.id, snap.project_id, mode, saveDirInput.value.trim())
    if (mode === 'replace' && !preview.preview_token) {
      toast.error('后端不支持存档预览校验，请更新后端后再完整替换。')
      return
    }
    const lines = [
      `快照：${snap.note || snap.id}`,
      `目标目录：${preview.target_dir}`,
      `模式：${mode === 'replace' ? '完整替换（删除快照外文件）' : '合并还原（默认，保留其余现有文件）'}`,
      `预计新增 ${preview.will_add.length} 个、覆盖 ${preview.will_overwrite.length} 个文件`,
    ]
    if (mode === 'replace' && preview.will_delete.length > 0) {
      const sample = preview.will_delete.slice(0, 6).join('\n  - ')
      const extra = preview.will_delete.length > 6 ? `\n  ...等共 ${preview.will_delete.length} 个文件` : ''
      lines.push(`将删除以下现有文件：\n  - ${sample}${extra}`)
    }
    lines.push('（还原前会先在临时目录解压验证，并为当前存档创建安全备份；中途失败自动回滚）')

    const ok = await toast.confirm({
      title: mode === 'replace' ? '确认完整替换存档' : '确认合并还原存档',
      message: lines.join('\n'),
      confirmText: mode === 'replace' ? '备份并替换' : '确认还原',
      danger: mode === 'replace' && preview.will_delete.length > 0,
    })
    if (!ok) return

    const res = await restoreSaveBackup(snap.id, snap.project_id, {
      mode,
      confirm_replace: mode === 'replace',
      preview_token: preview.preview_token,
      target_dir: saveDirInput.value.trim(),
      safety_backup: true,
    })
    restoreMode.value = 'merge'
    const sb = String(res.result?.safety_backup || '')
    toast.success(sb ? `存档还原成功（已保留安全备份：${sb}）` : '存档已成功还原')
    await loadAllBackups()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '还原失败')
  }
}

async function handleDelete(snap: SaveBackupItem) {
  const ok = await toast.confirm({
    title: '删除存档快照',
    message: `确定永久删除快照「${snap.note || snap.id}」吗？`,
    confirmText: '确认删除',
    danger: true,
  })
  if (!ok) return
  try {
    await deleteSaveBackup(snap.id)
    toast.success('已删除快照')
    await loadAllBackups()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  }
}

async function handleCloudSync() {
  syncing.value = true
  try {
    await syncSavesCloud(selectedPid.value, 'both')
    toast.success('WebDAV 云端双向同步完成')
    await loadAllBackups()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '云端同步失败，请先在「设置 → 通用与更新」配置 WebDAV')
  } finally {
    syncing.value = false
  }
}

async function handleOpenVault() {
  try {
    await openSavesVault()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开存档库目录失败')
  }
}

watch(selectedPid, () => {
  void loadSaveDir()
  if (viewMode.value === 'timeline') void loadTimeline()
})
watch(viewMode, (v) => {
  if (v === 'timeline') void loadTimeline()
})
onMounted(async () => {
  await loadAllBackups()
  await loadSaveDir()
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-lg font-semibold">存档中心</h1>
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-700 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleOpenVault"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开备份库</span>
        </button>
        <button
          type="button"
          :disabled="syncing"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-700 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleCloudSync"
        >
          <Loader2 v-if="syncing" class="h-3.5 w-3.5 animate-spin" />
          <Cloud v-else class="h-3.5 w-3.5 text-indigo-500" />
          <span>WebDAV 同步</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-700 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="app.openSettingsTab('general')"
        >
          <Settings class="h-3.5 w-3.5 text-indigo-500" />
          <span>云存档设置</span>
        </button>
      </div>
    </div>

    <!-- 左右分栏 -->
    <div class="grid grid-cols-1 gap-5 lg:grid-cols-[240px_1fr]">
      <!-- 左栏：已入库游戏列表 -->
      <aside class="max-h-[620px] divide-y divide-zinc-200 overflow-y-auto rounded-xl border border-zinc-200 bg-white dark:divide-white/10 dark:border-white/10 dark:bg-zinc-900">
        <div v-if="app.projects.length === 0" class="p-6 text-center text-xs text-zinc-400">
          暂无已入库游戏
        </div>
        <button
          v-for="p in app.projects"
          :key="p.id"
          type="button"
          class="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs transition-colors"
          :class="
            selectedPid === p.id
              ? 'bg-indigo-500/12 font-medium text-indigo-600 dark:text-indigo-400'
              : 'hover:bg-zinc-50 dark:hover:bg-white/5'
          "
          @click="selectedPid = p.id"
        >
          <div class="flex min-w-0 items-center gap-2">
            <Gamepad2 class="h-3.5 w-3.5 shrink-0 opacity-60" />
            <span class="truncate">{{ getProjectDisplayTitle(p) }}</span>
          </div>
          <span class="shrink-0 rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-zinc-500 dark:bg-white/10 dark:text-zinc-400">
            {{ backupCountByProject[p.id] || 0 }}
          </span>
        </button>
      </aside>

      <!-- 右栏：存档目录探测 + 备份操作 + 快照列表 -->
      <div class="space-y-4">
        <div class="space-y-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs text-zinc-500">存档目录：</span>
            <input
              v-model="saveDirInput"
              type="text"
              placeholder="自动探测或手动指定游戏存档路径"
              class="min-w-[200px] flex-1 rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <button
              type="button"
              class="rounded-lg border border-zinc-200 px-2.5 py-1 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
              @click="handlePickSaveDir"
            >
              浏览
            </button>
            <button
              type="button"
              :disabled="savingDir || !selectedPid"
              class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
              @click="handleSaveDirUpdate"
            >
              <Save class="h-3.5 w-3.5" />
              <span>保存路径</span>
            </button>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <input
              v-model="noteInput"
              type="text"
              placeholder="可选：填写本次备份备注（如：通关前 / 第3章分支）"
              class="min-w-[220px] flex-1 rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <button
              type="button"
              :disabled="backingUp || !selectedPid"
              class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              @click="handleBackup"
            >
              <Loader2 v-if="backingUp" class="h-3.5 w-3.5 animate-spin" />
              <Plus v-else class="h-3.5 w-3.5" />
              <span>立即备份</span>
            </button>
          </div>
        </div>

        <!-- 本地快照表格 / 时间线 -->
        <div class="overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 bg-zinc-50/70 px-4 py-2 text-xs dark:border-white/10 dark:bg-zinc-900/50">
            <div class="flex items-center gap-1 rounded-md border border-zinc-200 bg-white p-0.5 dark:border-white/10 dark:bg-zinc-950">
              <button
                type="button"
                class="rounded px-2 py-0.5 text-[11px]"
                :class="viewMode === 'list' ? 'bg-indigo-600 font-medium text-white' : 'text-zinc-500'"
                @click="viewMode = 'list'"
              >
                快照列表
              </button>
              <button
                type="button"
                class="rounded px-2 py-0.5 text-[11px]"
                :class="viewMode === 'timeline' ? 'bg-indigo-600 font-medium text-white' : 'text-zinc-500'"
                @click="viewMode = 'timeline'"
              >
                存档时间线
              </button>
            </div>
            <div class="flex items-center gap-2">
              <span class="text-zinc-500">还原模式：</span>
              <select
                v-model="restoreMode"
                aria-label="存档还原模式"
                class="rounded-md border border-zinc-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
              >
                <option value="merge">合并还原（默认，保留未覆盖文件）</option>
                <option value="replace">完整替换（先预览将删除文件）</option>
              </select>
            </div>
          </div>

          <SaveTimelineList
            v-if="viewMode === 'timeline'"
            :groups="timelineGroups"
            :loading="loadingTimeline"
            @restore="handleRestore"
            @delete="handleDelete"
          />

          <template v-else>
          <div class="grid grid-cols-[150px_1fr_90px_130px] border-b border-zinc-200 bg-zinc-50 px-4 py-2 text-xs font-medium text-zinc-500 dark:border-white/10 dark:bg-zinc-900/80 dark:text-zinc-400">
            <span>备份时间</span>
            <span>备注</span>
            <span>大小</span>
            <span class="text-right">操作</span>
          </div>

          <div v-if="loading" class="flex items-center justify-center py-12 text-xs text-zinc-500">
            <Loader2 class="mr-2 h-4 w-4 animate-spin" />
            <span>加载存档快照...</span>
          </div>

          <div v-else-if="currentBackups.length === 0" class="flex flex-col items-center justify-center py-12 text-center text-xs text-zinc-400">
            <Archive class="h-8 w-8 opacity-50" :stroke-width="1.5" />
            <p class="mt-2">当前游戏还没有本地存档快照</p>
          </div>

          <div v-else class="divide-y divide-zinc-200 dark:divide-white/10">
            <div
              v-for="snap in currentBackups"
              :key="snap.id"
              class="grid grid-cols-[150px_1fr_90px_130px] items-center gap-2 px-4 py-2.5 text-xs"
            >
              <span class="truncate font-mono tabular-nums text-zinc-500">
                {{ snap.created_at || snap.id }}
              </span>
              <span class="truncate text-zinc-800 dark:text-zinc-200">
                {{ snap.note || (snap.auto ? '自动备份' : '手动备份') }}
              </span>
              <span class="font-mono tabular-nums text-zinc-500">
                {{ formatSize(snap.size_bytes) }}
              </span>
              <div class="flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  class="inline-flex items-center gap-1 rounded-md border border-zinc-200 px-2 py-1 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
                  @click="handleRestore(snap)"
                >
                  <RotateCcw class="h-3 w-3" />
                  <span>还原</span>
                </button>
                <button
                  type="button"
                  class="rounded-md p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
                  title="删除快照"
                  @click="handleDelete(snap)"
                >
                  <Trash2 class="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>
