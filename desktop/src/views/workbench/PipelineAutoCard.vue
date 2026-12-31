<script setup lang="ts">
import { computed } from 'vue'
import type { TranslationScope } from '@/api/workbench'
import { scopeLabels } from './translationScope'
import { Loader2, Play, Sparkles, Square, UserCheck } from 'lucide-vue-next'
import { getTaskPercent, getTaskProgressDetail, type getProjectCapabilities, type TaskItem } from '@/api/projects'
import type { TaskCompletionReport } from '@/api/taskReport'
import TaskReportSummary from '@/components/TaskReportSummary.vue'

const props = defineProps<{
  caps: ReturnType<typeof getProjectCapabilities>
  totalLines?: number
  lastExtractAt?: number
  mountOnPartialFailure: boolean
  busyStep: string | null
  activeTask: TaskItem | null
  activeReport: TaskCompletionReport
  scope?: TranslationScope
  translationBlock?: string
  retranslationBlock?: string
  logs: string[]
}>()

const autoDisabledReason = computed(() => {
  if (!props.caps.canMount) return '当前引擎暂不支持运行期挂载，无法执行全自动流水线'
  if (props.caps.comparisonUnknown && !props.totalLines) return '暂无可翻译原文'
  if (props.lastExtractAt && !props.totalLines) return '上次提取结果为 0 句，请确认游戏目录和引擎后重新提取'
  return ''
})
const canRunAutoPipeline = computed(() => !autoDisabledReason.value)
const canPreserveRetranslate = computed(() => !props.retranslationBlock && props.caps.canStaticExtract && Number(props.totalLines ?? 0) > 0)

const emit = defineEmits<{
  'update:mountOnPartialFailure': [val: boolean]
  'cancel-active': []
  'open-preserve-names': []
  'run-auto': []
  'retry-failed': []
  'continue-mount': []
}>()
</script>

<template>
  <!-- 一键全自动流水线 + 实时日志 -->
  <div class="kt-surface kt-border rounded-xl border p-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h3 class="text-sm font-semibold">全自动流水线</h3>
        <p class="kt-text-sec mt-0.5 text-xs">
          {{
            canRunAutoPipeline
              ? '静态提取 → 人设与术语 → ' + scopeLabels[scope ?? 'missing'] + ' → 非侵入式挂载'
              : autoDisabledReason
          }}
        </p>
        <label
          v-if="canRunAutoPipeline"
          class="kt-text-sec mt-2 inline-flex cursor-pointer items-center gap-1.5 text-xs"
        >
          <input
            :checked="mountOnPartialFailure"
            type="checkbox"
            class="accent-[var(--accent)]"
            @change="emit('update:mountOnPartialFailure', ($event.target as HTMLInputElement).checked)"
          />
          <span>部分失败后仍自动挂载（取消勾选则在有失败句时暂停挂载，等待确认）</span>
        </label>
      </div>
      <div class="flex items-center gap-2">
        <button
          v-if="activeTask?.status === 'running'"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--rose)]/35 px-3.5 py-2 text-sm text-[var(--rose)] hover:bg-[var(--rose)]/10"
          @click="emit('cancel-active')"
        >
          <Square class="h-3.5 w-3.5" />
          <span>停止任务</span>
        </button>
        <button
          type="button"
          :disabled="busyStep !== null || activeTask?.status === 'running' || activeTask?.status === 'queued' || !canPreserveRetranslate"
          :title="canPreserveRetranslate ? '' : retranslationBlock || '请先提取到可翻译文本后再执行保留旧人名重译'"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/40 px-3.5 py-2 text-sm font-medium text-[var(--accent)] hover:bg-[var(--accent)]/12 disabled:cursor-not-allowed disabled:opacity-50"
          @click="emit('open-preserve-names')"
        >
          <UserCheck class="h-4 w-4" />
          <span>保留旧人名重译</span>
        </button>
        <button
          type="button"
          :disabled="busyStep !== null || activeTask?.status === 'running' || activeTask?.status === 'queued' || !canRunAutoPipeline"
          :title="autoDisabledReason"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50"
          @click="emit('run-auto')"
        >
          <Sparkles v-if="busyStep !== 'auto'" class="h-4 w-4" />
          <Loader2 v-else class="h-4 w-4 animate-spin" />
          <span>{{ canRunAutoPipeline ? '一键全自动流水线' : '暂不支持全自动流水线' }}</span>
        </button>
      </div>
    </div>

    <!-- 实时进度条 -->
    <div v-if="activeTask" class="mt-4 space-y-1.5">
      <div class="flex items-center justify-between text-xs">
        <span class="kt-text-sec">
          {{ getTaskProgressDetail(activeTask) || activeTask.title || activeTask.status }}
        </span>
        <span class="kt-text-muted font-mono tabular-nums">
          {{ getTaskPercent(activeTask) }}%
        </span>
      </div>
      <div class="kt-elevated h-1.5 w-full overflow-hidden rounded-full">
        <div
          class="h-full rounded-full bg-[var(--accent)] transition-all"
          :style="{ width: `${getTaskPercent(activeTask)}%` }"
        />
      </div>
    </div>

    <!-- 统一完成报告（与任务中心一致） -->
    <TaskReportSummary
      v-if="activeReport.hasReport"
      :report="caps.canMount ? activeReport : { ...activeReport, canContinueMount: false, canRetryFailed: !translationBlock && activeReport.canRetryFailed }"
      :retrying="busyStep === 'retry'"
      :mounting="busyStep === 'mount'"
      @retry-failed="emit('retry-failed')"
      @continue-mount="emit('continue-mount')"
    />

    <!-- 实时滚动日志框 -->
    <div class="kt-elevated kt-border kt-text-sec mt-4 h-44 overflow-y-auto rounded-lg border p-3 font-mono text-xs leading-relaxed">
      <div v-if="logs.length === 0" class="kt-text-muted flex h-full items-center justify-center">
        <Play class="mr-1.5 h-3.5 w-3.5" />
        <span>点击上方步骤开始任务，实时日志将显示在这里</span>
      </div>
      <div v-for="(line, i) in logs" :key="i" class="break-all">
        {{ line }}
      </div>
    </div>
  </div>
</template>
