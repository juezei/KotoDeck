<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ArrowRight, CheckCircle2, FileJson, Loader2, Play, Sparkles, Square, UserCheck } from 'lucide-vue-next'
import { getProjectTotalLines, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import BudgetEstimateCard from '@/views/workbench/BudgetEstimateCard.vue'
import ExistingTranslationPanel from '@/views/workbench/ExistingTranslationPanel.vue'
import PreserveNamesModal from '@/views/workbench/PreserveNamesModal.vue'
import QualityControlsCard from '@/views/workbench/QualityControlsCard.vue'
import TranslationPacksManager from '@/views/workbench/TranslationPacksManager.vue'
import {
  cancelTask,
  getTaskFailureSummary,
  getTaskPercent,
  getTaskProgressDetail,
  isTaskPartialFailure,
  mountProject,
  unmountProject,
  type TaskItem,
} from '@/api/projects'
import {
  extractProject,
  startAutoPipeline,
  startRetranslate,
  startTranslate,
  subscribeTaskStream,
} from '@/api/workbench'
import { buildTaskCompletionReport } from '@/api/taskReport'
import TaskReportSummary from '@/components/TaskReportSummary.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const workMode = ref<'existing' | 'autonomous'>(
  props.project.translation_mode === 'pack_only' ? 'existing' : 'autonomous'
)
const busyStep = ref<string | null>(null)
const mountOnPartialFailure = ref(false)
const budgetLimitCny = ref(0)
const stylePreset = ref('default')
const showPreserveNames = ref(false)
const activeTask = ref<TaskItem | null>(null)
const logs = ref<string[]>([])
let unsub: (() => void) | null = null

const activeReport = computed(() => buildTaskCompletionReport(activeTask.value))

const totalLines = computed(() => getProjectTotalLines(props.project))
const translatedLines = computed(() => getProjectTranslatedLines(props.project))
const progressPct = computed(() => {
  if (!totalLines.value) return 0
  return Math.min(100, Math.round((translatedLines.value / totalLines.value) * 100))
})

function appendLog(msg: string) {
  const ts = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  logs.value.push(`[${ts}] ${msg}`)
  if (logs.value.length > 200) logs.value.shift()
}

function watchTask(taskId: string, label: string) {
  unsub?.()
  appendLog(`启动任务：${label} (${taskId.slice(0, 8)})`)
  unsub = subscribeTaskStream(
    taskId,
    (task) => {
      activeTask.value = task
      const detail = getTaskProgressDetail(task)
      const pct = getTaskPercent(task)
      const line = detail ? `${detail} (${pct}%)` : task.message || ''
      if (line) {
        const last = logs.value[logs.value.length - 1] || ''
        if (!last.endsWith(line)) {
          appendLog(line)
        }
      }
    },
    async (finalTask) => {
      activeTask.value = finalTask
      await app.refreshProjects()
      await app.refreshStatus()
      if (finalTask.status === 'done') {
        if (isTaskPartialFailure(finalTask)) {
          const detail = getTaskFailureSummary(finalTask) || '存在少量失败句，请查看质检/词典'
          appendLog(`${label} 部分完成（${detail}）`)
          toast.info(`${label} 部分完成（${detail}）`)
        } else {
          appendLog(`${label} 完成`)
          toast.success(`${label} 已完成`)
        }
      } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
        appendLog(`${label} 已取消`)
        toast.info(`${label} 已取消`)
      } else {
        appendLog(`失败：${finalTask.error || '未知错误'}`)
        toast.error(finalTask.error || `${label} 失败`)
      }
    }
  )
}

async function handleExtract() {
  busyStep.value = 'extract'
  try {
    const res = await extractProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    if (res.result?.skipped) {
      appendLog(String(res.result.reason || '当前游戏模式无需提取文本'))
    } else {
      const count = getProjectTotalLines(res.project)
      appendLog(
        `文本提取完成，共 ${count} 句（已保存至项目数据目录 dialogue_contexts.json / ui_texts.json；如需单文件词典可在「导出与存档」导出 MTool JSON）`
      )
    }
    toast.success('静态文本提取完成')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '提取失败')
  } finally {
    busyStep.value = null
  }
}

async function handleTranslate() {
  busyStep.value = 'translate'
  try {
    const payload: Record<string, unknown> = {}
    if (budgetLimitCny.value > 0) payload.budget_limit_cny = budgetLimitCny.value
    if (stylePreset.value !== 'default') payload.style_preset = stylePreset.value
    const res = await startTranslate(props.project.id, payload)
    watchTask(res.task_id, '智能翻译')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动翻译失败')
  } finally {
    busyStep.value = null
  }
}

async function handleToggleMount() {
  busyStep.value = 'mount'
  try {
    const res = props.project.hook_installed
      ? await unmountProject(props.project.id)
      : await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const msg = res.project?.hook_installed ? '已挂载汉化补丁' : '已卸载还原游戏目录'
    appendLog(msg)
    toast.success(msg)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '挂载操作失败')
  } finally {
    busyStep.value = null
  }
}

