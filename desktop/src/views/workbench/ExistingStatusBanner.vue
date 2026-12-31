<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info, Sparkles } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { getProjectCapabilities, getProjectDisplayTitle } from '@/api/projects'

defineProps<{
  project: ProjectSummary
  activeVersionLabel: string
  cacheSize: number
  isStored: boolean
  isMounted: boolean
  isDisplayVerified: boolean
  canMount: boolean
  isUnity: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  (e: 'switchToAutonomous'): void
  (e: 'toggleVerified'): void
}>()
</script>

<template>
  <div class="kt-surface kt-border rounded-xl border p-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <div class="flex flex-wrap items-center gap-2 text-sm font-semibold">
          <span>目标游戏：{{ getProjectDisplayTitle(project) }}</span>
          <span class="rounded bg-[var(--accent)]/12 px-2 py-0.5 font-mono text-[11px] text-[var(--accent)]">
            {{ activeVersionLabel }}
          </span>
          <span class="kt-elevated rounded px-2 py-0.5 font-mono text-[11px] kt-text-sec">
            {{ project.engine }}
          </span>
        </div>
        <p v-if="canMount" class="kt-text-sec text-xs">
          导入后可在「校对工作台」逐句编辑，也可切换至「自主翻译」补译或全量重译。
        </p>
      </div>

      <button
        type="button"
        class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs kt-text-sec hover:bg-[var(--bg-hover)]"
        @click="emit('switchToAutonomous')"
      >
        <Sparkles class="h-3.5 w-3.5 text-[var(--accent)]" />
        <span>按需开启补译（自主翻译）</span>
      </button>
    </div>

    <!-- 三项独立状态 -->
    <div class="mt-4 grid grid-cols-1 gap-2.5 md:grid-cols-3">
      <div class="kt-elevated kt-border flex items-center justify-between rounded-lg border px-3 py-2 text-xs">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isStored ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">词库已入库</span>
        </div>
        <span class="font-mono tabular-nums text-zinc-500" title="包含内置 UI 译文、已导入词典与人工修改">
          {{ isStored ? `${cacheSize} 条（含内置/已有）` : '未入库' }}
        </span>
      </div>

      <div v-if="canMount" class="kt-elevated kt-border flex items-center justify-between rounded-lg border px-3 py-2 text-xs">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isMounted ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">已生成挂载文件</span>
        </div>
        <span class="text-zinc-500">{{ isMounted ? '已生成' : '未挂载' }}</span>
      </div>

      <div v-if="canMount" class="kt-elevated kt-border flex items-center justify-between rounded-lg border px-3 py-2 text-xs">
        <div class="flex items-center gap-2">
          <CheckCircle2 class="h-4 w-4" :class="isDisplayVerified ? 'text-emerald-500' : 'text-zinc-300 dark:text-zinc-600'" />
          <span class="font-medium">已验证游戏内显示</span>
        </div>
        <button
          type="button"
          :disabled="!isMounted || busy"
          class="text-[var(--accent)] hover:underline disabled:opacity-40"
          @click="emit('toggleVerified')"
        >
          {{ isDisplayVerified ? '已确认' : '标记已验证' }}
        </button>
      </div>
    </div>

    <!-- 引擎专项提示 -->
    <div v-if="getProjectCapabilities(project).comparisonUnknown" class="kt-text-sec mt-3">中文未知 · 无法确认包内中文情况</div>
    <div
      v-else-if="!canMount"
      class="mt-3 flex items-center gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs text-sky-700 dark:text-sky-300"
    >
      <Info class="h-4 w-4 shrink-0" />
      <span v-if="project.engine === 'generic'">当前为 Generic 通用模式：支持游戏库管理、游玩计时、存档备份与局内 OCR，不支持自动挂载译文文件。</span>
      <span v-else>{{ getProjectCapabilities(project).drawerNotice }}</span>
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
