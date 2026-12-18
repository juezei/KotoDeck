<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { CheckSquare, FolderKanban, Languages, Loader2, Plus, Star, Tag, Trash2 } from 'lucide-vue-next'
import {
  batchOrganizeLibrary,
  deleteSmartCollection,
  fetchSmartCollections,
  hasRealChineseTitle,
  saveSmartCollection,
  translateLibraryTitles,
  type SmartCollectionItem,
} from '@/api/libraryOrg'
import { deleteProject } from '@/api/projects'
import { PLAY_STATUS_LIST } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  activeCollectionId: string
  batchMode: boolean
  selectedIds: string[]
  visibleIds?: string[]
}>()

const emit = defineEmits<{
  (e: 'selectCollection', col: SmartCollectionItem | null): void
  (e: 'toggleBatchMode'): void
  (e: 'clearSelection'): void
  (e: 'setSelection', ids: string[]): void
}>()

const app = useAppStore()
const toast = useToastStore()

const collections = ref<SmartCollectionItem[]>([])
const showCreate = ref(false)
const newName = ref('')
const newTag = ref('')
const newFavoriteOnly = ref(false)
const batchTagInput = ref('')
const batchStatus = ref('')
const busy = ref(false)
const translatingZh = ref(false)

const missingZhCount = computed(
  () => app.projects.filter((p) => !hasRealChineseTitle(p.title_zh)).length
)

async function handleTranslateTitles(targetIds?: string[], force = false) {
  translatingZh.value = true
  try {
    const res = await translateLibraryTitles({
      project_ids: targetIds,
      force,
      use_online_db: true,
    })
    if (res.projects) app.setProjects(res.projects)
    await loadCollections()
    if (res.result.updated > 0) {
      toast.success(`已为 ${res.result.updated} 款游戏补全中文译名`)
    } else {
      toast.info('所有目标游戏均已有中文译名')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '补全中文译名失败')
  } finally {
    translatingZh.value = false
  }
}

async function loadCollections() {
  try {
    const res = await fetchSmartCollections()
    collections.value = res.collections || []
  } catch {
    collections.value = []
  }
}

