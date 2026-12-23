import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastType = 'info' | 'success' | 'error'

export interface ToastAction {
  label: string
  onClick: () => void
}

export interface ToastItem {
  id: number
  type: ToastType
  message: string
  action?: ToastAction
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

  function push(
    message: string,
    type: ToastType = 'info',
    durationMs = 3200,
    action?: ToastAction
  ) {
    const id = seq++
    items.value.push({ id, type, message, action })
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

  function error(message: string, opts?: { durationMs?: number; action?: ToastAction }) {
    const ms = opts?.durationMs ?? (opts?.action ? 9000 : 4800)
    push(message, 'error', ms, opts?.action)
  }

  function info(message: string, opts?: { durationMs?: number; action?: ToastAction }) {
    push(message, 'info', opts?.durationMs ?? 3200, opts?.action)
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
