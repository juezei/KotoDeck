<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-vue-next'

export interface UnityEnvInfo {
  backend: string
  arch: string
  backend_label: string
  bepinex_installed: boolean
  xunity_installed: boolean
  xunity_mode: string
  ready_for_runtime_hook: boolean
  recommended_bepinex: string
  recommended_xunity: string
  steps: string[]
  warning: string
}

defineProps<{ env: UnityEnvInfo }>()
const emit = defineEmits<{ (e: 'dismiss'): void }>()
</script>

<template>
  <div
    class="rounded-xl border p-4 text-xs"
    :class="
      env.ready_for_runtime_hook
        ? 'border-[var(--emerald)]/30 bg-[var(--emerald)]/8'
        : 'border-[var(--amber)]/35 bg-[var(--amber)]/10'
    "
  >
    <div class="flex items-start justify-between gap-3">
      <div class="flex items-start gap-2">
        <CheckCircle2
          v-if="env.ready_for_runtime_hook"
          class="mt-0.5 h-4 w-4 shrink-0 text-[var(--emerald)]"
        />
        <AlertTriangle
          v-else
          class="mt-0.5 h-4 w-4 shrink-0 text-[var(--amber)]"
        />
        <div class="space-y-1.5">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-semibold text-[var(--text-primary)]">
              Unity 运行环境检测：{{ env.backend_label }}
            </span>
            <span
              class="rounded px-1.5 py-0.5 font-mono text-[10px]"
              :class="
                env.bepinex_installed
                  ? 'bg-[var(--emerald)]/15 text-[var(--emerald)]'
                  : 'bg-[var(--rose)]/15 text-[var(--rose)]'
              "
            >
              BepInEx：{{ env.bepinex_installed ? '已就绪' : '未安装' }}
            </span>
            <span
              class="rounded px-1.5 py-0.5 font-mono text-[10px]"
              :class="
                env.xunity_installed
                  ? 'bg-[var(--emerald)]/15 text-[var(--emerald)]'
                  : 'bg-[var(--rose)]/15 text-[var(--rose)]'
              "
            >
              XUnity：{{ env.xunity_installed ? `已就绪 (${env.xunity_mode})` : '未安装' }}
            </span>
          </div>

          <p v-if="env.warning" class="kt-text-sec leading-relaxed">
            {{ env.warning }}
          </p>

          <div
            v-if="!env.ready_for_runtime_hook && env.steps.length"
            class="kt-surface kt-border mt-2 space-y-1.5 rounded-lg border p-3"
          >
            <div class="flex items-center gap-1.5 font-medium text-[var(--text-primary)]">
              <Info class="h-3.5 w-3.5 text-[var(--accent)]" />
              <span>推荐搭配与安装步骤</span>
            </div>
            <div class="kt-text-sec flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px]">
              <span>框架：{{ env.recommended_bepinex }}</span>
              <span>插件：{{ env.recommended_xunity }}</span>
            </div>
            <ol class="kt-text-sec list-decimal space-y-1 pl-4 leading-relaxed">
              <li v-for="(step, idx) in env.steps" :key="idx">
                {{ step }}
              </li>
            </ol>
          </div>
        </div>
      </div>

      <button
        type="button"
        class="kt-text-muted shrink-0 rounded p-1 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        title="关闭提示"
        @click="emit('dismiss')"
      >
        <X class="h-3.5 w-3.5" />
      </button>
    </div>
  </div>
</template>
