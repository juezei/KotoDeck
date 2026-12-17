<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info, Sparkles } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { getProjectDisplayTitle } from '@/api/projects'

defineProps<{
  project: ProjectSummary
  activeVersionLabel: string
  cacheSize: number
  isStored: boolean
  isMounted: boolean
  isDisplayVerified: boolean
  isGeneric: boolean
  isUnity: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  (e: 'switchToAutonomous'): void
  (e: 'toggleVerified'): void
}>()
</script>

<template>
  <div class="rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <div class="flex flex-wrap items-center gap-2 text-sm font-semibold">
          <span>目标游戏：{{ getProjectDisplayTitle(project) }}</span>
          <span class="rounded bg-indigo-500/10 px-2 py-0.5 font-mono text-[11px] text-indigo-600 dark:text-indigo-300">
            {{ activeVersionLabel }}
          </span>
          <span class="rounded bg-zinc-100 px-2 py-0.5 font-mono text-[11px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300">
            {{ project.engine }}
          </span>
        </div>
        <p class="text-xs text-zinc-500 dark:text-zinc-400">
          无需配置 API Key 即可导入、挂载、启动与撤销。精修包模式下运行期漏句不会自动请求模型；如需补译请主动切换至「自主翻译」。
        </p>
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
        @click="emit('switchToAutonomous')"
      >
        <Sparkles class="h-3.5 w-3.5 text-indigo-500" />
        <span>按需开启补译（自主翻译）</span>
      </button>
    </div>

    <!-- 三项独立状态 -->
    <div class="mt-4 grid grid-cols-1 gap-2.5 md:grid-cols-3">
      <div class="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs dark:border-white/10 dark:bg-zinc-950">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isStored ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">已入库</span>
        </div>
        <span class="font-mono tabular-nums text-zinc-500">{{ isStored ? `${cacheSize} 条` : '未入库' }}</span>
      </div>

      <div class="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs dark:border-white/10 dark:bg-zinc-950">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isMounted ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">已生成挂载文件</span>
        </div>
        <span class="text-zinc-500">{{ isMounted ? '已生成' : '未挂载' }}</span>
      </div>

      <div class="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs dark:border-white/10 dark:bg-zinc-950">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isDisplayVerified ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">已验证游戏内显示</span>
        </div>
        <button
          type="button"
          :disabled="!isMounted || busy"
          class="text-indigo-600 hover:underline disabled:opacity-40 dark:text-indigo-400"
          @click="emit('toggleVerified')"
        >
          {{ isDisplayVerified ? '已确认' : '标记已验证' }}
        </button>
      </div>
    </div>

    <!-- 引擎专项提示 -->
    <div
      v-if="isGeneric"
      class="mt-3 flex items-center gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs text-sky-700 dark:text-sky-300"
    >
      <Info class="h-4 w-4 shrink-0" />
      <span>当前为 Generic 通用模式：支持游戏库管理、游玩计时、存档备份与局内 OCR，不支持自动挂载译文文件。</span>
    </div>
    <div
      v-else-if="isUnity"
      class="mt-3 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300"
    >
      <AlertTriangle class="h-4 w-4 shrink-0" />
      <span>Unity 引擎挂载依赖游戏目录下的 BepInEx 与 XUnity.AutoTranslator 插件环境，请确认插件已就绪。</span>
    </div>
  </div>
</template>
