<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { CheckSquare, FolderKanban, Languages, Loader2, Plus, Star, Tag, Trash2 } from 'lucide-vue-next'
import {
  batchOrganizeLibrary,
  deleteSmartCollection,
  fetchSmartCollections,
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
  (e: 'openTrash'): void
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

async function handleTranslateTitles(targetIds: string[]) {
  if (!targetIds.length) return
  translatingZh.value = true
  try {
    const res = await translateLibraryTitles({
      project_ids: targetIds,
      force: true,
      use_online_db: true,
    })
    if (res.projects) app.setProjects(res.projects)
    await loadCollections()
    toast.success(`已刷新 ${res.result.updated} 款游戏的中文译名`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '刷新中文译名失败')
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
  const rules: Record<string, unknown> = {}
  if (newFavoriteOnly.value) rules.favorite = true
  const tags = newTag.value.split(/[,，\s]+/).map((x) => x.trim()).filter(Boolean)
  if (tags.length) rules.tags = tags
  if (Object.keys(rules).length === 0) {
    if (props.selectedIds.length > 0) {
      rules.project_ids = [...props.selectedIds]
    } else {
      toast.error('请至少填写一个标签、勾选「仅含收藏」，或先勾选要加入集合的游戏（禁止创建匹配全库的空条件集合）')
      return
    }
  }
  busy.value = true
  try {
    const res = await saveSmartCollection(newName.value.trim(), rules)
    collections.value = res.collections || []
    newName.value = ''
    newTag.value = ''
    newFavoriteOnly.value = false
    showCreate.value = false
    toast.success(`已创建集合「${res.collection.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '创建集合失败')
  } finally {
    busy.value = false
  }
}

async function handleDeleteCollection(col: SmartCollectionItem) {
  const ok = await toast.confirm({
    title: '删除自定义集合',
    message: `确定删除集合「${col.name}」吗？（不会影响游戏库中的任何游戏记录）`,
    confirmText: '确认删除',
    danger: true,
  })
  if (!ok) return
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
  if (props.selectedIds.length === 0 || busy.value) return
  const selected = [...props.selectedIds]
  const ok = await toast.confirm({
    title: '批量移出游戏库',
    message: `将选中的 ${selected.length} 款游戏移入回收站？\n项目记录和词库可恢复，游戏原文件保持原样。`,
    confirmText: '确认移出',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  const failures: { id: string; message: string }[] = []
  try {
    for (const pid of selected) {
      try {
        await deleteProject(pid)
        app.removeProject(pid)
      } catch (err) {
        failures.push({ id: pid, message: err instanceof Error ? err.message : '移出失败' })
      }
    }
    emit('setSelection', failures.map(({ id }) => id))
    await loadCollections()
    const removed = selected.length - failures.length
    if (removed) {
      toast.info(`已移入回收站 ${removed} 款游戏`, {
        durationMs: 9000,
        action: { label: '打开回收站', onClick: () => emit('openTrash') },
      })
    }
    if (failures.length) toast.error(`${failures.length} 款移出失败。${failures[0].message}`)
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
            ? 'border-[var(--accent)] bg-[var(--accent)]/12 text-[var(--accent)]'
            : 'kt-surface kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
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
        class="kt-border-strong inline-flex items-center gap-1 rounded-full border border-dashed px-2.5 py-1 text-[11px] kt-text-sec hover:border-[var(--accent)] hover:text-[var(--accent)]"
        @click="showCreate = !showCreate"
      >
        <Plus class="h-3 w-3" />
        <span>新建集合</span>
      </button>

      <button
        type="button"
        class="ml-auto inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] transition-colors"
        :class="
          batchMode
            ? 'kt-accent-btn border-transparent font-medium'
            : 'kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
        "
        @click="emit('toggleBatchMode')"
      >
        <CheckSquare class="h-3.5 w-3.5" />
        <span>{{ batchMode ? `退出批量整理 (${selectedIds.length})` : '批量整理' }}</span>
      </button>
    </div>

    <!-- 新建自定义智能集合 -->
    <div
      v-if="showCreate"
      class="kt-elevated kt-border flex flex-wrap items-center gap-2 rounded-lg border p-2.5"
    >
      <input
        v-model="newName"
        type="text"
        placeholder="集合名称（如：纯爱校园）"
        class="kt-surface kt-border w-40 rounded border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
      />
      <input
        v-model="newTag"
        type="text"
        placeholder="包含标签（逗号分隔）"
        class="kt-surface kt-border w-44 rounded border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
      />
      <label class="inline-flex cursor-pointer items-center gap-1 text-zinc-600 dark:text-zinc-300">
        <input v-model="newFavoriteOnly" type="checkbox" />
        <span>仅含收藏</span>
      </label>
      <button
        type="button"
        :disabled="busy || !newName.trim()"
        class="kt-accent-btn rounded px-3 py-1 font-medium disabled:opacity-40"
        @click="handleCreateCollection"
      >
        保存集合
      </button>
    </div>

    <!-- 批量整理工具条 -->
    <div
      v-if="batchMode"
      class="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--accent)]/30 bg-[var(--accent)]/8 p-2.5"
    >
      <span class="font-medium text-[var(--accent)]">已选 {{ selectedIds.length }} 款</span>
      <button
        type="button"
        :disabled="busy || !(visibleIds && visibleIds.length)"
        class="kt-surface rounded border border-[var(--accent)]/40 px-2.5 py-1 text-[var(--accent)] hover:bg-[var(--accent)]/10 disabled:opacity-40"
        @click="handleSelectAllVisible"
      >
        全选当前 ({{ visibleIds?.length || 0 }})
      </button>
      <button
        type="button"
        :disabled="busy || !(visibleIds && visibleIds.length)"
        class="kt-surface kt-border rounded border px-2.5 py-1 kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-40"
        @click="handleInvertVisible"
      >
        反选
      </button>
      <input
        v-model="batchTagInput"
        type="text"
        placeholder="批量加标签（逗号分隔）"
        class="kt-surface kt-border w-40 rounded border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
      />
      <button
        type="button"
        :disabled="busy || !batchTagInput.trim() || selectedIds.length === 0"
        class="kt-accent-btn inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium disabled:opacity-40"
        @click="handleAddTags"
      >
        <Tag class="h-3 w-3" />
        <span>添加标签</span>
      </button>
      <button
        type="button"
        :disabled="busy || translatingZh || selectedIds.length === 0"
        class="inline-flex items-center gap-1 rounded border border-[var(--accent)]/40 px-2.5 py-1 text-[var(--accent)] hover:bg-[var(--accent)]/10 disabled:opacity-40"
        @click="handleTranslateTitles(selectedIds)"
      >
        <Loader2 v-if="translatingZh" class="h-3 w-3 animate-spin" />
        <Languages v-else class="h-3 w-3" />
        <span>刷新中文名</span>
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
        class="kt-surface kt-border rounded border px-2 py-1 text-xs outline-none"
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
