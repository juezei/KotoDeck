<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Cloud, FolderOpen, Gamepad2, Loader2, Plus, Save, Settings } from 'lucide-vue-next'
import { fetchSaveTimeline, type SaveTimelineGroup } from '@/api/libraryOrg'
import { browsePath, getProjectDisplayTitle } from '@/api/projects'
import SaveSnapshotsPanel from '@/components/SaveSnapshotsPanel.vue'
import SaveSyncFeedback from '@/components/SaveSyncFeedback.vue'
import { useSaveCloud } from '@/components/saveSnapshots'
import {
  createSaveBackup,
  fetchProjectSaveDirs,
  fetchSaves,
  openSavesVault,
  previewSaveRestore,
  restoreSaveBackup,
  updateProjectSaveDir,
  type SaveBackupItem,
  type SaveDirCandidateItem,
} from '@/api/system'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const app = useAppStore()
const toast = useToastStore()

const selectedPid = ref<string>('')
const allBackups = ref<SaveBackupItem[]>([])
const saveDirInput = ref('')
const saveCandidates = ref<SaveDirCandidateItem[]>([])
const noteInput = ref('')
const restoreMode = ref<'merge' | 'replace'>('merge')
const viewMode = ref<'list' | 'timeline' | 'cloud'>('list')
const timelineGroups = ref<SaveTimelineGroup[]>([])
const loadingTimeline = ref(false)
const loading = ref(false)
const backingUp = ref(false)
const savingDir = ref(false)
const restoring = ref(false)
const { configured, settingsHint, syncing, deleting, syncResult, cloudError, sync, removeBackup, removeRemote } =
  useSaveCloud(() => selectedPid.value, loadAllBackups)
const busy = computed(() => syncing.value || deleting.value || restoring.value || backingUp.value || loading.value)

const backupCountByProject = computed(() => {
  const map: Record<string, number> = {}
  for (const b of allBackups.value) {
    map[b.project_id] = (map[b.project_id] || 0) + 1
  }
  return map
})

const currentBackups = computed(() =>
  allBackups.value.filter(b => !selectedPid.value || b.project_id === selectedPid.value)
)

function pathKey(path: string) {
  return path.trim().replaceAll('\\', '/').replace(/\/+$/, '').toLowerCase()
}

const matchedSaveCandidate = computed(() => {
  const cur = pathKey(saveDirInput.value)
  return cur ? saveCandidates.value.find((c) => pathKey(c.path) === cur) || null : null
})

function isGameRoot(path: string) {
  const key = pathKey(path)
  const game = app.projects.find(p => p.id === selectedPid.value)
  return Boolean(key && game && (pathKey(game.game_dir || '') === key ||
    game.installations?.some(i => pathKey(i.game_dir) === key)))
}

const rootSaveScope = computed(() => matchedSaveCandidate.value?.files_only || isGameRoot(saveDirInput.value))
watch(rootSaveScope, root => {
  if (root) restoreMode.value = 'merge'
})

const canBackupCurrent = computed(() => {
  if (!selectedPid.value || !saveDirInput.value.trim()) return false
  if (!matchedSaveCandidate.value) return true
  return Boolean(matchedSaveCandidate.value.exists) && Number(matchedSaveCandidate.value.file_count || 0) > 0
})

