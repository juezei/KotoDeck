<script setup lang="ts">
import { Loader2, Play, Plug, RotateCcw, Unplug } from 'lucide-vue-next'

defineProps<{
  mountError: string
  busyAction: string | null
  hasSnapshots: boolean
  canApply: boolean
  canMount: boolean
  isStored: boolean
  isMounted: boolean
  zeroMatchImport: boolean
}>()

const emit = defineEmits<{
  apply: [autoMount: boolean]
  mount: []
  unmount: []
  rollback: []
  launch: []
}>()
</script>

<template>
  <!-- 挂载失败错误区（可重试或回滚） -->
  <div
    v-if="mountError && canMount"
    class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-xs text-rose-700 dark:text-rose-300"
  >
    <span>挂载失败：{{ mountError }}</span>
    <div class="flex items-center gap-2">
      <button
        type="button"
        :disabled="busyAction !== null"
        class="rounded-md bg-rose-600 px-3 py-1 font-medium text-white hover:bg-rose-500"
        @click="emit('mount')"
      >
        重试挂载
      </button>
      <button
        v-if="hasSnapshots"
        type="button"
        :disabled="busyAction !== null"
        class="rounded-md border border-rose-500/40 px-3 py-1 font-medium hover:bg-rose-500/10"
        @click="emit('rollback')"
      >
        回滚词库快照
      </button>
    </div>
  </div>

  <!-- 主操作栏：应用 / 挂载 / 切回原版 / 启动 / 撤销回滚 -->
  <div class="kt-surface kt-border flex flex-wrap items-center justify-between gap-2 rounded-xl border p-4">
    <div class="flex flex-wrap items-center gap-2">
      <button
        type="button"
        :disabled="!canApply"
        class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium disabled:opacity-40"
        @click="emit('apply', canMount)"
      >
        <Loader2 v-if="busyAction === 'apply'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ canMount ? '应用词典并挂载' : '确认导入词库' }}</span>
      </button>

      <button
        v-if="canMount"
        type="button"
        :disabled="!canApply"
        class="kt-border rounded-lg border px-3 py-2 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-40"
        @click="emit('apply', false)"
      >
        仅导入词库
      </button>

      <button
        v-if="canMount && isStored && !isMounted"
        type="button"
        :disabled="busyAction !== null || zeroMatchImport"
        class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 px-3 py-2 text-xs font-medium text-emerald-600 hover:bg-emerald-500/10 disabled:opacity-40 dark:text-emerald-400"
        @click="emit('mount')"
      >
        <Plug class="h-3.5 w-3.5" />
        <span>重新启用挂载</span>
      </button>

      <button
        v-if="canMount && isMounted"
        type="button"
        :disabled="busyAction !== null"
        class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 px-3 py-2 text-xs font-medium text-rose-600 hover:bg-rose-500/10 disabled:opacity-40 dark:text-rose-400"
        @click="emit('unmount')"
      >
        <Unplug class="h-3.5 w-3.5" />
        <span>卸载切回原版</span>
      </button>

      <button
        v-if="hasSnapshots"
        type="button"
        :disabled="busyAction !== null"
        class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-40"
        @click="emit('rollback')"
      >
        <RotateCcw class="h-3.5 w-3.5" />
        <span>撤销上次导入</span>
      </button>
    </div>

    <button
      type="button"
      :disabled="busyAction !== null"
      class="kt-play-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium disabled:opacity-50"
      @click="emit('launch')"
    >
      <Play class="h-3.5 w-3.5" />
      <span>启动游戏</span>
    </button>
  </div>
</template>
