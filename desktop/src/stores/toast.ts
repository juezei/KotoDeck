import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastType = 'info' | 'success' | 'error'

export interface ToastItem {
  id: number
  type: ToastType
  message: string
}

export interface ConfirmOptions {
  title: string
  message: string
  confirmText?: string
  cancelText?: string
  danger?: boolean
}

let seq = 1

export const useToastStore = defineStore('toast', () => {
  const items = ref<ToastItem[]>([])
  const confirmState = ref<(ConfirmOptions & { resolve: (v: boolean) => void }) | null>(null)

  function push(message: string, type: ToastType = 'info', durationMs = 3200) {
    const id = seq++
    items.value.push({ id, type, message })
    if (durationMs > 0) {
      window.setTimeout(() => remove(id), durationMs)
    }
  }

  function remove(id: number) {
    items.value = items.value.filter((x) => x.id !== id)
  }

  function success(message: string) {
    push(message, 'success')
  }

  function error(message: string) {
    push(message, 'error', 4800)
  }

  function info(message: string) {
    push(message, 'info')
  }

  function confirm(opts: ConfirmOptions): Promise<boolean> {
    return new Promise((resolve) => {
      confirmState.value = { ...opts, resolve }
    })
  }

  function resolveConfirm(val: boolean) {
    const cur = confirmState.value
    confirmState.value = null
    cur?.resolve(val)
  }

  return {
    items,
    confirmState,
    push,
    remove,
    success,
    error,
    info,
    confirm,
    resolveConfirm,
  }
})
