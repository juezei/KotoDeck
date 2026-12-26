<script setup lang="ts">
import { computed, ref } from 'vue'
import { FileJson, Sparkles } from 'lucide-vue-next'
import { getProjectTotalLines, type ProjectSummary } from '@/api/client'
import BudgetEstimateCard from '@/views/workbench/BudgetEstimateCard.vue'
import ExistingTranslationPanel from '@/views/workbench/ExistingTranslationPanel.vue'
import PipelineAutoCard from '@/views/workbench/PipelineAutoCard.vue'
import PipelineStepsGrid from '@/views/workbench/PipelineStepsGrid.vue'
import PreserveNamesModal from '@/views/workbench/PreserveNamesModal.vue'
import QualityControlsCard from '@/views/workbench/QualityControlsCard.vue'
import TranslationPacksManager from '@/views/workbench/TranslationPacksManager.vue'
import UnityEnvGuideBanner, { type UnityEnvInfo } from '@/views/workbench/UnityEnvGuideBanner.vue'
import {
  cancelTask,
  describeMountResponse,
  getEngineCapabilities,
  getEngineDisplayName,
  mountProject,
  redetectProjectEngine,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import {
  startProjectExtraction,
  startAutoPipeline,
  startRetranslate,
  startTranslate,
} from '@/api/workbench'
import { usePipelineTask } from '@/composables/usePipelineTask'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const selectedMode = defineModel<'existing' | 'autonomous'>('workMode')
const workMode = computed({
  get: () => selectedMode.value ?? (props.project.translation_mode === 'pack_only' ? 'existing' : 'autonomous'),
  set: (mode) => { selectedMode.value = mode },
})
const caps = computed(() => getEngineCapabilities(props.project.engine))
const busyStep = ref<string | null>(null)
const mountOnPartialFailure = ref(false)
const budgetLimitCny = ref(0)
const stylePreset = ref('default')
const showPreserveNames = ref(false)
const unityEnv = ref<UnityEnvInfo | null>(null)

const {
  activeTask,
  activeReport,
  logs,
  totalLines,
  translatedLines,
  progressPct,
  appendLog,
  watchTask,
} = usePipelineTask(() => props.project, app, toast)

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
    const res = await startProjectExtraction(props.project.id)
    watchTask(res.task_id, '提取文本', (task) => {
      const extraction = task.result?.result as Record<string, unknown> | undefined
      const project = task.result?.project as ProjectSummary | undefined
      syncUnityEnv(extraction)
      const count = getProjectTotalLines(project)
      const reason = String(extraction?.reason || '未找到可提取的文本资源')
      const message = extraction?.skipped ? reason : count ? `静态文本提取完成（共 ${count} 句）` : `提取到 0 句：${reason}`
      appendLog(message)
      if (count && !extraction?.skipped) toast.success(message)
      else toast.info(message)
    })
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
        <template v-if="workMode === 'existing'">导入现成精修词典，无需配置 API Key</template>
        <template v-else>{{ caps.canMount ? '提取、调用模型翻译并挂载' : caps.pipelineStep4Text }}</template>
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
        :extraction-task="activeTask?.type === 'extract' ? activeTask : null"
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

      <PipelineAutoCard
        v-model:mount-on-partial-failure="mountOnPartialFailure"
        :engine="project.engine"
        :total-lines="totalLines"
        :last-extract-at="project.last_extract_at"
        :busy-step="busyStep"
        :active-task="activeTask"
        :active-report="activeReport"
        :logs="logs"
        @cancel-active="handleCancelActive"
        @open-preserve-names="showPreserveNames = true"
        @run-auto="handleAutoPipeline"
        @retry-failed="handleRetryFailed"
        @continue-mount="handleContinueMount"
      />
    </template>

    <PreserveNamesModal
      v-if="showPreserveNames"
      :project="project"
      @close="showPreserveNames = false"
      @started="(tid) => { showPreserveNames = false; watchTask(tid, '保留旧人名重译全文') }"
    />
  </div>
</template>
