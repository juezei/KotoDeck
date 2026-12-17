<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { CheckCircle2, FolderOpen, Layers, Loader2, Plus, PowerOff, Save, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { browsePath } from '@/api/projects'
import {
  activateTranslationPack,
  addTranslationPack,
  deactivateTranslationPack,
  deleteTranslationPack,
  fetchTranslationPacks,
  type TranslationPackItem,
} from '@/api/translationPacks'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const app = useAppStore()
const toast = useToastStore()

const packs = ref<TranslationPackItem[]>([])
const activePackId = ref('')
const busy = ref<string | null>(null)
const showAddForm = ref(false)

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
  } catch {
    packs.value = []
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
      source: '自主翻译',
      activate: true,
    })
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    toast.success(`已将当前词库保存为译文包「${res.result.pack.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存当前词库失败')
  } finally {
    busy.value = null
  }
}

async function handleActivate(pack: TranslationPackItem) {
  busy.value = `act:${pack.id}`
  try {
    const res = await activateTranslationPack(props.project.id, pack.id)
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    toast.success(
      `已切换至「${pack.name}」（生效 ${res.result.applied_entries} 条，保留个人修改 ${res.result.preserved_manual} 条）`
    )
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换译文包失败')
  } finally {
    busy.value = null
  }
}

async function handleDeactivate() {
  busy.value = 'deact'
  try {
    const res = await deactivateTranslationPack(props.project.id)
    if (res.project) app.upsertProject(res.project)
    await refreshPacks()
    toast.info(`已停用当前译文包（保留个人修改 ${res.result.preserved_manual} 条）`)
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
    toast.success(`已删除译文包「${pack.name}」`)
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
  <div class="space-y-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <Layers class="h-4 w-4 text-indigo-500" />
        <div>
          <h3 class="text-sm font-semibold">多套译文包管理</h3>
          <p class="text-[11px] text-zinc-500 dark:text-zinc-400">
            同一游戏可保存多套精修包与自翻快照；切换包时自动清理上一包独有译文，完整保留个人修改。
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="busy !== null"
          class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleSaveWorkspace"
        >
          <Loader2 v-if="busy === 'save_ws'" class="h-3.5 w-3.5 animate-spin" />
          <Save v-else class="h-3.5 w-3.5" />
          <span>保存当前词库为包</span>
        </button>
        <button
          type="button"
          :disabled="busy !== null"
          class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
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
      class="space-y-2.5 rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-xs dark:border-white/10 dark:bg-zinc-950"
    >
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900"
          @click="pickPackFile"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>选择文件</span>
        </button>
        <input
          v-model="formPath"
          type="text"
          placeholder="JSON / zlib / .ntpack 路径"
          class="min-w-[180px] flex-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
      </div>
      <div class="grid grid-cols-2 gap-2 md:grid-cols-4">
        <input
          v-model="formName"
          type="text"
          placeholder="译文包名称（可选）"
          class="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <input
          v-model="formAuthor"
          type="text"
          placeholder="作者 / 汉化组"
          class="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <input
          v-model="formSource"
          type="text"
          placeholder="来源（如 社区精修）"
          class="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <input
          v-model="formVersion"
          type="text"
          placeholder="适配版本（如 v1.2）"
          class="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
      </div>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <label class="inline-flex cursor-pointer items-center gap-1.5">
          <input v-model="formActivate" type="checkbox" />
          <span>保存后立即切换启用</span>
        </label>
        <button
          type="button"
          :disabled="busy !== null || !formPath.trim()"
          class="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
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
      class="rounded-lg border border-dashed border-zinc-300 py-5 text-center text-xs text-zinc-400 dark:border-white/10"
    >
      尚未登记多套译文包，可点击右上角保存当前词库或登记外部精修包
    </div>

    <div v-else class="divide-y divide-zinc-200 overflow-hidden rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
      <div
        v-for="pack in packs"
        :key="pack.id"
        class="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
        :class="pack.active ? 'bg-indigo-500/8' : 'bg-white dark:bg-zinc-900'"
      >
        <div class="min-w-0 flex-1 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-medium text-zinc-800 dark:text-zinc-100">{{ pack.name }}</span>
            <span
              v-if="pack.active"
              class="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300"
            >
              <CheckCircle2 class="h-3 w-3" />
              <span>已启用</span>
            </span>
            <span v-if="pack.target_version" class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300">
              适配 {{ pack.target_version }}
            </span>
          </div>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
            <span>作者：{{ pack.author || '未填写' }}</span>
            <span>来源：{{ pack.source || '外部文件' }}</span>
            <span class="font-mono tabular-nums">{{ pack.entries_count }} 条</span>
            <span v-if="pack.file_digest" class="font-mono">摘要 {{ pack.file_digest.slice(0, 8) }}</span>
          </div>
        </div>

        <div class="flex items-center gap-1.5">
          <button
            v-if="!pack.active"
            type="button"
            :disabled="busy !== null"
            class="rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            @click="handleActivate(pack)"
          >
            {{ activePackId ? '切换启用' : '启用' }}
          </button>
          <button
            v-else
            type="button"
            :disabled="busy !== null"
            class="inline-flex items-center gap-1 rounded-md border border-zinc-200 px-2.5 py-1 text-[11px] text-zinc-600 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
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
