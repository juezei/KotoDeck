<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { FileUp, FolderOpen, Loader2 } from 'lucide-vue-next'
import ExistingActionFooter from '@/views/workbench/ExistingActionFooter.vue'
import { ApiError, getProjectTotalLines, type ProjectSummary } from '@/api/client'
import {
  applyDictImport,
  fetchDictSnapshots,
  previewDictImport,
  rollbackDictImport,
  type DictImportPreview,
  type DictPreviewCategory,
  type DictSnapshotSummary,
} from '@/api/dictImport'
import {
  browsePath,
  describeMountResponse,
  formatInstallLabel,
  getProjectCapabilities,
  getProjectDisplayTitle,
  launchMessage,
  launchProject,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import { reportLaunchFailure } from '@/api/launchHelper'
import { extractProject, type ExtractionOption } from '@/api/workbench'
import DictPreviewDetails from '@/views/workbench/DictPreviewDetails.vue'
import ExistingStatusBanner from '@/views/workbench/ExistingStatusBanner.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary; extractionOption?: ExtractionOption }>()
const emit = defineEmits<{ switchToAutonomous: []; extracting: [busy: boolean] }>()

const app = useAppStore()
const toast = useToastStore()

const filePath = ref('')
const reuseMtool = ref(true)
const importOptions = computed(() => ({
  mode: 'fill_blank' as const,
  ...(reuseMtool.value && { reuse_mtool: true }),
}))
const selectedCategory = ref<DictPreviewCategory | ''>('')
const preview = ref<DictImportPreview | null>(null)
const snapshots = ref<DictSnapshotSummary[]>([])
const lastSnapshotId = ref('')
const lastImportedCount = ref<number | null>(null)
const mountError = ref('')
const isDragging = ref(false)
const busyAction = ref<string | null>(null)

const caps = computed(() => getProjectCapabilities(props.project))
const isUnity = computed(() => props.project.engine === 'unity')

const activeVersionLabel = computed(() => {
  const insts = props.project.installations || []
  const active = insts.find((x) => x.id === props.project.active_installation_id) || insts[0]
  return active ? formatInstallLabel(active) : '默认版本'
})

const cacheSize = computed(() => Number(props.project.cache_size ?? props.project.translated ?? props.project.translated_lines ?? 0))
const isStored = computed(() => cacheSize.value > 0 || (lastImportedCount.value ?? 0) > 0)
const isMounted = computed(() => caps.value.canMount && Boolean(props.project.hook_installed))
const isDisplayVerified = computed(() => Boolean(props.project.display_verified))

const canApply = computed(() => {
  if (!preview.value || busyAction.value !== null) return false
  return preview.value.counts.will_apply > 0
})

const zeroMatchImport = computed(
  () => Boolean(preview.value && preview.value.counts.will_apply === 0 && !isStored.value)
)

async function refreshSnapshots() {
  try {
    const res = await fetchDictSnapshots(props.project.id)
    snapshots.value = res.snapshots || []
  } catch {
    snapshots.value = []
  }
}

async function pickDictFile() {
  try {
    const mod = await import('@tauri-apps/plugin-dialog')
    const picked = await mod.open({
      multiple: false,
      title: '选择已有翻译词典（MTool JSON / zlib）',
      filters: [{ name: '词典文件', extensions: ['json', 'zlib', 'mp3'] }],
    })
    if (typeof picked === 'string' && picked) {
      filePath.value = picked
      await runPreview()
      return
    }
    if (picked === null) return
  } catch {
    // 非 Tauri 环境回退到后端文件对话框
  }
  try {
    const res = await browsePath('file')
    if (res.path) {
      filePath.value = res.path
      await runPreview()
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择文件失败')
  }
}

function handleDrop(ev: DragEvent) {
  isDragging.value = false
  if (busyAction.value) return
  const f = ev.dataTransfer?.files?.[0] as (File & { path?: string }) | undefined
  const droppedPath = f?.path || ev.dataTransfer?.getData('text/plain')?.trim() || ''
  if (!droppedPath) {
    toast.info('当前环境未能读取拖入文件的本地路径，请点击「选择词典文件」')
    return
  }
  filePath.value = droppedPath
  void runPreview()
}

async function runPreview(cat: DictPreviewCategory | '' = selectedCategory.value) {
  const p = filePath.value.trim()
  if (!p || busyAction.value) return
  preview.value = null
  busyAction.value = cat === selectedCategory.value ? 'preview' : 'category'
  try {
    const res = await previewDictImport(props.project.id, {
      path: p,
      ...importOptions.value,
      category: cat,
      offset: 0,
      limit: 200,
    })
    preview.value = res.preview
    selectedCategory.value = cat
    mountError.value = ''
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '读取词典预览失败')
  } finally {
    busyAction.value = null
  }
}

async function handleExtractFirst() {
  if (busyAction.value) return
  busyAction.value = 'extract'
  emit('extracting', true)
  try {
    const res = await extractProject(props.project.id, props.extractionOption)
    if (res.project) app.upsertProject(res.project)
    if (res.project?.wolf_summary?.retained) {
      toast.info('已保留旧快照，请重新选择源语言并提取后再比对')
      return
    }
    if (res.result.skipped || !getProjectTotalLines(res.project)) {
      toast.info(getProjectCapabilities(res.project).extractionReason || String(res.result.reason || '未提取到可对照的原文'))
      return
    }
    toast.success(res.project.engine === 'wolf' ? '已提取可读文本，正在重新比对词典' : '已提取游戏原文，正在重新比对词典')
    busyAction.value = null
    await runPreview('')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '提取原文失败')
  } finally {
    emit('extracting', false)
    busyAction.value = null
  }
}

