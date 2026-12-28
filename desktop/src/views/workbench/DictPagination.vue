<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{
  buffered: number
  total: number
  startPage: number
  loadedEndPage: number
  totalPages: number
  hasMoreAfter: boolean
  loading: boolean
}>()
const pageSize = defineModel<number>({ required: true })
const emit = defineEmits<{ page: [number] }>()
const jumpPageInput = ref('')

function handleJumpPage() {
  const requested = Number.parseInt(jumpPageInput.value, 10)
  if (!Number.isFinite(requested)) return
  jumpPageInput.value = ''
  emit('page', Math.min(props.totalPages, Math.max(1, requested)))
}
</script>

<template>
  <div class="kt-text-sec flex flex-wrap items-center justify-between gap-2 text-xs">
    <span class="font-mono tabular-nums">
      虚拟列表已缓冲 {{ buffered.toLocaleString() }} 条 · 共 {{ total.toLocaleString() }} 条
    </span>
    <div class="flex flex-wrap items-center gap-2">
      <select
        v-model.number="pageSize"
        aria-label="每页条数"
        class="kt-elevated kt-border rounded-lg border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
      >
        <option :value="50">50 条/批</option>
        <option :value="100">100 条/批</option>
        <option :value="200">200 条/批</option>
      </select>
      <button
        type="button"
        :disabled="startPage <= 1 || loading"
        class="kt-border rounded-lg border px-2.5 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
        @click="emit('page', startPage - 1)"
      >
        上一批
      </button>
      <span class="font-mono tabular-nums">
        批次 {{ startPage }}<template v-if="loadedEndPage > startPage">–{{ loadedEndPage }}</template> / {{ totalPages }}
      </span>
      <button
        type="button"
        :disabled="!hasMoreAfter || loading"
        class="kt-border rounded-lg border px-2.5 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
        @click="emit('page', loadedEndPage + 1)"
      >
        下一批
      </button>
      <form class="flex items-center gap-1" @submit.prevent="handleJumpPage">
        <input
          v-model="jumpPageInput"
          type="number"
          :min="1"
          :max="totalPages"
          placeholder="页码"
          class="kt-elevated kt-border w-16 rounded-lg border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
        />
        <button
          type="submit"
          :disabled="loading || !jumpPageInput"
          class="kt-border rounded-lg border px-2 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
        >
          跳转
        </button>
      </form>
    </div>
  </div>
</template>
