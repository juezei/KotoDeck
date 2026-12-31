<script setup lang="ts">
import { computed } from 'vue'
import type { TranslationScope } from '@/api/workbench'
import { scopeLabels } from './translationScope'
import { CheckCircle2, Loader2, RefreshCw } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { ENGINE_OPTIONS, getProjectCapabilities, getTaskPercent, getTaskProgressDetail, type TaskItem } from '@/api/projects'

const props = defineProps<{
  project: ProjectSummary
  totalLines: number
  translationTotal?: number
  translatedLines: number
  progressPct: number
  busyStep: string | null
  running: boolean
  extractionTask?: TaskItem | null
  scope?: TranslationScope
  translationBlock?: string
}>()

const engineCaps = computed(() => getProjectCapabilities(props.project))
const attempted = computed(() => {
  if (engineCaps.value.engine === 'wolf') return Boolean(props.project.wolf_summary || props.project.last_extract_at)
  return engineCaps.value.engine === 'kirikiri' && Boolean(props.project.extraction_summary || props.project.last_extract_at)
})
const canExtract = computed(() => engineCaps.value.canStaticExtract)
const canMount = computed(() => engineCaps.value.canMount)
const canTranslate = computed(() => canExtract.value && props.totalLines > 0 && !props.translationBlock)
const mountUnsupportedTip = computed(() => engineCaps.value.drawerNotice)

const extractStatusText = computed(() => {
  if (props.extractionTask?.status === 'running') {
    return getTaskProgressDetail(props.extractionTask) || '正在启动提取'
  }
  if (engineCaps.value.comparisonUnknown && !props.totalLines) return '中文未知，未读到可对照的原文'
  if (!canExtract.value) return '当前引擎暂不支持静态提取'
  if (engineCaps.value.engine === 'wolf' && props.project.wolf_summary?.retained) return '本次未更新，当前为旧快照'
  if (props.totalLines > 0) return `已提取 ${props.totalLines.toLocaleString()} 句`
  if (engineCaps.value.engine === 'kirikiri' && !props.project.extraction_summary) return '可尝试提取当前安装的文本'
  if (attempted.value) return engineCaps.value.engine === 'wolf' ? '可切换源语言重试或使用 OCR' : '未提取到原文，可切换编码重试'
  if (Number(props.project.last_extract_at || 0) > 0) return '已尝试提取（0 句可读文本）'
  return '尚未提取文本'
})

const translateAction = computed(() => {
  if (props.scope && props.scope !== 'missing') return scopeLabels[props.scope]
  return props.project.mtool_excluded ? '重新合并并补译' : '开始翻译'
})

const translateStatusText = computed(() => {
  if (!canExtract.value) return '暂不支持离线翻译'
  if (props.totalLines === 0) return engineCaps.value.comparisonUnknown ? '暂无可翻译原文' : '请先完成步骤 2 提取文本（0 句）'
  if (props.scope && props.scope !== 'missing') return props.translationBlock || scopeLabels[props.scope]
  if (props.project.missing != null && !props.running) return props.translationBlock || '待补 ' + props.project.missing + ' 条'
  const total = props.translationTotal ?? props.totalLines
  const progress = `进度 ${props.progressPct}% (${props.translatedLines}/${total})`
  if (engineCaps.value.engine === 'wolf' && total) {
    const pending = props.project.wolf_summary?.untranslated
    const hint = props.translationBlock || (pending != null && !props.running ? '待译 ' + pending + ' 条' : '')
    return [progress, hint].filter(Boolean).join(' · ')
  }
  return props.translationBlock || progress
})

const emit = defineEmits<{
  (e: 'change-engine', engine: string): void
  (e: 'redetect-engine'): void
  (e: 'extract'): void
  (e: 'translate'): void
  (e: 'toggle-mount'): void
}>()
</script>

<template>
  <!-- 4 步横排流水线卡片（置顶，首次进入直接看懂操作路径） -->
  <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
    <!-- 1. 识别（支持手动改引擎与重新识别逃生口） -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 1</span>
          <CheckCircle2 class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">识别引擎</h3>
        <select
          :value="project.engine || 'generic'"
          :disabled="busyStep !== null"
          aria-label="步骤一引擎选择"
          class="kt-elevated kt-border mt-2 w-full rounded-lg border px-2 py-1 font-mono text-xs outline-none focus:border-[var(--accent)] disabled:opacity-50"
          @change="emit('change-engine', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="opt in ENGINE_OPTIONS" :key="opt.key" :value="opt.key">
            {{ opt.label }}
          </option>
        </select>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null"
        class="kt-border mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-50"
        @click="emit('redetect-engine')"
      >
        <Loader2 v-if="busyStep === 'redetect'" class="h-3.5 w-3.5 animate-spin" />
        <RefreshCw v-else class="h-3.5 w-3.5" />
        <span>重新识别</span>
      </button>
    </div>

    <!-- 2. 提取 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 2</span>
          <CheckCircle2 v-if="totalLines > 0 && !project.wolf_summary?.retained" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">提取文本</h3>
        <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums" :title="engineCaps.extractionReason">
          {{ extractStatusText }}
        </p>
        <progress
          v-if="extractionTask?.status === 'running'"
          class="mt-1 h-1.5 w-full accent-[var(--accent)]"
          :value="getTaskPercent(extractionTask) || undefined"
          max="100"
          aria-label="文本提取进度"
        />
      </div>
      <button
        type="button"
        :disabled="busyStep !== null || running || !canExtract"
        :title="canExtract ? '' : mountUnsupportedTip"
        class="kt-border mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-50"
        @click="emit('extract')"
      >
        <Loader2 v-if="busyStep === 'extract'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ !canExtract ? '暂不支持静态提取' : totalLines > 0 || attempted ? '重新提取' : '提取文本' }}</span>
      </button>
    </div>

    <!-- 3. 翻译 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 3</span>
          <CheckCircle2 v-if="progressPct >= 100 && totalLines > 0 && scope === 'missing'" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">智能翻译</h3>
        <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums">
          {{ translateStatusText }}
        </p>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null || running || !canTranslate"
        :title="canTranslate ? '' : translateStatusText"
        class="kt-accent-btn mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-50"
        @click="emit('translate')"
      >
        <Loader2 v-if="busyStep === 'translate'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ !canExtract ? '暂不支持离线翻译' : totalLines === 0 ? '需先提取文本' : translateAction }}</span>
      </button>
    </div>

    <!-- 4. 挂载 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 4</span>
          <CheckCircle2 v-if="canMount && project.hook_installed" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">挂载生效</h3>
        <p
          class="mt-1 text-xs"
          :class="canMount && project.hook_installed ? 'text-[var(--emerald)]' : 'kt-text-sec'"
        >
          {{ !canMount ? engineCaps.pipelineStep4Text : project.hook_installed ? '已挂载非侵入式补丁' : '尚未挂载' }}
        </p>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null || !canMount"
        :title="canMount ? '' : mountUnsupportedTip"
        class="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
        :class="
          !canMount
            ? 'kt-border kt-text-muted cursor-not-allowed'
            : project.hook_installed
              ? 'border-[var(--rose)]/35 text-[var(--rose)] hover:bg-[var(--rose)]/10'
              : 'border-[var(--emerald)]/35 text-[var(--emerald)] hover:bg-[var(--emerald)]/10'
        "
        @click="emit('toggle-mount')"
      >
        <Loader2 v-if="busyStep === 'mount'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ !canMount ? '暂不支持挂载' : project.hook_installed ? '卸载还原' : '一键挂载' }}</span>
      </button>
    </div>
  </div>
</template>
