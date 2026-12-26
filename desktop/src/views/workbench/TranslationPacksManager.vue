<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Check, CheckCircle2, FolderOpen, Layers, Loader2, Pencil, Plus, PowerOff, Save, Trash2, X } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { browsePath } from '@/api/projects'
import {
  activateTranslationPack,
  addTranslationPack,
  deactivateTranslationPack,
  deleteTranslationPack,
  fetchTranslationPacks,
  updateTranslationPack,
  type MountSyncResult,
  type TranslationPackItem,
} from '@/api/translationPacks'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const app = useAppStore()
const toast = useToastStore()

const packs = ref<TranslationPackItem[]>([])
const activePackId = ref('')
const hasBaseline = ref<boolean | undefined>(undefined)
const busy = ref<string | null>(null)
const showAddForm = ref(false)
const workspacePackName = ref('')
const renamingId = ref<string | null>(null)
const renameDraft = ref('')

const formPath = ref('')
const formName = ref('')
const formAuthor = ref('')
const formSource = ref('')
const formVersion = ref('')
const formActivate = ref(false)
async function refreshPacks() {
  try {
    const res = await fetchTranslationPacks(props.project.id)
    packs.value = res.packs || []
    activePackId.value = res.active_pack_id || ''
    hasBaseline.value = Boolean(res.has_baseline)
  } catch {
    packs.value = []
    activePackId.value = ''
    hasBaseline.value = undefined
  }
}

async function pickPackFile() {
  try {
    const mod = await import('@tauri-apps/plugin-dialog')
    const picked = await mod.open({
      multiple: false,
      title: '选择译文包文件（JSON / zlib / .ntpack）',
      filters: [{ name: '译文包', extensions: ['json', 'ntpack', 'zlib', 'mp3'] }],
    })
    if (typeof picked === 'string' && picked) {
      formPath.value = picked
      return
    }
    if (picked === null) return
  } catch {
    // fallback
  }
  try {
    const res = await browsePath('file')
    if (res.path) formPath.value = res.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择文件失败')
  }
}