async function loadAllBackups() {
  loading.value = true
  try {
    const res = await fetchSaves()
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

let timelineRequest = 0
async function loadTimeline() {
  const request = ++timelineRequest
  loadingTimeline.value = true
  timelineGroups.value = []
  try {
    const res = await fetchSaveTimeline(selectedPid.value)
    if (request === timelineRequest) timelineGroups.value = res.groups || []
  } catch (err) {
    if (request === timelineRequest) toast.error(err instanceof Error ? err.message : '加载时间线失败')
  } finally {
    if (request === timelineRequest) loadingTimeline.value = false
  }
}

async function loadSaveDir() {
  const pid = selectedPid.value
  saveDirInput.value = ''
  saveCandidates.value = []
  if (!pid) return
  try {
    const info = await fetchProjectSaveDirs(pid)
    if (pid !== selectedPid.value) return
    saveCandidates.value = (info.candidates || []).map((c) =>
      typeof c === 'string' ? { path: c, label: c, exists: true } : c
    )
    saveDirInput.value = info.custom || info.primary || ''
  } catch {
    if (pid === selectedPid.value) toast.error('读取存档目录失败，请手动指定目录')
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
  if (!selectedPid.value) return toast.info('请先在左侧选择一款游戏')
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
  const pid = selectedPid.value
  if (restoring.value || (pid && snap.project_id !== pid)) return
  const mode = restoreMode.value
  const target = saveDirInput.value.trim()
  restoring.value = true
  try {
    const { preview } = await previewSaveRestore(snap.id, snap.project_id, mode, target)
    if (pid !== selectedPid.value || target !== saveDirInput.value.trim()) return
    const root = rootSaveScope.value || preview.files_only || isGameRoot(preview.target_dir)
    if (root && mode === 'replace') {
      toast.error('游戏根目录仅允许合并还原，请选择独立存档目录后再完整替换。')
      return
    }
    if (root && (!preview.files_only || !preview.root_patterns?.length)) {
      toast.error('后端未确认根目录存档范围，请更新后端后重新预览。')
      return
    }
    if (mode === 'replace' && !preview.preview_token) {
      toast.error('后端不支持存档预览校验，请更新后端后再完整替换。')
      return
    }
    const lines = [
      `快照：${snap.note || snap.id}`,
      `目标目录：${preview.target_dir}`,
      preview.files_only
        ? '仅处理游戏根目录顶层的 ' + preview.root_patterns?.join('、') + '，保留其他文件和子目录。'
        : '范围：存档目录及全部子目录',
      `模式：${mode === 'replace' ? '完整替换（仅删除范围内的快照外文件）' : '合并还原（默认，保留其余现有文件）'}`,
      `预计新增 ${preview.will_add.length} 个、覆盖 ${preview.will_overwrite.length} 个文件`,
    ]
    if (mode === 'replace' && preview.will_delete.length > 0) {
      const sample = preview.will_delete.slice(0, 6).join('\n  - ')
      const extra = preview.will_delete.length > 6 ? `\n  ...等共 ${preview.will_delete.length} 个文件` : ''
      lines.push(`将删除以下现有文件：\n  - ${sample}${extra}`)
    }
    lines.push('还原前将验证快照并备份已有存档，中途失败会自动回滚。')

    const ok = await toast.confirm({
      title: mode === 'replace' ? '确认完整替换存档' : '确认合并还原存档',
      message: lines.join('\n'),
      confirmText: mode === 'replace' ? '备份并替换' : '确认还原',
      danger: mode === 'replace' && preview.will_delete.length > 0,
    })
    if (!ok || pid !== selectedPid.value || target !== saveDirInput.value.trim()) return

    const res = await restoreSaveBackup(snap.id, snap.project_id, {
      mode,
      confirm_replace: mode === 'replace',
      preview_token: preview.preview_token,
      target_dir: preview.target_dir,
      safety_backup: true,
    })
    restoreMode.value = 'merge'
    const sb = String(res.result?.safety_backup || '')
    toast.success(sb ? `存档还原成功（已保留安全备份：${sb}）` : '存档已成功还原')
    await loadAllBackups()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '还原失败')
  } finally {
    restoring.value = false
  }
}

async function handleOpenVault() {
  try {
    await openSavesVault()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开存档库目录失败')
  }
}

watch(selectedPid, loadSaveDir)
watch([selectedPid, viewMode, allBackups], () => {
  if (viewMode.value === 'timeline') void loadTimeline()
})
onMounted(loadAllBackups)
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-lg font-semibold">存档中心</h1>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="kt-elevated kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs"
          @click="handleOpenVault"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>打开备份库</span>
        </button>
        <button
          type="button"
          :disabled="busy || !configured"
          :title="settingsHint || undefined"
          class="kt-elevated kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs disabled:opacity-50"
          @click="sync"
        >
          <Loader2 v-if="syncing" class="h-3.5 w-3.5 animate-spin" />
          <Cloud v-else class="h-3.5 w-3.5 text-[var(--accent)]" />
          <span>WebDAV 同步</span>
        </button>
        <button
          type="button"
          class="kt-elevated kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs"
          @click="app.openSettingsTab('general')"
        >
          <Settings class="h-3.5 w-3.5 text-[var(--accent)]" />
          <span>云存档设置</span>
        </button>
      </div>
    </div>

    <!-- 左右分栏 -->
    <div class="grid grid-cols-1 gap-5 lg:grid-cols-[240px_1fr]">
      <!-- 左栏：已入库游戏列表 -->
      <aside class="kt-surface kt-border max-h-[620px] divide-y divide-[var(--border-subtle)] overflow-y-auto rounded-xl border">
        <div v-if="app.projects.length === 0" class="kt-text-muted p-6 text-center text-xs">
          暂无已入库游戏
        </div>
        <button
          v-for="p in app.projects"
          :key="p.id"
          type="button"
          class="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs transition-colors"
          :class="
            selectedPid === p.id
              ? 'bg-[var(--accent)]/14 font-medium text-[var(--accent)]'
              : 'hover:bg-[var(--bg-hover)]'
          "
          :disabled="syncing || deleting || restoring"
          @click="selectedPid = p.id"
        >
          <div class="flex min-w-0 items-center gap-2">
            <Gamepad2 class="h-3.5 w-3.5 shrink-0 opacity-60" />
            <span class="truncate">{{ getProjectDisplayTitle(p) }}</span>
          </div>
          <span class="kt-elevated shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums kt-text-sec">
            {{ backupCountByProject[p.id] || 0 }}
          </span>
        </button>
      </aside>

      <!-- 右栏：存档目录探测 + 备份操作 + 快照面板 -->
      <div class="min-w-0 space-y-4">
        <div class="kt-surface kt-border space-y-3 rounded-xl border p-4">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs text-zinc-500">存档目录：</span>
            <input
              v-model="saveDirInput"
              type="text"
              placeholder="自动探测或手动指定游戏存档路径"
              class="kt-elevated kt-border min-w-[200px] flex-1 rounded-lg border px-2.5 py-1 font-mono text-xs outline-none focus:border-[var(--accent)]"
            />
            <button
              type="button"
              class="kt-border rounded-lg border px-2.5 py-1 text-xs hover:bg-[var(--bg-hover)]"
              @click="handlePickSaveDir"
            >
              浏览
            </button>
            <button
              type="button"
              :disabled="savingDir || !selectedPid"
              class="kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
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
              class="kt-elevated kt-border min-w-[220px] flex-1 rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
            />
            <button
              type="button"
              :disabled="busy || !canBackupCurrent"
              :title="canBackupCurrent ? undefined : '尚未检测到可备份的存档文件，请先进入游戏保存一次或手动指定目录'"
              class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50"
              @click="handleBackup"
            >
              <Loader2 v-if="backingUp" class="h-3.5 w-3.5 animate-spin" />
              <Plus v-else class="h-3.5 w-3.5" />
              <span>立即备份</span>
            </button>
          </div>
        </div>

        <p v-if="settingsHint" class="kt-text-sec text-xs">{{ settingsHint }}</p>
        <SaveSyncFeedback :result="syncResult" :error="cloudError" />
        <SaveSnapshotsPanel
          :project-id="selectedPid"
          :configured="configured"
          v-model:view-mode="viewMode"
          v-model:restore-mode="restoreMode"
          :backups="currentBackups"
          :loading="busy"
          :timeline-groups="timelineGroups"
          :loading-timeline="loadingTimeline || busy"
          :root-save-scope="rootSaveScope"
          @restore="handleRestore"
          @delete="removeBackup"
          @delete-cloud="removeRemote"
        />
      </div>
    </div>
  </div>
</template>
