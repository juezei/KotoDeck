<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileJson, Sparkles } from 'lucide-vue-next'
import { comparisonLabel, getProjectTotalLines, type ProjectSummary } from '@/api/client'
import BudgetEstimateCard from '@/views/workbench/BudgetEstimateCard.vue'
import ExistingTranslationPanel from '@/views/workbench/ExistingTranslationPanel.vue'
import PipelineAutoCard from '@/views/workbench/PipelineAutoCard.vue'
import PipelineStepsGrid from '@/views/workbench/PipelineStepsGrid.vue'
import PreserveNamesModal from '@/views/workbench/PreserveNamesModal.vue'
import QualityControlsCard from '@/views/workbench/QualityControlsCard.vue'
import TranslationPacksManager from '@/views/workbench/TranslationPacksManager.vue'
import UnityEnvGuideBanner, { type UnityEnvInfo } from '@/views/workbench/UnityEnvGuideBanner.vue'
import ExtractionReview, { type SnapshotReview } from './ExtractionReview.vue'
import TextCoverage from './TextCoverage.vue'
import WolfExtractionPanel from './WolfExtractionPanel.vue'
import FailedRetryDialog from '@/components/FailedRetryDialog.vue'
import RuntimeObservationsPanel from '@/components/RuntimeObservationsPanel.vue'
import { useWolfExtraction } from '@/composables/useWolfExtraction'
import {
  cancelTask,
  describeMountResponse,
  getProjectCapabilities,
  getEngineDisplayName,
  mountProject,
  redetectProjectEngine,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import {
  startProjectExtraction,
  startAutoPipeline,
  startTranslate,
  type ExtractionEncoding,
  type TranslationOptions,
  type TranslationScope,
} from '@/api/workbench'
import type { ProjectEstimateResponse } from '@/api/budgetQueue'
import { scopeLabels } from './translationScope'
import { guideExtractionKey, guideProjectKey } from '@/stores/firstGuide'
import { usePipelineTask } from '@/composables/usePipelineTask'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary; observationsDisabled?: boolean }>()
defineEmits<{ toggleOverlay: []; openHealth: [] }>()

const app = useAppStore()
const toast = useToastStore()

const selectedMode = defineModel<'existing' | 'autonomous'>('workMode')
const workMode = computed({
  get: () => selectedMode.value ?? (props.project.translation_mode === 'pack_only' ? 'existing' : 'autonomous'),
  set: (mode) => { selectedMode.value = mode },
})
const caps = computed(() => getProjectCapabilities(props.project))
const kirikiri = computed(() => caps.value.engine === 'kirikiri')
const summary = computed(() => props.project.extraction_summary)
const encoding = ref<ExtractionEncoding>('auto')
const scope = ref<TranslationScope>('missing')
const estimate = ref<ProjectEstimateResponse['estimated']>()
const estimateKey = computed(() => {
  const p = props.project
  return JSON.stringify([guideExtractionKey(p), p.missing, p.mtool_excluded, p.locked_count, p.update_added, p.update_changed,
    p.wolf_summary?.untranslated, p.total_unique, p.total_lines, p.translated, p.existing_chinese, p.active_pack_id])
})
watch([scope, estimateKey, workMode], () => { estimate.value = undefined })
const { wolf, sourceLanguage, confirmed, warning, changed, translationBlock, retranslationBlock } = useWolfExtraction(() => props.project, scope)
const extractionOption = computed(() => {
  if (wolf.value) return { source_language: sourceLanguage.value }
  return kirikiri.value ? encoding.value : undefined
})
const retryScope = ref<'task' | 'project'>()
watch(() => guideProjectKey(props.project), () => {
  encoding.value = 'auto'
  scope.value = 'missing'
  retryScope.value = undefined
})
const busyStep = ref<string | null>(null)
const mountOnPartialFailure = ref(false)
const budgetLimitCny = ref(0)
const stylePreset = ref('default')
const showPreserveNames = ref(false)
const showRuntimeObservations = defineModel<boolean>('showObservations', { default: false })
const activeInstallation = computed(() => props.project.installations?.find(
  (installation) => installation.id === props.project.active_installation_id,
))
const unityEnv = ref<UnityEnvInfo | null>(null)

const {
  activeTask,
  activeReport,
  logs,
  totalLines,
  progress,
  appendLog,
  watchTask,
} = usePipelineTask(() => props.project, app, toast)
const running = computed(() => activeTask.value?.status === 'running' || activeTask.value?.status === 'queued')
const scopeBlock = computed(() => {
  if (translationBlock.value) return translationBlock.value
  if (scope.value === 'missing' && props.project.mtool_excluded) return ''
  if (scope.value === 'added' && (!props.project.update_added || props.project.missing === 0)) return '没有新增未译条目'
  if (scope.value === 'changed' && !props.project.update_changed) return '没有改句'
  if (scope.value === 'missing' && props.project.missing === 0) return '没有待补条目'
  if (estimate.value?.missing_lines === 0) return '当前范围没有可送译条目'
  return ''
})