async function handleApply(autoMount: boolean) {
  if (busyAction.value || !preview.value) return
  if (preview.value.counts.will_apply === 0) {
    toast.info('本次比对没有可写入的匹配词条，未执行导入或挂载')
    return
  }
  busyAction.value = 'apply'
  mountError.value = ''
  try {
    const res = await applyDictImport(props.project.id, {
      path: preview.value.path,
      ...importOptions.value,
      preview_token: preview.value.preview_token,
      file_fingerprint: preview.value.file_fingerprint,
      project_fingerprint: preview.value.project_fingerprint,
      sync_names: true,
      create_snapshot: true,
      ...(!reuseMtool.value && { pack_only: true }),
    })
    if (res.project) app.upsertProject(res.project)
    preview.value = null
    lastImportedCount.value = res.result.imported
    if (res.result.snapshot_id) lastSnapshotId.value = res.result.snapshot_id

    if (res.result.imported === 0) {
      toast.info('导入结果为 0 条匹配，未触发挂载')
      return
    }

    if (!reuseMtool.value && res.project?.translation_mode !== 'pack_only') {
      toast.error('词典已入库，但未确认离线模式，已停止自动挂载。请检查后端版本。')
      return
    }

    await refreshSnapshots()
    toast.success(`已入库 ${res.result.imported} 条译文（已保存导入前快照）`)

    if (autoMount && caps.value.canMount) {
      await handleMount()
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 409 && err.data?.preview) {
      preview.value = err.data.preview as DictImportPreview
      toast.info('文件或项目状态在预览后已变化，已自动重新比对，请确认后再应用')
      return
    }
    toast.error(err instanceof Error ? err.message : '应用词典失败')
  } finally {
    busyAction.value = null
  }
}

async function handleMount() {
  if (!caps.value.canMount) {
    toast.info(caps.value.drawerNotice)
    return
  }
  if (!isStored.value) {
    toast.info('当前词库为空或零匹配，请先导入有效译文后再挂载')
    return
  }
  busyAction.value = 'mount'
  mountError.value = ''
  try {
    const res = await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const outcome = describeMountResponse(res, false, props.project.engine)
    if (outcome.kind === 'info') toast.info(outcome.message)
    else toast.success(outcome.message + '，可启动游戏验证显示效果')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '挂载失败'
    mountError.value = msg
    toast.error(`挂载失败：${msg}`)
  } finally {
    busyAction.value = null
  }
}