async function handleCreateCollection() {
  if (!newName.value.trim()) return
  busy.value = true
  try {
    const rules: Record<string, unknown> = {}
    if (newFavoriteOnly.value) rules.favorite = true
    const tags = newTag.value.split(/[,，\s]+/).map((x) => x.trim()).filter(Boolean)
    if (tags.length) rules.tags = tags
    const res = await saveSmartCollection(newName.value.trim(), rules)
    collections.value = res.collections || []
    newName.value = ''
    newTag.value = ''
    newFavoriteOnly.value = false
    showCreate.value = false
    toast.success(`已创建智能集合「${res.collection.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '创建集合失败')
  } finally {
    busy.value = false
  }
}

async function handleDeleteCollection(col: SmartCollectionItem) {
  busy.value = true
  try {
    const res = await deleteSmartCollection(col.id)
    collections.value = res.collections || []
    if (props.activeCollectionId === col.id) emit('selectCollection', null)
    toast.info(`已删除集合「${col.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除集合失败')
  } finally {
    busy.value = false
  }
}

async function runBatch(payload: {
  add_tags?: string[]
  remove_tags?: string[]
  favorite?: boolean
  play_status?: string
}) {
  if (props.selectedIds.length === 0) {
    toast.info('请先勾选要整理的游戏')
    return
  }
  busy.value = true
  try {
    const res = await batchOrganizeLibrary({ project_ids: props.selectedIds, ...payload })
    for (const p of res.result.projects || []) app.upsertProject(p)
    await loadCollections()
    toast.success(`已批量更新 ${res.result.updated} 款游戏`)
    batchTagInput.value = ''
    batchStatus.value = ''
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量整理失败')
  } finally {
    busy.value = false
  }
}

function handleAddTags() {
  const tags = batchTagInput.value.split(/[,，]+/).map((x) => x.trim()).filter(Boolean)
  if (!tags.length) return
  void runBatch({ add_tags: tags })
}

function handleSelectAllVisible() {
  const vis = props.visibleIds || []
  const merged = Array.from(new Set([...props.selectedIds, ...vis]))
  emit('setSelection', merged)
}

function handleInvertVisible() {
  const vis = props.visibleIds || []
  const cur = new Set(props.selectedIds)
  for (const id of vis) {
    if (cur.has(id)) cur.delete(id)
    else cur.add(id)
  }
  emit('setSelection', Array.from(cur))
}

async function handleBatchDelete() {
  if (props.selectedIds.length === 0) return
  const ok = await toast.confirm({
    title: '批量移出游戏库',
    message: `确定从 KotoDeck 中移出选中的 ${props.selectedIds.length} 款游戏吗？\n（仅删除 KotoDeck 记录与词库，不会删除磁盘上的游戏本体文件）`,
    confirmText: '确认移出',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  let removed = 0
  try {
    for (const pid of [...props.selectedIds]) {
      await deleteProject(pid)
      app.removeProject(pid)
      removed += 1
    }
    emit('clearSelection')
    await loadCollections()
    toast.success(`已从游戏库移出 ${removed} 款游戏`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量移出失败')
  } finally {
    busy.value = false
  }
}

onMounted(loadCollections)
</script>

<template>
  <div class="space-y-2.5 text-xs">
    <!-- 智能集合胶囊栏 -->
    <div class="flex flex-wrap items-center gap-1.5">
      <span class="inline-flex items-center gap-1 text-[11px] text-zinc-500">
        <FolderKanban class="h-3.5 w-3.5" />
        <span>智能集合</span>
      </span>

      <div
        v-for="col in collections"
        :key="col.id"
        class="inline-flex items-center rounded-full border transition-colors"
        :class="
          activeCollectionId === col.id
            ? 'border-indigo-500 bg-indigo-500/12 text-indigo-700 dark:text-indigo-300'
            : 'border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:bg-white/5'
        "
      >
        <button
          type="button"
          class="px-2.5 py-1 text-[11px]"
          @click="emit('selectCollection', activeCollectionId === col.id ? null : col)"
        >
          <span>{{ col.name }}</span>
          <span class="ml-1 font-mono tabular-nums opacity-70">{{ col.count }}</span>
        </button>
        <button
          v-if="!col.builtin"
          type="button"
          title="删除自定义集合"
          class="pr-2 text-zinc-400 hover:text-rose-500"
          @click="handleDeleteCollection(col)"
        >
          <Trash2 class="h-3 w-3" />
        </button>
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1 rounded-full border border-dashed border-zinc-300 px-2.5 py-1 text-[11px] text-zinc-500 hover:border-indigo-500 hover:text-indigo-600 dark:border-white/15 dark:text-zinc-400"
        @click="showCreate = !showCreate"
      >
        <Plus class="h-3 w-3" />
        <span>新建集合</span>
      </button>

      <div class="ml-auto flex items-center gap-1.5">
        <button
          v-if="app.projects.length > 0"
          type="button"
          :disabled="translatingZh || busy"
          title="自动检索 Steam/DLsite/Bangumi 公认中文名或使用 AI 补全缺失的中文游戏名（保留原名在副标题）"
          class="inline-flex items-center gap-1 rounded-lg border border-indigo-500/35 bg-indigo-500/8 px-2.5 py-1 text-[11px] font-medium text-indigo-600 transition-colors hover:bg-indigo-500/15 disabled:opacity-50 dark:text-indigo-300"
          @click="handleTranslateTitles(undefined, false)"
        >
          <Loader2 v-if="translatingZh" class="h-3.5 w-3.5 animate-spin" />
          <Languages v-else class="h-3.5 w-3.5" />
          <span>{{ translatingZh ? '获取中文名中...' : missingZhCount > 0 ? `一键中文名 (${missingZhCount})` : '补全中文名' }}</span>
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] transition-colors"
          :class="
            batchMode
              ? 'border-indigo-500 bg-indigo-600 font-medium text-white'
              : 'border-zinc-200 text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5'
          "
          @click="emit('toggleBatchMode')"
        >
          <CheckSquare class="h-3.5 w-3.5" />
          <span>{{ batchMode ? `退出批量整理 (${selectedIds.length})` : '批量整理' }}</span>
        </button>
      </div>
    </div>

    <!-- 新建自定义智能集合 -->
    <div
      v-if="showCreate"
      class="flex flex-wrap items-center gap-2 rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-white/10 dark:bg-zinc-900"
    >
      <input
        v-model="newName"
        type="text"
        placeholder="集合名称（如：纯爱校园）"
        class="w-40 rounded border border-zinc-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
      />
      <input
        v-model="newTag"
        type="text"
        placeholder="包含标签（逗号分隔）"
        class="w-44 rounded border border-zinc-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
      />
      <label class="inline-flex cursor-pointer items-center gap-1 text-zinc-600 dark:text-zinc-300">
        <input v-model="newFavoriteOnly" type="checkbox" />
        <span>仅含收藏</span>
      </label>
      <button
        type="button"
        :disabled="busy || !newName.trim()"
        class="rounded bg-indigo-600 px-3 py-1 font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
        @click="handleCreateCollection"
      >
        保存集合
      </button>
    </div>

    <!-- 批量整理工具条 -->
    <div
      v-if="batchMode"
      class="flex flex-wrap items-center gap-2 rounded-lg border border-indigo-500/30 bg-indigo-500/8 p-2.5"
    >
      <span class="font-medium text-indigo-700 dark:text-indigo-300">已选 {{ selectedIds.length }} 款</span>
      <button
        type="button"
        :disabled="busy || !(visibleIds && visibleIds.length)"
        class="rounded border border-indigo-500/40 bg-white px-2.5 py-1 text-indigo-600 hover:bg-indigo-500/10 disabled:opacity-40 dark:bg-zinc-950 dark:text-indigo-300"
        @click="handleSelectAllVisible"
      >
        全选当前 ({{ visibleIds?.length || 0 }})
      </button>
      <button
        type="button"
        :disabled="busy || !(visibleIds && visibleIds.length)"
        class="rounded border border-zinc-200 bg-white px-2.5 py-1 text-zinc-600 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:bg-zinc-950 dark:text-zinc-300"
        @click="handleInvertVisible"
      >
        反选
      </button>
      <input
        v-model="batchTagInput"
        type="text"
        placeholder="批量加标签（逗号分隔）"
        class="w-40 rounded border border-zinc-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
      />
      <button
        type="button"
        :disabled="busy || !batchTagInput.trim() || selectedIds.length === 0"
        class="inline-flex items-center gap-1 rounded bg-indigo-600 px-2.5 py-1 text-white hover:bg-indigo-500 disabled:opacity-40"
        @click="handleAddTags"
      >
        <Tag class="h-3 w-3" />
        <span>添加标签</span>
      </button>
      <button
        type="button"
        :disabled="busy || translatingZh || selectedIds.length === 0"
        class="inline-flex items-center gap-1 rounded border border-indigo-500/40 px-2.5 py-1 text-indigo-600 hover:bg-indigo-500/10 disabled:opacity-40 dark:text-indigo-300"
        @click="handleTranslateTitles(selectedIds, true)"
      >
        <Loader2 v-if="translatingZh" class="h-3 w-3 animate-spin" />
        <Languages v-else class="h-3 w-3" />
        <span>获取中文名</span>
      </button>
      <button
        type="button"
        :disabled="busy || selectedIds.length === 0"
        class="inline-flex items-center gap-1 rounded border border-amber-500/40 px-2.5 py-1 text-amber-700 hover:bg-amber-500/10 disabled:opacity-40 dark:text-amber-300"
        @click="runBatch({ favorite: true })"
      >
        <Star class="h-3 w-3" />
        <span>设为收藏</span>
      </button>
      <select
        v-model="batchStatus"
        aria-label="批量修改游玩状态"
        class="rounded border border-zinc-200 bg-white px-2 py-1 text-xs outline-none dark:border-white/10 dark:bg-zinc-950"
        @change="batchStatus && runBatch({ play_status: batchStatus })"
      >
        <option value="">批量设游玩状态...</option>
        <option v-for="st in PLAY_STATUS_LIST" :key="st.key" :value="st.key">{{ st.label }}</option>
      </select>
      <button
        type="button"
        :disabled="busy || selectedIds.length === 0"
        class="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2.5 py-1 text-rose-600 hover:bg-rose-500/10 disabled:opacity-40 dark:text-rose-400"
        @click="handleBatchDelete"
      >
        <Trash2 class="h-3 w-3" />
        <span>批量移出</span>
      </button>
      <button
        v-if="selectedIds.length > 0"
        type="button"
        class="ml-auto text-zinc-500 hover:underline"
        @click="emit('clearSelection')"
      >
        清空选择
      </button>
    </div>
  </div>
</template>
