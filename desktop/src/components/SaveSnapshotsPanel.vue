<script setup lang="ts">
import { ref, watch } from 'vue'
import { Archive, Loader2, RotateCcw } from 'lucide-vue-next'
import type { SaveTimelineGroup } from '@/api/libraryOrg'
import { fetchCloudSaves, type CloudSaveFile, type SaveBackupItem } from '@/api/system'
import SaveDeleteActions from './SaveDeleteActions.vue'
import { formatBackupTime } from './saveSnapshots'
import SaveTimelineList from '@/components/SaveTimelineList.vue'

const props = defineProps<{
  projectId: string
  configured: boolean
  backups: SaveBackupItem[]
  loading: boolean
  viewMode: 'list' | 'timeline' | 'cloud'
  restoreMode: 'merge' | 'replace'
  rootSaveScope?: boolean
  timelineGroups: SaveTimelineGroup[]
  loadingTimeline: boolean
}>()

const emit = defineEmits<{
  'update:viewMode': [mode: 'list' | 'timeline' | 'cloud']
  'update:restoreMode': [mode: 'merge' | 'replace']
  restore: [snap: SaveBackupItem]
  delete: [snap: SaveBackupItem, syncDelete: boolean]
  'delete-cloud': [file: CloudSaveFile]
}>()

function formatSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '--'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

const files = ref<CloudSaveFile[]>([])
const listing = ref(false)
const listError = ref('')
let listRequest = 0

async function loadCloud() {
  const request = ++listRequest
  files.value = []
  listError.value = ''
  listing.value = false
  if (props.viewMode !== 'cloud' || !props.configured || !props.projectId || props.loading) return
  listing.value = true
  try {
    const res = await fetchCloudSaves(props.projectId)
    if (request === listRequest) files.value = res.files
  } catch (err) {
    if (request === listRequest) listError.value = err instanceof Error ? err.message : '读取云端快照失败'
  } finally {
    if (request === listRequest) listing.value = false
  }
}

watch(() => [props.projectId, props.viewMode, props.configured, props.loading], loadCloud, { immediate: true })
</script>

<template>
  <!-- 本地快照表格 / 时间线 -->
  <div class="kt-surface kt-border overflow-hidden rounded-xl border">
    <div class="kt-bar kt-border flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2 text-xs">
      <div class="kt-elevated kt-border flex items-center gap-1 rounded-md border p-0.5">
        <button
          type="button"
          class="rounded px-2 py-0.5 text-[11px]"
          :class="viewMode === 'list' ? 'kt-accent-btn font-semibold' : 'kt-text-sec'"
          @click="emit('update:viewMode', 'list')"
        >
          快照列表
        </button>
        <button
          type="button"
          class="rounded px-2 py-0.5 text-[11px]"
          :class="viewMode === 'timeline' ? 'kt-accent-btn font-semibold' : 'kt-text-sec'"
          @click="emit('update:viewMode', 'timeline')"
        >
          存档时间线
        </button>
        <button
          v-if="configured && projectId"
          type="button"
          class="rounded px-2 py-0.5 text-[11px]"
          :class="viewMode === 'cloud' ? 'kt-accent-btn font-semibold' : 'kt-text-sec'"
          @click="emit('update:viewMode', 'cloud')"
        >
          云端快照
        </button>
      </div>
      <button
        v-if="viewMode === 'cloud'"
        type="button"
        :disabled="loading || listing"
        class="kt-border rounded-md border px-2 py-1 disabled:opacity-50"
        @click="loadCloud"
      >刷新云端列表</button>
      <div v-else class="flex flex-wrap items-center gap-2">
        <span class="text-zinc-500">还原模式：</span>
        <select
          :value="restoreMode"
          aria-label="存档还原模式"
          class="kt-elevated kt-border rounded-md border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
          @change="emit('update:restoreMode', ($event.target as HTMLSelectElement).value as 'merge' | 'replace')"
        >
          <option value="merge">合并还原（默认，保留未覆盖文件）</option>
          <option value="replace" :disabled="rootSaveScope">完整替换（先预览将删除文件）</option>
        </select>
      </div>
    </div>

    <p v-if="rootSaveScope && viewMode !== 'cloud'" class="kt-text-sec px-4 py-2 text-xs">
      游戏根目录仅允许合并还原顶层存档。完整替换请先选择独立存档目录。
    </p>

    <div v-if="viewMode === 'cloud'" class="divide-y divide-[var(--border-subtle)] text-xs">
      <p v-if="loading || listing" role="status" class="kt-text-sec py-10 text-center">正在更新云端快照…</p>
      <p v-else-if="listError" role="alert" class="p-4 break-all text-[var(--rose)]">{{ listError }}</p>
      <p v-else-if="!files.length" class="kt-text-sec py-10 text-center">当前游戏还没有云端快照</p>
      <div v-for="file in files" :key="file.path" class="flex items-center gap-3 px-4 py-3">
        <span class="min-w-0 flex-1 font-mono break-all">{{ file.path }}</span>
        <span class="kt-text-sec shrink-0 font-mono">{{ formatSize(file.size) }}</span>
        <button
          type="button"
          class="shrink-0 rounded-md border border-current/40 px-2 py-1 text-[var(--rose)] disabled:opacity-50"
          :disabled="!file.path?.includes('/saves/') || file.path !== file.path.trim()"
          @click="emit('delete-cloud', file)"
        >仅删除云端</button>
      </div>
    </div>

    <SaveTimelineList
      v-else-if="viewMode === 'timeline'"
      :configured="configured"
      :groups="timelineGroups"
      :loading="loadingTimeline"
      @restore="(s) => emit('restore', s)"
      @delete="(s, both) => emit('delete', s, both)"
    />

    <template v-else>
      <div class="kt-bar kt-border hidden grid-cols-[140px_1fr_80px_225px] gap-2 md:grid border-b px-4 py-2 text-xs font-medium kt-text-sec">
        <span>备份时间</span>
        <span>备注</span>
        <span>大小</span>
        <span class="text-right">操作</span>
      </div>

      <div v-if="loading" class="flex items-center justify-center py-12 text-xs text-zinc-500">
        <Loader2 class="mr-2 h-4 w-4 animate-spin" />
        <span>加载存档快照...</span>
      </div>

      <div v-else-if="backups.length === 0" class="flex flex-col items-center justify-center py-12 text-center text-xs text-zinc-400">
        <Archive class="h-8 w-8 opacity-50" :stroke-width="1.5" />
        <p class="mt-2">当前游戏还没有本地存档快照</p>
      </div>

      <div v-else class="divide-y divide-[var(--border-subtle)]">
        <div
          v-for="snap in backups"
          :key="snap.id"
          class="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] md:grid-cols-[140px_1fr_80px_225px] items-center gap-2 px-4 py-2.5 text-xs"
        >
          <span class="truncate font-mono tabular-nums text-zinc-500">
            {{ formatBackupTime(snap.created_at) || snap.id }}
          </span>
          <span class="truncate">
            {{ snap.note || (snap.auto ? '自动备份' : '手动备份') }}
          </span>
          <span class="font-mono tabular-nums text-zinc-500">
            {{ formatSize(snap.zip_size ?? snap.size_bytes ?? snap.raw_size) }}
          </span>
          <div class="flex flex-wrap items-center justify-end gap-1.5">
            <button
              type="button"
              class="kt-border inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] hover:bg-[var(--bg-hover)]"
              @click="emit('restore', snap)"
            >
              <RotateCcw class="h-3 w-3" />
              <span>还原</span>
            </button>
            <SaveDeleteActions :configured="configured" @delete="both => emit('delete', snap, both)" />
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