async function handleUnmount() {
  busyAction.value = 'unmount'
  mountError.value = ''
  try {
    const res = await unmountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const outcome = describeMountResponse(res, true, props.project.engine)
    if (outcome.kind === 'info') {
      toast.info(outcome.message)
      return
    }
    const metaRes = await updateProjectMeta(props.project.id, { display_verified: false })
    if (metaRes.project) app.upsertProject(metaRes.project)
    toast.success(outcome.message + '（译文仍保留在词库中，可随时再次挂载启用）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '卸载失败')
  } finally {
    busyAction.value = null
  }
}

async function handleLaunch() {
  busyAction.value = 'launch'
  try {
    const res = await launchProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    toast.success(launchMessage(res.result, `已启动：${getProjectDisplayTitle(props.project)}`))
    app.refreshStatus()
  } catch (err) {
    reportLaunchFailure(err, toast, app, '启动游戏失败')
  } finally {
    busyAction.value = null
  }
}

async function handleRollback(snapshotId?: string) {
  const sid = snapshotId || lastSnapshotId.value || snapshots.value[0]?.snapshot_id || ''
  if (!sid) {
    toast.info('当前没有可回滚的导入前快照')
    return
  }
  const snap = snapshots.value.find((s) => s.snapshot_id === sid) || snapshots.value[0]
  const snapLabel = snap?.label || sid
  const snapEntries = Number(snap?.entries_count ?? 0)
  const mountImpact = isMounted.value
    ? '• 当前处于已挂载状态：若回滚后词库为空将自动卸载补丁切回原版，否则自动刷新游戏目录挂载词典'
    : '• 当前未挂载：仅回滚本地项目词库，不改动游戏目录'
  const confirmed = await toast.confirm({
    title: '确认撤销词典导入',
    message:
      `目标快照：${snapLabel}（快照词条 ${snapEntries.toLocaleString()} 条）\n` +
      '• 本次导入产生的未锁定译文将被撤销并恢复至导入前快照状态\n' +
      '• 当前人工校对与锁定项（含上下文锁定）将予以保留\n' +
      `${mountImpact}\n` +
      '• 撤销完成后该快照将立即消耗，不可重复撤销',
    confirmText: '确认撤销导入',
    cancelText: '取消',
    danger: true,
  })
  if (!confirmed) return

  busyAction.value = 'rollback'
  try {
    const res = await rollbackDictImport(props.project.id, {
      snapshot_id: sid,
      preserve_current_locks: true,
    })
    if (res.project) app.upsertProject(res.project)
    lastSnapshotId.value = ''
    lastImportedCount.value = null
    mountError.value = ''
    await refreshSnapshots()
    if (filePath.value) await runPreview('')

    const r = res.result || {}
    const restoredCount = Number(r.imported_entries ?? 0)
    const preservedLocks = Number(r.preserved_locks ?? 0)
    const mountAction = String(r.mount_sync?.action || '')
    const parts = [`已回滚至导入前快照（恢复 ${restoredCount.toLocaleString()} 条）`]
    if (preservedLocks > 0) parts.push(`已保留 ${preservedLocks} 条人工锁定项`)
    if (mountAction === 'unmounted') parts.push('词库为空已自动卸载补丁切回原版')
    else if (mountAction === 'remounted') parts.push('已同步刷新游戏挂载词典')
    else if (mountAction === 'failed') {
      const mErr = String(r.mount_sync?.error || '同步挂载失败')
      mountError.value = mErr
      toast.error(`词库已回滚，但同步挂载目录失败：${mErr}`)
      return
    }
    toast.success(parts.join('，'))
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '回滚失败')
  } finally {
    busyAction.value = null
  }
}

