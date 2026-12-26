<script setup lang="ts">
import { Archive, CloudOff, Loader2, RotateCcw, Trash2 } from 'lucide-vue-next'
import type { SaveTimelineGroup } from '@/api/libraryOrg'
import type { SaveBackupItem } from '@/api/system'
import SaveTimelineList from '@/components/SaveTimelineList.vue'

defineProps<{
  backups: SaveBackupItem[]
  loading: boolean
  viewMode: 'list' | 'timeline'
  restoreMode: 'merge' | 'replace'
  rootSaveScope?: boolean
  timelineGroups: SaveTimelineGroup[]
  loadingTimeline: boolean
}>()

const emit = defineEmits<{
  'update:viewMode': [mode: 'list' | 'timeline']
  'update:restoreMode': [mode: 'merge' | 'replace']
  restore: [snap: SaveBackupItem]
  delete: [snap: SaveBackupItem, syncDelete?: boolean]
}>()

function formatSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '--'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function formatBackupTime(val?: number | string): string {
  if (val === undefined || val === null || val === '') return '--'
  const num = typeof val === 'number' ? val : /^\d{9,13}$/.test(String(val).trim()) ? Number(val) : NaN
  if (Number.isFinite(num)) {
    const ms = num < 1e12 ? num * 1000 : num
    const d = new Date(ms)
    if (!Number.isNaN(d.getTime())) {
      const p = (n: number) => String(n).padStart(2, '0')
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
    }
  }
  return String(val)
}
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
      </div>
      <div class="flex items-center gap-2">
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

    <p v-if="rootSaveScope" class="kt-text-sec px-4 py-2 text-xs">
      游戏根目录仅允许合并还原顶层存档。完整替换请先选择独立存档目录。
    </p>

    <SaveTimelineList
      v-if="viewMode === 'timeline'"
      :groups="timelineGroups"
      :loading="loadingTimeline"
      @restore="(s) => emit('restore', s)"
      @delete="(s) => emit('delete', s)"
    />

    <template v-else>
      <div class="kt-bar kt-border grid grid-cols-[150px_1fr_90px_130px] border-b px-4 py-2 text-xs font-medium kt-text-sec">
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
          class="grid grid-cols-[150px_1fr_90px_130px] items-center gap-2 px-4 py-2.5 text-xs"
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
          <div class="flex items-center justify-end gap-1.5">
            <button
              type="button"
              class="kt-border inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] hover:bg-[var(--bg-hover)]"
              @click="emit('restore', snap)"
            >
              <RotateCcw class="h-3 w-3" />
              <span>还原</span>
            </button>
            <button
              type="button"
              class="kt-text-sec rounded-md p-1 hover:text-[var(--accent)]"
              title="同步删除本地与 WebDAV 快照"
              aria-label="同步删除本地与 WebDAV 快照"
              @click="emit('delete', snap, true)"
            >
              <CloudOff class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              class="rounded-md p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
              title="仅删除本地快照"
              @click="emit('delete', snap)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
