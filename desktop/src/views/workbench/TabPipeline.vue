<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { FileJson, Loader2, Play, Sparkles, Square, UserCheck } from 'lucide-vue-next'
import { getProjectTotalLines, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import BudgetEstimateCard from '@/views/workbench/BudgetEstimateCard.vue'
import ExistingTranslationPanel from '@/views/workbench/ExistingTranslationPanel.vue'
import PipelineStepsGrid from '@/views/workbench/PipelineStepsGrid.vue'
import PreserveNamesModal from '@/views/workbench/PreserveNamesModal.vue'
import QualityControlsCard from '@/views/workbench/QualityControlsCard.vue'
import TranslationPacksManager from '@/views/workbench/TranslationPacksManager.vue'
import UnityEnvGuideBanner, { type UnityEnvInfo } from '@/views/workbench/UnityEnvGuideBanner.vue'
import {
  cancelTask,
  describeMountResponse,
  getEngineDisplayName,
  getTaskFailureSummary,
  getTaskPercent,
  getTaskProgressDetail,
  isTaskPartialFailure,
  mountProject,
  redetectProjectEngine,
  unmountProject,
  updateProjectMeta,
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
const taskBaseTranslated = ref(0)
const logs = ref<string[]>([])
const unityEnv = ref<UnityEnvInfo | null>(null)
let unsub: (() => void) | null = null

const activeReport = computed(() => buildTaskCompletionReport(activeTask.value))

const totalLines = computed(() => getProjectTotalLines(props.project))
const translatedLines = computed(() => {
  const base = getProjectTranslatedLines(props.project)
  const t = activeTask.value
  if (
    t?.status === 'running' &&
    (!t.project_id || t.project_id === props.project.id) &&
    t.progress &&
    typeof t.progress === 'object'
  ) {
    const inc = typeof t.progress.translated === 'number' ? t.progress.translated : 0
    if (inc > 0) {
      const live = Math.max(base, taskBaseTranslated.value + inc)
      return totalLines.value > 0 ? Math.min(totalLines.value, live) : live
    }
  }
  return base
})

watch(
  () => props.project.id,
  () => {
    unsub?.()
    unsub = null
    activeTask.value = null
    taskBaseTranslated.value = getProjectTranslatedLines(props.project)
  }
)
const progressPct = computed(() => {
  if (!totalLines.value) return 0
  if (translatedLines.value >= totalLines.value) return 100
  return Math.min(99, Math.round((translatedLines.value / totalLines.value) * 100))
})

function appendLog(msg: string) {
  const ts = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  logs.value.push(`[${ts}] ${msg}`)
  if (logs.value.length > 200) logs.value.shift()
}

function watchTask(taskId: string, label: string) {
  unsub?.()
  taskBaseTranslated.value = getProjectTranslatedLines(props.project)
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

function syncUnityEnv(result: Record<string, unknown> | undefined) {
  const raw = result?.unity_env as UnityEnvInfo | undefined
  if (raw && typeof raw === 'object' && 'backend_label' in raw) {
    unityEnv.value = raw
  }
}

async function handleChangeEngine(engine: string) {
  if (!engine || engine === props.project.engine) return
  busyStep.value = 'redetect'
  try {
    const res = await updateProjectMeta(props.project.id, { engine })
    if (res.project) app.upsertProject(res.project)
    const label = getEngineDisplayName(engine)
    appendLog(`引擎已手动切换为：${label}`)
    toast.success(`引擎已切换为「${label}」，可点击「提取文本」重新提取`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换引擎失败')
  } finally {
    busyStep.value = null
  }
}

async function handleRedetectEngine() {
  busyStep.value = 'redetect'
  try {
    const res = await redetectProjectEngine(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const r = res.result
    const label = r.display_name || getEngineDisplayName(r.detected_engine)
    appendLog(`重新识别引擎结果：${label}${r.changed ? `（原 ${r.previous_engine}）` : '（未变化）'}`)
    if (r.changed) toast.success(`已重新识别为「${label}」，现在可点击「提取文本」`)
    else toast.info(`重新识别结果仍为「${label}」，如误判可直接在步骤 1 手动切换`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重新识别引擎失败')
  } finally {
    busyStep.value = null
  }
}

async function handleExtract() {
  busyStep.value = 'extract'
  try {
    const res = await extractProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    syncUnityEnv(res.result as Record<string, unknown> | undefined)
    if (res.result?.skipped) {
      appendLog(String(res.result.reason || '当前游戏模式无需提取文本'))
      toast.info(String(res.result.reason || '当前游戏模式无需提取文本'))
    } else {
      const count = getProjectTotalLines(res.project)
      if (count === 0) {
        const why = String(
          res.result?.reason || '未找到可提取的明文文本资源（可能为加密封包、缺少翻译插件或暂不支持的资源格式）'
        )
        appendLog(`提取到 0 句：${why}`)
        toast.info(`提取到 0 句：${why}`)
      } else {
        appendLog(
          `文本提取完成，共 ${count} 句（已保存至项目数据目录 dialogue_contexts.json / ui_texts.json；如需单文件词典可在「导出与存档」导出 MTool JSON）`
        )
        toast.success(`静态文本提取完成（共 ${count} 句）`)
      }
    }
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
  const wasInstalled = Boolean(props.project.hook_installed)
  busyStep.value = 'mount'
  try {
    const res = wasInstalled
      ? await unmountProject(props.project.id)
      : await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    syncUnityEnv(res.result as Record<string, unknown> | undefined)
    const fb = describeMountResponse(res, wasInstalled, props.project.engine)
    appendLog(fb.message)
    if (fb.kind === 'info') toast.info(fb.message)
    else toast.success(fb.message)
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
    syncUnityEnv(res.result as Record<string, unknown> | undefined)
    const fb = describeMountResponse(res, false, props.project.engine)
    appendLog(fb.message)
    if (fb.kind === 'info') toast.info(fb.message)
    else toast.success(fb.message)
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
    <UnityEnvGuideBanner v-if="unityEnv" :env="unityEnv" @dismiss="unityEnv = null" />
    <PipelineStepsGrid
      :project="project"
      :total-lines="totalLines"
      :translated-lines="translatedLines"
      :progress-pct="progressPct"
      :busy-step="busyStep"
      :running="activeTask?.status === 'running'"
      @change-engine="handleChangeEngine"
      @redetect-engine="handleRedetectEngine"
      @extract="handleExtract"
      @translate="handleTranslate"
      @toggle-mount="handleToggleMount"
    />

    <!-- 费用预估、预算上限与文风/质量控制折叠区（避免首次进入被大量参数劝退） -->
    <details class="kt-surface kt-border rounded-xl border">
      <summary class="kt-text-sec flex cursor-pointer select-none items-center justify-between px-4 py-2.5 text-xs font-medium hover:text-[var(--text-primary)]">
        <span>预算估算、文风预设与多模型分工设置（点击展开）</span>
        <span class="kt-text-muted font-mono text-[11px]">
          文风：{{ stylePreset }}<template v-if="budgetLimitCny"> · 预算上限 ¥{{ budgetLimitCny }}</template>
        </span>
      </summary>
      <div class="kt-border space-y-4 border-t p-4">
        <BudgetEstimateCard v-model="budgetLimitCny" :project-id="project.id" :refresh-key="totalLines" />
        <QualityControlsCard
          v-model="stylePreset"
          :project-id="project.id"
          :budget-limit-cny="budgetLimitCny"
          :disabled="busyStep !== null || activeTask?.status === 'running'"
          @started="watchTask"
        />
      </div>
    </details>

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
