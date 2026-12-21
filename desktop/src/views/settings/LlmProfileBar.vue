<script setup lang="ts">
import { Plus, Trash2 } from 'lucide-vue-next'
import type { LlmProfile } from '@/api/system'

defineProps<{
  profiles: LlmProfile[]
  editingId: string
  activeId: string
  profileBusy: boolean
}>()

const emit = defineEmits<{
  createNew: []
  select: [profile: LlmProfile]
  activate: [profile: LlmProfile]
  delete: [profile: LlmProfile]
}>()
</script>

<template>
  <div class="kt-surface kt-border space-y-3 rounded-xl border p-4">
    <div class="flex items-center justify-between gap-2">
      <div>
        <h3 class="text-sm font-semibold">多模型方案 ({{ profiles.length }})</h3>
        <p class="text-xs text-zinc-500">可同时保存主力模型、低价快模型与本地离线模型，一键切换或设为防风控备用</p>
      </div>
      <button
        type="button"
        class="kt-border inline-flex shrink-0 items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
        @click="emit('createNew')"
      >
        <Plus class="h-3.5 w-3.5" />
        <span>新增方案</span>
      </button>
    </div>

    <div class="flex flex-wrap gap-2">
      <div
        v-for="p in profiles"
        :key="p.id"
        class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition-colors"
        :class="
          editingId === p.id
            ? 'border-[var(--accent)] bg-[var(--accent)]/10 text-[var(--accent)]'
            : 'kt-border hover:bg-[var(--bg-hover)]'
        "
      >
        <button type="button" class="flex items-center gap-1.5" @click="emit('select', p)">
          <span class="font-medium">{{ p.name }}</span>
          <span class="font-mono text-[11px] opacity-70">{{ p.model }}</span>
        </button>

        <span
          v-if="activeId === p.id"
          class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-400"
        >
          当前主力
        </span>
        <button
          v-else
          type="button"
          :disabled="profileBusy"
          title="设为主力模型"
          class="rounded px-1.5 py-0.5 text-[10px] kt-text-sec hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          @click="emit('activate', p)"
        >
          启用
        </button>

        <button
          v-if="profiles.length > 1"
          type="button"
          :disabled="profileBusy"
          title="删除方案"
          class="rounded p-0.5 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
          @click="emit('delete', p)"
        >
          <Trash2 class="h-3 w-3" />
        </button>
      </div>
    </div>
  </div>
</template>