async function handleToggleVerified() {
  busyAction.value = 'verify'
  try {
    const next = !isDisplayVerified.value
    const res = await updateProjectMeta(props.project.id, { display_verified: next })
    if (res.project) app.upsertProject(res.project)
    toast.success(next ? '已标记为「已验证游戏内显示」' : '已取消显示验证标记')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '更新状态失败')
  } finally {
    busyAction.value = null
  }
}

watch(filePath, () => { preview.value = null }, { flush: 'sync' })
watch(reuseMtool, () => {
  if (filePath.value.trim()) void runPreview(selectedCategory.value)
})

onMounted(() => {
  void refreshSnapshots()
})
</script>

<template>
  <div class="space-y-4">
    <ExistingStatusBanner
      :project="project"
      :active-version-label="activeVersionLabel"
      :cache-size="cacheSize"
      :is-stored="isStored"
      :is-mounted="isMounted"
      :is-display-verified="isDisplayVerified"
      :can-mount="caps.canMount"
      :is-unity="isUnity"
      :busy="busyAction !== null"
      @switch-to-autonomous="emit('switchToAutonomous')"
      @toggle-verified="handleToggleVerified"
    />

    <!-- 选择 / 拖放词典文件 -->
    <div
      class="rounded-xl border border-dashed p-4 transition-colors"
      :class="
        isDragging
          ? 'border-[var(--accent)] bg-[var(--accent)]/5'
          : 'kt-surface kt-border-strong'
      "
      @dragover.prevent="isDragging = true"
      @dragleave="isDragging = false"
      @drop.prevent="handleDrop"
    >
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="busyAction !== null"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium disabled:opacity-50"
          @click="pickDictFile"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>选择词典文件</span>
        </button>
        <input
          v-model="filePath"
          :disabled="busyAction !== null"
          type="text"
          placeholder="选择或拖入 ManualTransFile.json / zlib 词典路径..."
          class="kt-elevated kt-border min-w-[220px] flex-1 rounded-lg border px-3 py-2 font-mono text-xs outline-none focus:border-[var(--accent)]"
          @keyup.enter="runPreview('')"
        />
        <button
          type="button"
          :disabled="!filePath.trim() || busyAction !== null"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="runPreview('')"
        >
          <Loader2 v-if="busyAction === 'preview'" class="h-3.5 w-3.5 animate-spin" />
          <FileUp v-else class="h-3.5 w-3.5" />
          <span>匹配预览</span>
        </button>
      </div>

      <div class="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex flex-wrap items-center gap-4">
          <label class="inline-flex cursor-pointer items-center gap-1.5">
            <input v-model="reuseMtool" type="radio" :value="true" :disabled="busyAction !== null" />
            <span>合并复用 MTool JSON（仅填空，保留已有译文）</span>
          </label>
          <label class="inline-flex cursor-pointer items-center gap-1.5">
            <input v-model="reuseMtool" type="radio" :value="false" :disabled="busyAction !== null" />
            <span>仅使用离线词典（仅填空）</span>
          </label>
        </div>
      </div>
    </div>

    <!-- A1 预览明细 -->
    <DictPreviewDetails
      v-if="preview"
      :preview="preview"
      :selected-category="selectedCategory"
      :extracting="busyAction === 'extract'"
      :extract-disabled="busyAction !== null"
      :loading-category="busyAction === 'category'"
      @select-category="runPreview"
      @extract-first="handleExtractFirst"
    />

    <ExistingActionFooter
      :mount-error="mountError"
      :busy-action="busyAction"
      :has-snapshots="snapshots.length > 0 || Boolean(lastSnapshotId)"
      :can-apply="canApply"
      :can-mount="caps.canMount"
      :is-stored="isStored"
      :is-mounted="isMounted"
      :zero-match-import="zeroMatchImport"
      @apply="handleApply"
      @mount="handleMount"
      @unmount="handleUnmount"
      @rollback="handleRollback()"
      @launch="handleLaunch"
    />
  </div>
</template>
