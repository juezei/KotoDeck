<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  FileUp,
  FolderOpen,
  Loader2,
  Play,
  Plug,
  RotateCcw,
  Unplug,
} from 'lucide-vue-next'
import { ApiError, type ProjectSummary } from '@/api/client'
import {
  applyDictImport,
  fetchDictSnapshots,
  previewDictImport,
  rollbackDictImport,
  type DictImportPreview,
  type DictPreviewCategory,
  type DictSnapshotSummary,
  type SafeDictImportMode,
} from '@/api/dictImport'
import {
  browsePath,
  formatInstallLabel,
  getProjectDisplayTitle,
  launchProject,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import { extractProject } from '@/api/workbench'
import DictPreviewDetails from '@/views/workbench/DictPreviewDetails.vue'
import ExistingStatusBanner from '@/views/workbench/ExistingStatusBanner.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ (e: 'switchToAutonomous'): void }>()

const app = useAppStore()
const toast = useToastStore()

const filePath = ref('')
const importMode = ref<SafeDictImportMode>('fill_blank')
const selectedCategory = ref<DictPreviewCategory | ''>('')
const preview = ref<DictImportPreview | null>(null)
const snapshots = ref<DictSnapshotSummary[]>([])
const lastSnapshotId = ref('')
const lastImportedCount = ref<number | null>(null)
const mountError = ref('')
const isDragging = ref(false)
const busyAction = ref<string | null>(null)

const isGeneric = computed(() => props.project.engine === 'generic')
const isUnity = computed(() => props.project.engine === 'unity')

const activeVersionLabel = computed(() => {
  const insts = props.project.installations || []
  const active = insts.find((x) => x.id === props.project.active_installation_id) || insts[0]
  return active ? formatInstallLabel(active) : '默认版本'
})

const cacheSize = computed(() => Number(props.project.cache_size ?? props.project.translated_lines ?? 0))
const isStored = computed(() => cacheSize.value > 0 || (lastImportedCount.value ?? 0) > 0)
const isMounted = computed(() => Boolean(props.project.hook_installed))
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
  if (!p) return
  busyAction.value = cat === selectedCategory.value ? 'preview' : 'category'
  try {
    const res = await previewDictImport(props.project.id, {
      path: p,
      mode: importMode.value,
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
  busyAction.value = 'extract'
  try {
    const res = await extractProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    toast.success('已提取游戏原文，正在重新比对词典')
    await runPreview('')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '提取原文失败')
  } finally {
    busyAction.value = null
  }
}

async function handleApply(autoMount: boolean) {
  if (!preview.value) return
  if (preview.value.counts.will_apply === 0) {
    toast.info('本次比对没有可写入的匹配词条，未执行导入或挂载')
    return
  }
  busyAction.value = 'apply'
  mountError.value = ''
  try {
    const res = await applyDictImport(props.project.id, {
      path: preview.value.path,
      mode: importMode.value,
      preview_token: preview.value.preview_token,
      file_fingerprint: preview.value.file_fingerprint,
      project_fingerprint: preview.value.project_fingerprint,
      sync_names: true,
      create_snapshot: true,
    })
    if (res.project) app.upsertProject(res.project)
    lastImportedCount.value = res.result.imported
    if (res.result.snapshot_id) lastSnapshotId.value = res.result.snapshot_id

    if (res.result.imported === 0) {
      toast.info('导入结果为 0 条匹配，未触发挂载')
      return
    }

    // 切为精修包模式，确保运行期漏句不自动请求模型；新导入后重置“已验证显示”
    try {
      const metaRes = await updateProjectMeta(props.project.id, {
        translation_mode: 'pack_only',
        display_verified: false,
      })
      if (metaRes.project) app.upsertProject(metaRes.project)
    } catch {
      // ignore non-fatal meta sync
    }

    await refreshSnapshots()
    toast.success(`已入库 ${res.result.imported} 条译文（已保存导入前快照）`)

    if (autoMount && !isGeneric.value) {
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
  if (isGeneric.value) {
    toast.info('Generic 通用模式仅支持游戏管理与局内 OCR，不支持自动挂载')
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
    const skipped = Boolean((res.result as Record<string, unknown> | null)?.skipped)
    if (skipped) {
      toast.info('当前引擎已跳过挂载，未生成挂载文件')
      return
    }
    toast.success('已生成挂载文件，可启动游戏验证显示效果')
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
    const metaRes = await updateProjectMeta(props.project.id, { display_verified: false })
    if (metaRes.project) app.upsertProject(metaRes.project)
    toast.success('已切换回原版（译文仍保留在词库中，可随时再次挂载启用）')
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
    toast.success(`已启动：${getProjectDisplayTitle(props.project)}`)
    app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动游戏失败')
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
  busyAction.value = 'rollback'
  try {
    const res = await rollbackDictImport(props.project.id, { snapshot_id: sid })
    if (res.project) app.upsertProject(res.project)
    mountError.value = ''
    await refreshSnapshots()
    if (filePath.value) await runPreview('')
    toast.success('已回滚至导入前快照，人工校对与锁定项完好保留')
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

watch(importMode, () => {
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
      :is-generic="isGeneric"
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
          ? 'border-indigo-500 bg-indigo-500/5'
          : 'border-zinc-300 bg-white dark:border-white/15 dark:bg-zinc-900'
      "
      @dragover.prevent="isDragging = true"
      @dragleave="isDragging = false"
      @drop.prevent="handleDrop"
    >
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="busyAction !== null"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="pickDictFile"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>选择词典文件</span>
        </button>
        <input
          v-model="filePath"
          type="text"
          placeholder="选择或拖入 ManualTransFile.json / zlib 词典路径..."
          class="min-w-[220px] flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
          @keyup.enter="runPreview('')"
        />
        <button
          type="button"
          :disabled="!filePath.trim() || busyAction !== null"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-2 text-xs font-medium hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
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
            <input v-model="importMode" type="radio" value="fill_blank" />
            <span>默认只填空（不覆盖已有译文）</span>
          </label>
          <label class="inline-flex cursor-pointer items-center gap-1.5">
            <input v-model="importMode" type="radio" value="replace_machine" />
            <span>用精修译文替换未锁定的已有机翻（保留人工锁定）</span>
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
      :loading-category="busyAction === 'category'"
      @select-category="runPreview"
      @extract-first="handleExtractFirst"
    />

    <!-- 挂载失败错误区（可重试或回滚） -->
    <div
      v-if="mountError"
      class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-xs text-rose-700 dark:text-rose-300"
    >
      <span>挂载失败：{{ mountError }}</span>
      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="busyAction !== null"
          class="rounded-md bg-rose-600 px-3 py-1 font-medium text-white hover:bg-rose-500"
          @click="handleMount"
        >
          重试挂载
        </button>
        <button
          v-if="snapshots.length > 0 || lastSnapshotId"
          type="button"
          :disabled="busyAction !== null"
          class="rounded-md border border-rose-500/40 px-3 py-1 font-medium hover:bg-rose-500/10"
          @click="handleRollback()"
        >
          回滚词库快照
        </button>
      </div>
    </div>

    <!-- 主操作栏：应用 / 挂载 / 切回原版 / 启动 / 撤销回滚 -->
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="!canApply"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
          @click="handleApply(!isGeneric)"
        >
          <Loader2 v-if="busyAction === 'apply'" class="h-3.5 w-3.5 animate-spin" />
          <span>{{ isGeneric ? '确认导入词库' : '应用词典并挂载' }}</span>
        </button>

        <button
          v-if="!isGeneric"
          type="button"
          :disabled="!canApply"
          class="rounded-lg border border-zinc-200 px-3 py-2 text-xs font-medium hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleApply(false)"
        >
          仅导入词库
        </button>

        <button
          v-if="!isGeneric && isStored && !isMounted"
          type="button"
          :disabled="busyAction !== null || zeroMatchImport"
          class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 px-3 py-2 text-xs font-medium text-emerald-600 hover:bg-emerald-500/10 disabled:opacity-40 dark:text-emerald-400"
          @click="handleMount"
        >
          <Plug class="h-3.5 w-3.5" />
          <span>重新启用挂载</span>
        </button>

        <button
          v-if="!isGeneric && isMounted"
          type="button"
          :disabled="busyAction !== null"
          class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 px-3 py-2 text-xs font-medium text-rose-600 hover:bg-rose-500/10 disabled:opacity-40 dark:text-rose-400"
          @click="handleUnmount"
        >
          <Unplug class="h-3.5 w-3.5" />
          <span>卸载切回原版</span>
        </button>

        <button
          v-if="snapshots.length > 0 || lastSnapshotId"
          type="button"
          :disabled="busyAction !== null"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-2 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleRollback()"
        >
          <RotateCcw class="h-3.5 w-3.5" />
          <span>撤销上次导入</span>
        </button>
      </div>

      <button
        type="button"
        :disabled="busyAction !== null"
        class="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
        @click="handleLaunch"
      >
        <Play class="h-3.5 w-3.5" />
        <span>启动游戏</span>
      </button>
    </div>
  </div>
</template>
