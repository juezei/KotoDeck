<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, Circle, Compass, Loader2 } from 'lucide-vue-next'
import { getProjectTotalLines, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { getProjectCapabilities, getEngineDisplayName } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { guideExtractionKey, useFirstGuide } from '@/stores/firstGuide'

const props = defineProps<{ project: ProjectSummary; launching: boolean; mounting: boolean }>()
const pipelineMode = defineModel<'existing' | 'autonomous'>('pipelineMode')
defineEmits<{ toggleOverlay: []; launch: [vanilla: boolean]; toggleMount: [] }>()
const app = useAppStore()
const guide = useFirstGuide()
const caps = computed(() => getProjectCapabilities(props.project))
const kirikiri = computed(() => caps.value.engine === 'kirikiri')
const official = computed(() => props.project.translation_mode === 'official_zh')
const total = computed(() => getProjectTotalLines(props.project))
const translated = computed(() => getProjectTranslatedLines(props.project))
const emptyResult = computed(() => !total.value && Boolean(
  kirikiri.value ? props.project.extraction_summary : props.project.last_extract_at
))
const ocrOnly = computed(() => !caps.value.canStaticExtract)
const running = computed(() => app.runningGames.some(game => game.project_id === props.project.id))
const mounted = computed(() => caps.value.canMount && props.project.hook_installed)
const extractionKey = computed(() => guideExtractionKey(props.project))
const viewed = computed(() => guide.viewed.has(extractionKey.value))
const exported = computed(() => guide.exportsByExtraction.get(extractionKey.value))
const reviewed = computed(() => total.value > 0 && (viewed.value || translated.value > 0))
const canExport = computed(() => translated.value > 0 || caps.value.canExportMtool)
const existing = computed(() => app.workbenchTab === 'pipeline' &&
  (pipelineMode.value ?? (props.project.translation_mode === 'pack_only' ? 'existing' : 'autonomous')) === 'existing')
const onSteps = computed(() => app.workbenchTab === 'pipeline' && !existing.value)
const mountedTranslation = computed(() => caps.value.canMount && translated.value > 0 && (mounted.value || guide.mountedByExtraction.has(extractionKey.value)))
const delivered = computed(() => reviewed.value && Boolean(exported.value || mountedTranslation.value))
const succeeded = computed(() => official.value ? running.value : !ocrOnly.value && delivered.value)
const canFinish = computed(() => official.value || ocrOnly.value || emptyResult.value || delivered.value)
const steps = computed(() => [
  { done: true, text: '已入库' },
  { done: total.value > 0, text: total.value ? `已提取 ${total.value} 句` : emptyResult.value ? '0 句' : '待提取' },
  {
    done: reviewed.value,
    text: total.value ? (viewed.value ? '已查看 · ' : '') + `本作已译 ${translated.value} 句` : '翻译或查看',
  },
  {
    done: Boolean(exported.value || mountedTranslation.value),
    text: exported.value ? exported.value.label + '已导出' : caps.value.canMount ? (mounted.value ? '已挂载' : guide.mountedByExtraction.has(extractionKey.value) ? '曾成功挂载' : '未挂载') : '待导出',
  },
])

const heading = computed(() => {
  if (official.value) return running.value ? '自带官中 · 游戏运行中' : '自带官中 · 直接启动'
  if (ocrOnly.value) return running.value ? '游戏运行中 · 局内 OCR' : '仅 OCR · 原版启动'
  if (delivered.value) return mountedTranslation.value ? '启动验证' : '查看导出文件'
  if (kirikiri.value && !total.value) return emptyResult.value ? '重新提取或使用 OCR' : '第 2 步 · 尝试提取文本'
  if (emptyResult.value) return '提取到 0 句 · 检查引擎或使用 OCR'
  if (!total.value) return '第 2 步 · 提取文本'
  if (!reviewed.value) return '第 3 步 · 翻译或查看'
  if (!canExport.value) return '第 4 步 · 翻译后导出'
  if (!translated.value) return '第 4 步 · 导出待翻模板'
  return caps.value.canMount ? '第 4 步 · 挂载或导出' : '第 4 步 · 导出译文包'
})

const hint = computed(() => {
  if (official.value) return '可在游戏内选择中文，存档备份位于「存档、体检与维护」。'
  if (ocrOnly.value) return '支持启动和存档管理，无法静态提取或挂载。进入游戏后在桌面端伴随窗框选对白，翻译需配置模型。'
  if (kirikiri.value && !total.value) return '可在「自主翻译」中选择脚本编码后提取，或用伴随窗框选对白。'
  if (emptyResult.value) return caps.value.extractionReason || '请核对游戏目录和引擎，或启动原版后在伴随窗框选对白。'
  if (delivered.value && mounted.value) return '请启动游戏检查译文。原版启动会临时卸载，退出后恢复挂载。'
  if (exported.value && !reviewed.value) return '已保存待翻模板，查看原文后可完成向导。'
  if (exported.value) return '可在「导出与存档」打开项目数据目录查看文件。'
  if (existing.value) return '选择现成词典，先匹配预览再确认导入。此过程无需 API Key。'
  if (!total.value) return onSteps.value ? '核对下方引擎，点击「提取文本」。提取原文无需配置模型。' : '请先在翻译流水线提取原文。'
  if (app.workbenchTab === 'export') {
    if (translated.value) return '选择下方导出格式，保存译文。'
    if (caps.value.canExportMtool) return '勾选「包含未翻译原文」，导出 MTool 待翻模板。'
    return '此引擎需先翻译或导入匹配本作的译文，再导出 .ntpack。'
  }
  if (app.workbenchTab === 'proofread') return '双击译文可手动翻译，按 Ctrl+Enter 保存。也可导入现成词典或配置模型翻译。'
  if (reviewed.value && !translated.value) return canExport.value
    ? '可导出 MTool 待翻模板，或先翻译再导出译文。'
    : '双击译文可手动翻译，也可导入词典或配置模型。保存译文后可导出 .ntpack。'
  return '可直接查看原文或导入词典。使用「开始翻译」前，请配置本地模型或服务商密钥。'
})

function openPipeline(mode: 'existing' | 'autonomous') {
  pipelineMode.value = mode
  app.workbenchTab = 'pipeline'
}
</script>

<template>
  <section
    aria-label="首次成功向导"
    class="kt-surface kt-border flex max-h-[32vh] shrink-0 flex-wrap items-center gap-x-5 gap-y-2 overflow-y-auto border-b px-5 py-3 text-xs"
  >
    <div class="min-w-0 flex-1 basis-72 space-y-1" aria-live="polite">
      <h2 class="flex flex-wrap items-center gap-x-2 gap-y-1 font-semibold">
        <component :is="succeeded ? CheckCircle2 : Compass" class="h-4 w-4 text-[var(--accent)]" />
        首次成功向导 · {{ heading }}
        <span class="kt-text-sec truncate font-normal">
          {{ getEngineDisplayName(project.engine) }}
          <template v-if="!official && !ocrOnly"> · {{ caps.tierLabel }}</template>
        </span>
      </h2>
      <template v-if="!official && !ocrOnly">
        <ol aria-label="向导进度" class="flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
          <li v-for="(step, index) in steps" :key="index" class="inline-flex items-center gap-1">
            <CheckCircle2 v-if="step.done" aria-hidden="true" class="h-3.5 w-3.5 text-[var(--emerald)]" />
            <Circle v-else aria-hidden="true" class="kt-text-sec h-3.5 w-3.5" />
            <span class="sr-only">{{ step.done ? '已完成' : '未完成' }}</span>{{ step.text }}
          </li>
        </ol>
        <p v-if="!caps.canMount"><template v-if="caps.extractionLabel">{{ caps.extractionLabel }} · </template>仅离线处理和 OCR，无法挂载</p>
        <p v-else-if="caps.engine === 'unity'">挂载需 BepInEx 和 XUnity.AutoTranslator</p>
        <p v-if="caps.extractionReason && (kirikiri || (caps.engine === 'wolf' && total))"
          class="kt-text-sec line-clamp-2 break-all" :title="caps.extractionReason">{{ caps.extractionReason }}</p>
      </template>
      <p class="kt-text-sec line-clamp-2 break-all leading-relaxed" :title="hint">{{ hint }}</p>
      <p v-if="exported && !official && !ocrOnly" class="truncate font-mono select-text" :title="exported.path">{{ exported.path }}</p>
    </div>
    <div class="flex max-w-full flex-wrap items-center gap-1.5 lg:max-w-[48%]">
      <template v-if="!official && !ocrOnly && !delivered">
        <button v-if="!onSteps" type="button" @click="openPipeline('autonomous')">
          {{ total ? '去翻译' : '去提取文本' }}
        </button>
        <button v-if="total && !viewed && app.workbenchTab !== 'proofread'" type="button" class="kt-accent-btn" @click="app.workbenchTab = 'proofread'">查看原文与译文</button>
        <button v-if="!existing && (!emptyResult || kirikiri)" type="button" @click="openPipeline('existing')">导入现成词典</button>
        <button v-if="total && !existing" type="button" @click="app.openSettingsTab('llm')">配置模型</button>
        <button v-if="caps.canMount && translated && total && !mounted" type="button" :disabled="mounting || launching" @click="$emit('toggleMount')">
          <Loader2 v-if="mounting" class="h-3.5 w-3.5 animate-spin" />挂载译文
        </button>
        <button v-if="reviewed && canExport && !exported && app.workbenchTab !== 'export'" type="button" @click="app.workbenchTab = 'export'">去导出</button>
      </template>
      <template v-if="!official && (ocrOnly || emptyResult || !caps.canMount)">
        <button type="button" @click="$emit('toggleOverlay')">局内 OCR 伴随窗</button>
        <button v-if="app.workbenchTab !== 'ocr'" type="button" @click="app.workbenchTab = 'ocr'">图片 OCR</button>
      </template>
      <button v-if="!official && (ocrOnly || emptyResult)" type="button" @click="app.openSettingsTab('llm')">配置模型</button>
      <button v-if="!running && (official || mounted)" type="button" class="kt-accent-btn" :disabled="launching || mounting" @click="$emit('launch', false)">
        <Loader2 v-if="launching" class="h-3.5 w-3.5 animate-spin" />启动游戏
      </button>
      <button v-if="!running && !official && (mounted || ocrOnly || emptyResult || !caps.canMount || delivered)" type="button" :disabled="launching || mounting" @click="$emit('launch', true)">
        <Loader2 v-if="launching" class="h-3.5 w-3.5 animate-spin" />启动原版
      </button>
      <button v-if="mounted && !official && !running" type="button" :disabled="mounting || launching" @click="$emit('toggleMount')">
        <Loader2 v-if="mounting" class="h-3.5 w-3.5 animate-spin" />卸载还原
      </button>
      <button type="button" class="kt-text-sec" title="可在游戏库的更多操作中重新打开" @click="guide.setActive(false)">{{ canFinish ? '完成向导' : '跳过向导' }}</button>
    </div>
  </section>
</template>

<style scoped>
button {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.4rem 0.625rem;
  border: 1px solid var(--border-subtle);
  border-radius: 0.5rem;
}
button:disabled { opacity: 0.5; }
button:hover:enabled { border-color: var(--accent); }
</style>