function translationOptions(): TranslationOptions {
  const options: TranslationOptions = { translation_scope: scope.value }
  if (budgetLimitCny.value > 0) options.budget_limit_cny = budgetLimitCny.value
  if (stylePreset.value !== 'default') options.style_preset = stylePreset.value
  return options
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

const preview = ref<SnapshotReview>()
watch(() => [props.project.id, props.project.active_installation_id, props.project.engine], () => {
  preview.value = undefined
})

async function handleExtract(confirmEmpty?: string, token?: string) {
  confirmed.value = false
  busyStep.value = 'extract'
  try {
    const option = confirmEmpty
      ? { source_language: sourceLanguage.value, confirm_empty: confirmEmpty }
      : extractionOption.value
    const review = token || (totalLines.value && !kirikiri.value && !wolf.value ? 'preview' : undefined)
    const projectId = props.project.id
    const installation = props.project.active_installation_id
    const res = review
      ? await startProjectExtraction(projectId, option, review)
      : await startProjectExtraction(projectId, option)
    if (props.project.id !== projectId || props.project.active_installation_id !== installation) return
    preview.value = undefined
    if (wolf.value) activeTask.value = { id: res.task_id, type: 'extract', status: 'running' }
    watchTask(res.task_id, '提取文本', (task) => {
      const extraction = task.result?.result as Record<string, unknown> | undefined
      const project = task.result?.project as ProjectSummary | undefined
      if (props.project.id !== projectId || props.project.active_installation_id !== installation) return
      if (extraction?.review) {
        preview.value = extraction.review as SnapshotReview
        appendLog('重提预览完成，请核对后应用')
        return
      }
      if (project && guideProjectKey(project) === guideProjectKey(props.project)) app.upsertProject(project)
      syncUnityEnv(extraction)
      const retained = project?.wolf_summary?.retained
      const count = retained ? 0 : getProjectTotalLines(project)
      const reason = getProjectCapabilities(project).extractionReason || String(extraction?.reason || '')
      const result = (project && comparisonLabel(project)) || (retained ? '本次提取保留了旧快照' : count ? `静态文本提取完成（共 ${count} 句）` : '提取到 0 句')
      const message = extraction?.skipped && !retained ? reason || '已跳过提取' : [result, reason].filter(Boolean).join(' · ')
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
  if (scopeBlock.value || busyStep.value || running.value) return
  const mode = scope.value
  const projectKey = guideProjectKey(props.project)
  confirmed.value = false
  busyStep.value = 'translate'
  try {
    const res = await startTranslate(props.project.id, translationOptions())
    if (guideProjectKey(props.project) !== projectKey) return
    watchTask(res.task_id, scopeLabels[mode], undefined, mode === 'missing' || mode === 'added')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动翻译失败')
  } finally {
    busyStep.value = null
  }
}

async function handleToggleMount() {
  if (!caps.value.canMount) return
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
  if (!caps.value.canMount || busyStep.value || running.value) return
  const projectKey = guideProjectKey(props.project)
  const mode = scope.value
  busyStep.value = 'auto'
  try {
    const res = await startAutoPipeline(props.project.id, {
      ...translationOptions(),
      mount_on_partial_failure: mountOnPartialFailure.value,
    })
    if (guideProjectKey(props.project) === projectKey) watchTask(res.task_id, '一键全自动流水线 · ' + scopeLabels[mode])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动全自动流水线失败')
  } finally {
    busyStep.value = null
  }
}

function retryStarted(taskId: string) {
  retryScope.value = undefined
  watchTask(taskId, '仅重试失败项')
}

async function handleContinueMount() {
  if (!caps.value.canMount) return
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
          :disabled="wolf && (busyStep !== null || running)"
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
          :disabled="wolf && (busyStep !== null || running)"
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
      <div class="flex flex-wrap items-center gap-2 px-2 text-[11px]">
        <span class="kt-text-muted">
          <template v-if="kirikiri">吉里吉里 · {{ caps.tierLabel }} · 暂不支持挂载和一键全自动</template>
          <template v-else-if="workMode === 'existing'">导入 MTool JSON 或离线词典</template>
          <template v-else>{{ caps.canMount ? '提取、调用模型翻译并挂载' : caps.pipelineStep4Text }}</template>
        </span>
        <button type="button" class="kt-border rounded-md border px-2.5 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50"
          :disabled="observationsDisabled"
          :aria-expanded="showRuntimeObservations" aria-controls="workbench-runtime-observations"
          @click="showRuntimeObservations = !showRuntimeObservations">运行期查漏</button>
      </div>
    </div>

    <div v-if="showRuntimeObservations" id="workbench-runtime-observations" class="kt-surface kt-border rounded-xl border p-3">
      <RuntimeObservationsPanel :project-id="project.id" :installation="project.active_installation_id"
        :can-inspect-mount="caps.canMount" @open-health="$emit('openHealth')"
        :installation-label="activeInstallation?.custom_label || activeInstallation?.label" :engine="project.engine"
        @project="app.upsertProject" @task="watchTask($event, '运行期选句翻译', undefined, true)" />
    </div>
    <TextCoverage v-if="project.coverage_summary || (!kirikiri && !wolf)" :key="project.id + project.active_installation_id" :project="project" />
    <section v-if="kirikiri" aria-label="当前安装提取情况" class="kt-surface kt-border space-y-2 rounded-xl border p-4 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="min-w-0 space-y-1" aria-live="polite">
          <strong>当前安装 · {{ caps.extractionLabel }}</strong>
          <p v-if="summary" class="kt-text-sec tabular-nums">
            本次读取 {{ summary.scripts }} 个脚本 · 对白及旁白 {{ summary.dialogues }} 句 · 选项 {{ summary.choices }} 条 · 词典 {{ summary.dictionary }} 条
            <span v-if="summary.ui"> · 按钮提示 {{ summary.ui }} 处</span>
          </p>
          <p v-else class="kt-text-sec">可尝试读取标准 XP3（含 EXE 内嵌）和散文件中的 KAG 脚本。</p>
        </div>
        <label class="inline-flex items-center gap-2">
          脚本编码
          <select v-model="encoding" aria-label="脚本编码" :disabled="busyStep !== null || activeTask?.status === 'running'"
            class="kt-elevated kt-border rounded-lg border px-2 py-1 font-mono disabled:opacity-50">
            <option value="auto">自动检测</option>
            <option value="utf-8">UTF-8</option>
            <option value="cp932">CP932 (Shift-JIS)</option>
            <option value="utf-16-le">UTF-16 LE</option>
            <option value="utf-16-be">UTF-16 BE</option>
          </select>
        </label>
      </div>
      <p v-if="caps.extractionReason" class="kt-text-sec break-all select-text">{{ caps.extractionReason }}</p>
      <p v-if="!caps.comparisonUnknown" class="kt-text-sec">可导入现成词典。提取后可分步翻译、校对和导出 MTool JSON，有译文时可导出 .ntpack。</p>
      <div v-if="!caps.comparisonUnknown || totalLines || project.cache_size" class="flex flex-wrap gap-3 text-[var(--accent)]">
        <button v-if="totalLines" type="button" @click="app.workbenchTab = 'proofread'">去校对</button>
        <button v-if="totalLines || project.cache_size" type="button" @click="app.workbenchTab = 'export'">导出词典与译文包</button>
        <button v-if="!caps.comparisonUnknown" type="button" @click="$emit('toggleOverlay')">局内 OCR 伴随窗</button>
      </div>
    </section>
    <WolfExtractionPanel
      v-else-if="wolf" v-model="sourceLanguage" v-model:confirmed="confirmed"
      :summary="project.wolf_summary" :reason="caps.extractionReason" :warning="warning"
      :disabled="busyStep !== null || running"
      :changed="changed" :retranslating="scope === 'full' || scope === 'changed'" :has-lines="totalLines > 0" :existing="workMode === 'existing'"
      @confirm-empty="handleExtract"
      @show-steps="workMode = 'autonomous'" @proofread="app.workbenchTab = 'proofread'"
      @toggle-overlay="$emit('toggleOverlay')"
    />

    <div class="flex flex-wrap items-center justify-between gap-3 text-xs">
      <div class="space-y-1 tabular-nums">
        <strong v-if="comparisonLabel(project)">{{ comparisonLabel(project) }}</strong>
        <p v-if="project.update_changed || project.update_removed" class="kt-text-sec">改句 {{ project.update_changed ?? 0 }} 条 · 已移除 {{ project.update_removed ?? 0 }} 条</p>
        <p v-if="project.mtool_excluded" class="kt-text-sec">当前已排除 MTool 译文，选择「合并复用」可重新合并并补译。</p>
        <p v-else-if="project.has_mtool" class="kt-text-sec">检测到 MTool JSON，提取时自动合并有效译文。</p>
      </div>
      <label v-if="workMode === 'autonomous'" class="flex flex-wrap items-center gap-2">
        翻译范围
        <select v-model="scope" aria-label="翻译范围" :disabled="!!busyStep || running"
          class="kt-elevated kt-border max-w-full rounded-lg border px-2 py-1.5 disabled:opacity-50">
          <option v-for="(label, key) in scopeLabels" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <button type="button" class="kt-text-sec text-xs hover:underline disabled:opacity-50"
        :disabled="!!(retranslationBlock || warning || busyStep || running || retryScope)"
        @click="retryScope = 'project'">预览项目失败项</button>
    </div>
    <template v-if="workMode === 'existing'">
      <ExistingTranslationPanel
        :key="guideProjectKey(project)" :project="project"
        :extraction-option="extractionOption"
        @extracting="busyStep = $event ? 'extract' : null"
        @switch-to-autonomous="workMode = 'autonomous'"
      />
      <TranslationPacksManager :project="project" />
    </template>

    <template v-else>
      <UnityEnvGuideBanner v-if="unityEnv && !caps.comparisonUnknown" :env="unityEnv" @dismiss="unityEnv = null" />
      <p v-if="scope === 'added'" class="kt-text-sec text-xs">仅将本次更新的新增未译条目加入独立队列。</p>
      <p v-if="scope === 'full' || scope === 'changed'" class="text-xs text-[var(--amber)]">
        {{ scope === 'full' ? '全量重译会替换已有译文' : '仅替换本次更新改句的译文' }}，跳过人工锁定。
      </p>
      <PipelineStepsGrid
        :project="project"
        :total-lines="totalLines"
        :translation-total="progress.total"
        :translated-lines="progress.done"
        :progress-pct="progress.pct"
        :translation-block="scopeBlock" :scope="scope"
        :busy-step="busyStep"
        :running="running"
        :extraction-task="activeTask?.type === 'extract' ? activeTask : null"
        @change-engine="handleChangeEngine"
        @redetect-engine="handleRedetectEngine"
        @extract="handleExtract"
        @translate="handleTranslate"
        @toggle-mount="handleToggleMount"
      />

      <ExtractionReview v-if="preview || project.extraction_undo_token" :project="project" :preview="preview"
        :disabled="Boolean(busyStep) || running" @apply="handleExtract(undefined, $event)" @close="preview = undefined" />

      <!-- 费用预估、预算上限与文风/质量控制折叠区（避免首次进入被大量参数劝退） -->
      <details class="kt-surface kt-border rounded-xl border">
        <summary class="kt-text-sec flex cursor-pointer select-none items-center justify-between px-4 py-2.5 text-xs font-medium hover:text-[var(--text-primary)]">
          <span>预算估算、文风与模型设置</span>
          <strong v-if="estimate" class="tabular-nums text-[var(--accent)]">本次 {{ estimate.missing_lines }} 条 · 预估 ¥{{ estimate.cost_cny.toFixed(4) }}</strong>
          <span class="kt-text-muted font-mono text-[11px]">
            文风：{{ stylePreset }}<template v-if="budgetLimitCny"> · 预算上限 ¥{{ budgetLimitCny }}</template>
          </span>
        </summary>
        <div class="kt-border space-y-4 border-t p-4">
          <BudgetEstimateCard v-if="!project.wolf_summary?.retained" v-model="budgetLimitCny" :project-id="project.id"
            :scope="scope" :refresh-key="estimateKey" @estimate="estimate = $event" />
          <QualityControlsCard
            v-model="stylePreset"
            :project-id="project.id"
            :budget-limit-cny="budgetLimitCny"
            :disabled="!!(retranslationBlock || warning) || busyStep !== null || running"
            @started="watchTask"
          />
        </div>
      </details>

      <PipelineAutoCard
        v-model:mount-on-partial-failure="mountOnPartialFailure"
        :caps="caps" :scope="scope"
        :total-lines="totalLines"
        :last-extract-at="project.last_extract_at"
        :busy-step="busyStep"
        :active-task="activeTask"
        :active-report="activeReport"
        :translation-block="retranslationBlock || warning"
        :retranslation-block="retranslationBlock" :logs="logs"
        @cancel-active="handleCancelActive"
        @open-preserve-names="showPreserveNames = true"
        @run-auto="handleAutoPipeline"
        @retry-failed="retryScope = 'task'"
        @continue-mount="handleContinueMount"
      />
    </template>

    <FailedRetryDialog v-if="retryScope" :key="project.id" :project-id="project.id"
      :task="retryScope === 'task' ? activeTask ?? undefined : undefined"
      @close="retryScope = undefined" @started="retryStarted" />
    <PreserveNamesModal
      v-if="showPreserveNames && !retranslationBlock"
      :project="project"
      @close="showPreserveNames = false"
      @started="(tid) => { showPreserveNames = false; watchTask(tid, '保留旧人名重译全文') }"
    />
  </div>
</template>
