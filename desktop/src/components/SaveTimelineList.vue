<script setup lang="ts">
import { Clock, RotateCcw, Trash2 } from 'lucide-vue-next'
import type { SaveTimelineGroup, SaveTimelineItem } from '@/api/libraryOrg'

defineProps<{
  groups: SaveTimelineGroup[]
  loading: boolean
}>()

const emit = defineEmits<{
  (e: 'restore', item: SaveTimelineItem): void
  (e: 'delete', item: SaveTimelineItem): void
}>()

const kindLabels: Record<string, string> = {
  manual: '手动备份',
  auto_launch: '启动前自动',
  auto_exit: '退出后自动',
  safety: '恢复前安全备份',
  upgrade: '升级前自动',
  auto: '自动备份',
}

function fmtSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '--'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function fmtDelta(delta: number): string {
  if (!delta) return ''
  const sign = delta > 0 ? '+' : '-'
  return `${sign}${fmtSize(Math.abs(delta))}`
}
</script>

<template>
  <div class="p-4 text-xs">
    <div v-if="loading" class="py-10 text-center text-zinc-500">加载存档时间线...</div>
    <div v-else-if="groups.length === 0" class="py-10 text-center text-zinc-400">
      暂无存档时间线记录
    </div>
    <div v-else class="space-y-4">
      <div v-for="g in groups" :key="g.date" class="space-y-2">
        <div class="flex items-center gap-2 font-mono text-[11px] font-semibold text-zinc-500 dark:text-zinc-400">
          <Clock class="h-3.5 w-3.5 text-[var(--accent)]" />
          <span>{{ g.date }}</span>
          <span class="kt-elevated rounded px-1.5 py-0.5 text-[10px]">{{ g.count }} 条</span>
        </div>

        <div class="ml-1.5 space-y-2 border-l-2 border-[var(--accent)]/30 pl-4">
          <div
            v-for="item in g.items"
            :key="item.id"
            class="kt-elevated kt-border flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2"
          >
            <div class="min-w-0 flex-1 space-y-0.5">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-mono text-[11px] kt-text-sec">{{ item.time_str }}</span>
                <span class="rounded bg-[var(--accent)]/12 px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)]">
                  {{ kindLabels[item.kind] || item.kind }}
                </span>
                <span class="truncate font-medium">
                  {{ item.note || item.game_name || item.id }}
                </span>
              </div>
              <div class="flex flex-wrap items-center gap-2 font-mono text-[11px] text-zinc-400">
                <span>{{ fmtSize(Number(item.raw_size || item.zip_size || 0)) }}</span>
                <span
                  v-if="item.delta_bytes"
                  :class="item.delta_bytes > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400'"
                >
                  ({{ fmtDelta(item.delta_bytes) }})
                </span>
                <span v-if="item.game_version">v{{ item.game_version }}</span>
              </div>
            </div>

            <div class="flex items-center gap-1.5">
              <button
                type="button"
                class="kt-border inline-flex items-center gap-1 rounded border px-2 py-1 text-[11px] hover:bg-[var(--bg-hover)]"
                @click="emit('restore', item)"
              >
                <RotateCcw class="h-3 w-3" />
                <span>还原</span>
              </button>
              <button
                type="button"
                title="删除快照"
                class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
                @click="emit('delete', item)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
