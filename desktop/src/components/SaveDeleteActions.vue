<script setup lang="ts">
import { CloudOff, Trash2 } from 'lucide-vue-next'

defineProps<{ configured?: boolean; disabled?: boolean }>()
const emit = defineEmits<{ delete: [both: boolean] }>()
</script>

<template>
  <button
    v-if="configured"
    type="button"
    :disabled="disabled"
    class="kt-text-sec inline-flex items-center gap-1 rounded p-1 text-[11px] hover:text-[var(--rose)] disabled:opacity-50"
    title="同步删除本地与 WebDAV 快照"
    aria-label="同步删除本地与 WebDAV 快照"
    @click="emit('delete', true)"
  >
    <CloudOff class="h-3.5 w-3.5" />同步删除
  </button>
  <button
    type="button"
    :disabled="disabled"
    class="kt-text-sec inline-flex items-center gap-1 rounded p-1 text-[11px] hover:text-[var(--rose)] disabled:opacity-50"
    title="仅删除本地快照"
    aria-label="仅删除本地快照"
    @click="emit('delete', false)"
  >
    <Trash2 class="h-3.5 w-3.5" />仅删本地
  </button>
</template>