async function handleAddFromFile() {
  if (!formPath.value.trim()) {
    toast.info('请先选择译文包文件')
    return
  }
  busy.value = 'add_file'
  try {
    const res = await addTranslationPack(props.project.id, {
      mode: 'file',
      path: formPath.value.trim(),
      name: formName.value.trim(),
      author: formAuthor.value.trim(),
      source: formSource.value.trim(),
      target_version: formVersion.value.trim(),
      activate: formActivate.value,
    })
    if (res.project) app.upsertProject(res.project)
    formPath.value = ''
    formName.value = ''
    formAuthor.value = ''
    formSource.value = ''
    formVersion.value = ''
    showAddForm.value = false
    await refreshPacks()
    toast.success(`已保存译文包「${res.result.pack.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加译文包失败')
  } finally {
    busy.value = null
  }
}

async function handleSaveWorkspace() {
  busy.value = 'save_ws'
  try {
    const res = await addTranslationPack(props.project.id, {
      mode: 'workspace',
      name: workspacePackName.value.trim(),
      source: '自主翻译',
      activate: true,
    })
    if (res.project) app.upsertProject(res.project)
    workspacePackName.value = ''
    await refreshPacks()
    toast.success(`已将当前词库保存为译文包「${res.result.pack.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存当前词库失败')
  } finally {
    busy.value = null
  }
}

function startRename(pack: TranslationPackItem) {
  renamingId.value = pack.id
  renameDraft.value = pack.name
}

async function commitRename(pack: TranslationPackItem) {
  const next = renameDraft.value.trim()
  if (!next || next === pack.name) {
    renamingId.value = null
    return
  }
  busy.value = `ren:${pack.id}`
  try {
    const res = await updateTranslationPack(props.project.id, { pack_id: pack.id, name: next })
    if (res.project) app.upsertProject(res.project)
    renamingId.value = null
    await refreshPacks()
    toast.success(`译文包已重命名为「${next}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重命名失败')
  } finally {
    busy.value = null
  }
}
function formatMountSyncSuffix(sync?: MountSyncResult): string {
  if (!sync) return ''
  if (sync.action === 'remounted') return '，已自动同步刷新游戏挂载词典'
  if (sync.action === 'unmounted') return '，已自动卸载游戏挂载补丁'
  if (sync.action === 'skipped' || sync.action === 'not_mounted') {
    const reason = sync.reason === 'game_dir_missing' ? '游戏目录不可用'
      : sync.reason === 'unsupported_engine' ? '当前引擎不支持自动挂载'
        : sync.reason === 'official_zh' ? '官中模式无需挂载'
          : '当前未挂载游戏目录'
    return '，挂载未刷新（' + reason + '）'
  }
  if (sync.action === 'up_to_date') return '，游戏挂载词典已是最新'
  return '，挂载状态未确认' + (sync.error ? '（' + sync.error + '）' : '')
}

function notifyMountSyncFailure(sync?: MountSyncResult) {
  if (sync?.action === 'failed' || sync?.action === 'skipped') {
    const task = sync.operation === 'unmount' ? '卸载' : '刷新'
    const detail = sync.error || sync.reason || '未能确认游戏目录状态'
    toast.error('词库已更新，但' + task + '挂载状态异常：' + detail)
  }
}

async function handleActivate(pack: TranslationPackItem) {
  busy.value = `act:${pack.id}`
  try {
    const res = await activateTranslationPack(props.project.id, pack.id)
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    const suffix = formatMountSyncSuffix(res.result.mount_sync)
    toast.success(
      `已切换至「${pack.name}」（生效 ${res.result.applied_entries} 条，保留个人修改 ${res.result.preserved_manual} 条）${suffix}`
    )
    notifyMountSyncFailure(res.result.mount_sync)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换译文包失败')
  } finally {
    busy.value = null
  }
}

async function handleDeactivate() {
  const ok = await toast.confirm({
    title: '停用当前译文包',
    message: hasBaseline.value
      ? '停用后会恢复首次启用译文包前的完整词库，当前锁定的人工译文和 OCR 词条会保留，并同步更新或卸载游戏挂载。确定继续吗？'
      : '这是旧版项目，缺少可信的激活前词库快照。停用会保留当前词库数据，仅取消译文包的启用状态。确定继续吗？',
    confirmText: '确认停用',
    danger: true,
  })
  if (!ok) return
  busy.value = 'deact'
  try {
    const res = await deactivateTranslationPack(props.project.id, activePackId.value)
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    const suffix = formatMountSyncSuffix(res.result.mount_sync)
    toast.info('已停用当前译文包（' + (res.result.baseline_restored ? '已恢复激活前词库，' : '旧项目词库已保留，') + '保留个人修改 ' + res.result.preserved_manual + ' 条）' + suffix)
    notifyMountSyncFailure(res.result.mount_sync)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '停用失败')
  } finally {
    busy.value = null
  }
}

async function handleDelete(pack: TranslationPackItem) {
  const ok = await toast.confirm({
    title: '删除译文包',
    message: `确定删除译文包「${pack.name}」吗？\n（不会删除游戏本体或你的人工修改）`,
    confirmText: '确认删除',
    danger: true,
  })
  if (!ok) return
  busy.value = `del:${pack.id}`
  try {
    const res = await deleteTranslationPack(props.project.id, pack.id)
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    const suffix = formatMountSyncSuffix(res.result.mount_sync)
    toast.success(`已删除译文包「${pack.name}」${suffix}`)
    notifyMountSyncFailure(res.result.mount_sync)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  } finally {
    busy.value = null
  }
}

onMounted(() => {
  void refreshPacks()
})
</script>

<template>
  <div class="kt-surface kt-border space-y-3 rounded-xl border p-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <Layers class="h-4 w-4 text-[var(--accent)]" />
        <div>
          <h3 class="text-sm font-semibold">多套译文包管理</h3>
          <p class="text-[11px] text-zinc-500 dark:text-zinc-400">
            同一游戏可保存多套精修包与自翻快照；切换包时自动清理上一包独有译文，完整保留个人修改。
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <input
          v-model="workspacePackName"
          type="text"
          placeholder="快照名称（可选）"
          aria-label="当前词库译文包名称"
          class="kt-elevated kt-border w-36 rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
          @keydown.enter.prevent="handleSaveWorkspace"
        />
        <button
          type="button"
          :disabled="busy !== null"
          class="kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleSaveWorkspace"
        >
          <Loader2 v-if="busy === 'save_ws'" class="h-3.5 w-3.5 animate-spin" />
          <Save v-else class="h-3.5 w-3.5" />
          <span>保存当前词库为包</span>
        </button>
        <button
          type="button"
          :disabled="busy !== null"
          class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium disabled:opacity-50"
          @click="showAddForm = !showAddForm"
        >
          <Plus class="h-3.5 w-3.5" />
          <span>{{ showAddForm ? '收起表单' : '登记新译文包' }}</span>
        </button>
      </div>
    </div>

    <!-- 登记新译文包表单 -->
    <div
      v-if="showAddForm"
      class="kt-elevated kt-border space-y-2.5 rounded-lg border p-3 text-xs"
    >
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="kt-surface kt-border inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          @click="pickPackFile"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>选择文件</span>
        </button>
        <input
          v-model="formPath"
          type="text"
          placeholder="JSON / zlib / .ntpack 路径"
          class="kt-surface kt-border min-w-[180px] flex-1 rounded-md border px-2.5 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]"
        />
      </div>
      <div class="grid grid-cols-2 gap-2 md:grid-cols-4">
        <input
          v-model="formName"
          type="text"
          placeholder="译文包名称（可选）"
          class="kt-surface kt-border rounded-md border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        />
        <input
          v-model="formAuthor"
          type="text"
          placeholder="作者 / 汉化组"
          class="kt-surface kt-border rounded-md border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        />
        <input
          v-model="formSource"
          type="text"
          placeholder="来源（如 社区精修）"
          class="kt-surface kt-border rounded-md border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        />
        <input
          v-model="formVersion"
          type="text"
          placeholder="适配版本（如 v1.2）"
          class="kt-surface kt-border rounded-md border px-2.5 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]"
        />
      </div>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <label class="inline-flex cursor-pointer items-center gap-1.5">
          <input v-model="formActivate" type="checkbox" class="accent-[var(--accent)]" />
          <span>保存后立即切换启用</span>
        </label>
        <button
          type="button"
          :disabled="busy !== null || !formPath.trim()"
          class="kt-play-btn inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-xs font-medium disabled:opacity-40"
          @click="handleAddFromFile"
        >
          <Loader2 v-if="busy === 'add_file'" class="h-3.5 w-3.5 animate-spin" />
          <span>保存到译文包列表</span>
        </button>
      </div>
    </div>

    <!-- 译文包列表 -->
    <div
      v-if="packs.length === 0"
      class="kt-border rounded-lg border border-dashed py-5 text-center text-xs kt-text-muted"
    >
      尚未登记多套译文包，可点击右上角保存当前词库或登记外部精修包
    </div>

    <div v-else class="kt-border divide-y divide-[var(--border-subtle)] overflow-hidden rounded-lg border">
      <div
        v-for="pack in packs"
        :key="pack.id"
        class="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
        :class="pack.active ? 'bg-[var(--accent)]/8' : 'kt-surface'"
      >
        <div class="min-w-0 flex-1 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <template v-if="renamingId === pack.id">
              <input
                v-model="renameDraft"
                type="text"
                aria-label="重命名译文包"
                class="kt-elevated kt-border w-44 rounded border px-2 py-0.5 text-xs outline-none focus:border-[var(--accent)]"
                @keydown.enter.prevent="commitRename(pack)"
                @keydown.esc="renamingId = null"
              />
              <button
                type="button"
                class="rounded p-0.5 text-[var(--emerald)] hover:bg-[var(--emerald)]/15"
                title="保存名称"
                @click="commitRename(pack)"
              >
                <Check class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                class="kt-text-muted rounded p-0.5 hover:bg-[var(--bg-hover)]"
                title="取消重命名"
                @click="renamingId = null"
              >
                <X class="h-3.5 w-3.5" />
              </button>
            </template>
            <template v-else>
              <span class="font-medium">{{ pack.name }}</span>
              <button
                type="button"
                :disabled="busy !== null"
                title="重命名译文包"
                class="kt-text-muted rounded p-0.5 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-40"
                @click="startRename(pack)"
              >
                <Pencil class="h-3 w-3" />
              </button>
            </template>
            <span
              v-if="pack.active"
              class="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300"
            >
              <CheckCircle2 class="h-3 w-3" />
              <span>已启用</span>
            </span>
            <span
              v-if="pack.active && hasBaseline === false"
              class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300"
            >旧项目未记录激活前词库</span>
            <span v-if="pack.target_version" class="kt-elevated rounded px-1.5 py-0.5 font-mono text-[10px] kt-text-sec">
              适配 {{ pack.target_version }}
            </span>
          </div>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
            <span>作者：{{ pack.author || '未填写' }}</span>
            <span>来源：{{ pack.source || '外部文件' }}</span>
            <span
              v-if="typeof pack.matched_extracted_count === 'number' && (pack.extra_entries_count || 0) > 0"
              class="font-mono tabular-nums"
              :title="`命中本作已提取原文 ${pack.matched_extracted_count} 条，另含内置/包外词条 ${pack.extra_entries_count} 条（快照共 ${pack.entries_count} 条）`"
            >
              命中本作 {{ pack.matched_extracted_count }} 条（另含内置/额外 {{ pack.extra_entries_count }} 条）
            </span>
            <span v-else class="font-mono tabular-nums" title="保存该译文包快照时的词条总数">
              快照 {{ pack.entries_count }} 条
            </span>
            <span v-if="pack.file_digest" class="font-mono">摘要 {{ pack.file_digest.slice(0, 8) }}</span>
          </div>
        </div>
        <div class="flex shrink-0 items-center gap-1.5">
          <button
            v-if="!pack.active"
            type="button"
            :disabled="busy !== null"
            class="kt-accent-btn rounded-md px-2.5 py-1 text-[11px] font-medium disabled:opacity-40"
            @click="handleActivate(pack)"
          >
            {{ activePackId ? '切换启用' : '启用' }}
          </button>
          <button
            v-else
            type="button"
            :disabled="busy !== null"
            class="kt-border inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-40"
            @click="handleDeactivate"
          >
            <PowerOff class="h-3 w-3" />
            <span>停用</span>
          </button>
          <button
            type="button"
            :disabled="busy !== null"
            title="删除译文包"
            class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500 disabled:opacity-40"
            @click="handleDelete(pack)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
