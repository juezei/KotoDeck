<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-vue-next'
import { useToastStore } from '@/stores/toast'

const toast = useToastStore()

function onKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && toast.confirmState) {
    ev.preventDefault()
    ev.stopPropagation()
    toast.resolveConfirm(false)
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <!-- 右上角轻提示堆栈 -->
  <div class="pointer-events-none fixed top-4 right-4 z-50 flex w-88 flex-col gap-2">
    <div
      v-for="item in toast.items"
      :key="item.id"
      class="kt-surface pointer-events-auto flex items-start gap-2.5 rounded-xl border p-3 text-sm shadow-sm"
      :class="{
        'border-[var(--emerald)]/35 text-[var(--emerald)]': item.type === 'success',
        'border-[var(--rose)]/35 text-[var(--rose)]': item.type === 'error',
        'kt-border': item.type === 'info',
      }"
    >
      <CheckCircle2 v-if="item.type === 'success'" class="mt-0.5 h-4 w-4 shrink-0 text-[var(--emerald)]" />
      <AlertCircle v-else-if="item.type === 'error'" class="mt-0.5 h-4 w-4 shrink-0 text-[var(--rose)]" />
      <Info v-else class="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent)]" />
      <div class="min-w-0 flex-1 space-y-1.5">
        <span class="block break-words leading-snug">{{ item.message }}</span>
        <button
          v-if="item.action"
          type="button"
          class="inline-flex items-center rounded-md border border-current/35 px-2 py-0.5 text-xs font-medium transition-colors hover:bg-current/10"
          @click="item.action.onClick(); toast.remove(item.id)"
        >
          {{ item.action.label }}
        </button>
      </div>
      <button
        type="button"
        class="kt-text-muted shrink-0 hover:text-[var(--text-primary)]"
        @click="toast.remove(item.id)"
      >
        <X class="h-4 w-4" />
      </button>
    </div>
  </div>

  <!-- 全局确认弹窗（禁止原生 confirm） -->
  <div
    v-if="toast.confirmState"
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
    @click.self="toast.resolveConfirm(false)"
  >
    <div class="kt-surface kt-border w-full max-w-md rounded-xl border p-5 shadow-lg">
      <h3 class="text-base font-semibold">
        {{ toast.confirmState.title }}
      </h3>
      <p class="kt-text-sec mt-2 whitespace-pre-line text-sm leading-relaxed">
        {{ toast.confirmState.message }}
      </p>
      <div class="mt-5 flex justify-end gap-2">
        <button
          type="button"
          class="kt-border kt-text-sec rounded-lg border px-3.5 py-1.5 text-sm hover:bg-[var(--bg-hover)]"
          @click="toast.resolveConfirm(false)"
        >
          {{ toast.confirmState.cancelText || '取消' }}
        </button>
        <button
          type="button"
          class="rounded-lg px-3.5 py-1.5 text-sm font-medium"
          :class="
            toast.confirmState.danger
              ? 'bg-[var(--rose)] text-white hover:brightness-110'
              : 'kt-accent-btn'
          "
          @click="toast.resolveConfirm(true)"
        >
          {{ toast.confirmState.confirmText || '确认' }}
        </button>
      </div>
    </div>
  </div>
</template>