async function handleAutoPipeline() {
  busyStep.value = 'auto'
  try {
    const payload: Record<string, unknown> = {
      mount_on_partial_failure: mountOnPartialFailure.value,
    }
    if (budgetLimitCny.value > 0) {
      payload.budget_limit_cny = budgetLimitCny.value
    }
    if (stylePreset.value !== 'default') {
      payload.style_preset = stylePreset.value
    }
    const res = await startAutoPipeline(props.project.id, payload)
    watchTask(res.task_id, '一键全自动流水线')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动全自动流水线失败')
  } finally {
    busyStep.value = null
  }
}

async function handleRetryFailed() {
  busyStep.value = 'retry'
  try {
    const res = await startRetranslate(props.project.id, 'failed')
    watchTask(res.task_id, '仅重试失败项')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动失败重试失败')
  } finally {
    busyStep.value = null
  }
}

async function handleContinueMount() {
  busyStep.value = 'mount'
  try {
    const res = await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    appendLog('已手动完成挂载')
    toast.success('已挂载汉化补丁')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '挂载失败')
  } finally {
    busyStep.value = null
  }
}

async function handleCancelActive() {
  if (!activeTask.value?.id) return
  try {
    await cancelTask(activeTask.value.id)
    toast.info('已发送取消请求')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '取消任务失败')
  }
}

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="space-y-6">
    <!-- 并列入口：使用已有翻译 / 自主翻译 -->
    <div class="kt-bar kt-border flex flex-wrap items-center justify-between gap-2 rounded-xl border p-1.5">
      <div class="flex items-center gap-1.5">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition-colors"
          :class="
            workMode === 'existing'
              ? 'kt-surface text-[var(--accent)] shadow-xs'
              : 'kt-text-sec hover:text-[var(--text-primary)]'
          "
          @click="workMode = 'existing'"
        >
          <FileJson class="h-3.5 w-3.5" />
          <span>使用已有翻译</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition-colors"
          :class="
            workMode === 'autonomous'
              ? 'kt-surface text-[var(--accent)] shadow-xs'
              : 'kt-text-sec hover:text-[var(--text-primary)]'
          "
          @click="workMode = 'autonomous'"
        >
          <Sparkles class="h-3.5 w-3.5" />
          <span>自主翻译</span>
        </button>
      </div>
      <span class="kt-text-muted px-2 text-[11px]">
        {{ workMode === 'existing' ? '导入现成精修词典，无需配置 API Key' : '提取、调用模型翻译并挂载' }}
      </span>
    </div>

    <template v-if="workMode === 'existing'">
      <ExistingTranslationPanel
        :project="project"
        @switch-to-autonomous="workMode = 'autonomous'"
      />
      <TranslationPacksManager :project="project" />
    </template>

    <template v-else>
    <BudgetEstimateCard v-model="budgetLimitCny" :project-id="project.id" :refresh-key="totalLines" />
    <QualityControlsCard
      v-model="stylePreset"
      :project-id="project.id"
      :budget-limit-cny="budgetLimitCny"
      :disabled="busyStep !== null || activeTask?.status === 'running'"
      @started="watchTask"
    />

    <!-- 4 步横排流水线卡片 -->
    <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
      <!-- 1. 识别 -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
        <div>
          <div class="kt-text-sec flex items-center justify-between text-xs">
            <span class="font-mono">STEP 1</span>
            <CheckCircle2 class="h-4 w-4 text-[var(--emerald)]" />
          </div>
          <h3 class="mt-1.5 text-sm font-semibold">识别引擎</h3>
          <p class="kt-text-sec mt-1 font-mono text-xs">
            已识别：{{ project.engine || 'unknown' }}
          </p>
        </div>
        <div class="kt-text-muted mt-4 flex items-center justify-between text-xs">
          <span class="truncate">{{ project.id }}</span>
          <ArrowRight class="hidden h-3.5 w-3.5 md:block" />
        </div>
      </div>

      <!-- 2. 提取 -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
        <div>
          <div class="kt-text-sec flex items-center justify-between text-xs">
            <span class="font-mono">STEP 2</span>
            <CheckCircle2 v-if="totalLines > 0" class="h-4 w-4 text-[var(--emerald)]" />
          </div>
          <h3 class="mt-1.5 text-sm font-semibold">提取文本</h3>
          <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums">
            {{ totalLines > 0 ? `已提取 ${totalLines.toLocaleString()} 句` : '尚未提取文本' }}
          </p>
        </div>
        <button
          type="button"
          :disabled="busyStep !== null"
          class="kt-border mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleExtract"
        >
          <Loader2 v-if="busyStep === 'extract'" class="h-3.5 w-3.5 animate-spin" />
          <span>{{ totalLines > 0 ? '重新提取' : '提取文本' }}</span>
        </button>
      </div>

      <!-- 3. 翻译 -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
        <div>
          <div class="kt-text-sec flex items-center justify-between text-xs">
            <span class="font-mono">STEP 3</span>
            <CheckCircle2 v-if="progressPct >= 100 && totalLines > 0" class="h-4 w-4 text-[var(--emerald)]" />
          </div>
          <h3 class="mt-1.5 text-sm font-semibold">智能翻译</h3>
          <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums">
            进度 {{ progressPct }}% ({{ translatedLines }}/{{ totalLines }})
          </p>
        </div>
        <button
          type="button"
          :disabled="busyStep !== null || activeTask?.status === 'running'"
          class="kt-accent-btn mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
          @click="handleTranslate"
        >
          <Loader2 v-if="busyStep === 'translate'" class="h-3.5 w-3.5 animate-spin" />
          <span>开始翻译</span>
        </button>
      </div>

      <!-- 4. 挂载 -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
        <div>
          <div class="kt-text-sec flex items-center justify-between text-xs">
            <span class="font-mono">STEP 4</span>
            <CheckCircle2 v-if="project.hook_installed" class="h-4 w-4 text-[var(--emerald)]" />
          </div>
          <h3 class="mt-1.5 text-sm font-semibold">挂载生效</h3>
          <p
            class="mt-1 text-xs"
            :class="project.hook_installed ? 'text-[var(--emerald)]' : 'kt-text-sec'"
          >
            {{ project.hook_installed ? '已挂载非侵入式补丁' : '尚未挂载' }}
          </p>
        </div>
        <button
          type="button"
          :disabled="busyStep !== null"
          class="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
          :class="
            project.hook_installed
              ? 'border-[var(--rose)]/35 text-[var(--rose)] hover:bg-[var(--rose)]/10'
              : 'border-[var(--emerald)]/35 text-[var(--emerald)] hover:bg-[var(--emerald)]/10'
          "
          @click="handleToggleMount"
        >
          <Loader2 v-if="busyStep === 'mount'" class="h-3.5 w-3.5 animate-spin" />
          <span>{{ project.hook_installed ? '卸载还原' : '一键挂载' }}</span>
        </button>
      </div>
    </div>

    <!-- 一键全自动流水线 + 实时日志 -->
    <div class="kt-surface kt-border rounded-xl border p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 class="text-sm font-semibold">全自动流水线</h3>
          <p class="kt-text-sec mt-0.5 text-xs">
            自动顺序执行：静态提取 → 角色人设与术语提取 → 上下文精翻 → 非侵入式挂载
          </p>
          <label class="kt-text-sec mt-2 inline-flex cursor-pointer items-center gap-1.5 text-xs">
            <input v-model="mountOnPartialFailure" type="checkbox" class="accent-[var(--accent)]" />
            <span>部分失败后仍自动挂载（取消勾选则在有失败句时暂停挂载，等待确认）</span>
          </label>
        </div>
        <div class="flex items-center gap-2">
          <button
            v-if="activeTask?.status === 'running'"
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--rose)]/35 px-3.5 py-2 text-sm text-[var(--rose)] hover:bg-[var(--rose)]/10"
            @click="handleCancelActive"
          >
            <Square class="h-3.5 w-3.5" />
            <span>停止任务</span>
          </button>
          <button
            type="button"
            :disabled="busyStep !== null || activeTask?.status === 'running'"
            class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/40 px-3.5 py-2 text-sm font-medium text-[var(--accent)] hover:bg-[var(--accent)]/12 disabled:opacity-50"
            @click="showPreserveNames = true"
          >
            <UserCheck class="h-4 w-4" />
            <span>保留旧人名重译</span>
          </button>
          <button
            type="button"
            :disabled="busyStep !== null || activeTask?.status === 'running'"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium disabled:opacity-50"
            @click="handleAutoPipeline"
          >
            <Sparkles v-if="busyStep !== 'auto'" class="h-4 w-4" />
            <Loader2 v-else class="h-4 w-4 animate-spin" />
            <span>一键全自动流水线</span>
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
        :report="activeReport"
        :retrying="busyStep === 'retry'"
        :mounting="busyStep === 'mount'"
        @retry-failed="handleRetryFailed"
        @continue-mount="handleContinueMount"
      />

      <!-- 实时滚动日志框 -->
      <div class="kt-elevated kt-border kt-text-sec mt-4 h-44 overflow-y-auto rounded-lg border p-3 font-mono text-xs leading-relaxed">
        <div v-if="logs.length === 0" class="kt-text-muted flex h-full items-center justify-center">
          <Play class="mr-1.5 h-3.5 w-3.5" />
          <span>点击上方步骤或一键全自动流水线，实时日志将显示在这里</span>
        </div>
        <div v-for="(line, i) in logs" :key="i" class="break-all">
          {{ line }}
        </div>
      </div>
    </div>
    </template>

    <PreserveNamesModal
      v-if="showPreserveNames"
      :project="project"
      @close="showPreserveNames = false"
      @started="(tid) => { showPreserveNames = false; watchTask(tid, '保留旧人名重译全文') }"
    />
  </div>
</template>
