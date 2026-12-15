<script setup lang="ts">
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-vue-next'
import { useToastStore } from '@/stores/toast'

const toast = useToastStore()
</script>

<template>
  <!-- 右上角轻提示堆栈 -->
  <div class="pointer-events-none fixed top-4 right-4 z-50 flex w-80 flex-col gap-2">
    <div
      v-for="item in toast.items"
      :key="item.id"
      class="pointer-events-auto flex items-start gap-2.5 rounded-xl border bg-white p-3 text-sm shadow-sm dark:bg-zinc-900"
      :class="{
        'border-emerald-500/30 text-emerald-700 dark:text-emerald-300': item.type === 'success',
        'border-rose-500/30 text-rose-700 dark:text-rose-300': item.type === 'error',
        'border-zinc-200 text-zinc-800 dark:border-white/10 dark:text-zinc-200': item.type === 'info',
      }"
    >
      <CheckCircle2 v-if="item.type === 'success'" class="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
      <AlertCircle v-else-if="item.type === 'error'" class="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
      <Info v-else class="mt-0.5 h-4 w-4 shrink-0 text-indigo-500" />
      <span class="min-w-0 flex-1 break-words leading-snug">{{ item.message }}</span>
      <button
        type="button"
        class="shrink-0 text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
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
    <div class="w-full max-w-md rounded-xl border border-zinc-200 bg-white p-5 shadow-lg dark:border-white/10 dark:bg-zinc-900">
      <h3 class="text-base font-semibold text-zinc-900 dark:text-zinc-100">
        {{ toast.confirmState.title }}
      </h3>
      <p class="mt-2 whitespace-pre-line text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
        {{ toast.confirmState.message }}
      </p>
      <div class="mt-5 flex justify-end gap-2">
        <button
          type="button"
          class="rounded-lg border border-zinc-200 px-3.5 py-1.5 text-sm text-zinc-700 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="toast.resolveConfirm(false)"
        >
          {{ toast.confirmState.cancelText || '取消' }}
        </button>
        <button
          type="button"
          class="rounded-lg px-3.5 py-1.5 text-sm font-medium text-white"
          :class="
            toast.confirmState.danger
              ? 'bg-rose-600 hover:bg-rose-500'
              : 'bg-indigo-600 hover:bg-indigo-500'
          "
          @click="toast.resolveConfirm(true)"
        >
          {{ toast.confirmState.confirmText || '确认' }}
        </button>
      </div>
    </div>
  </div>
</template>
