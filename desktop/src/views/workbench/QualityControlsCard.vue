<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { BookOpen, CheckCheck, Loader2, Palette } from 'lucide-vue-next'
import {
  fetchSceneSummaries,
  fetchStylePresets,
  generateSceneSummaries,
  startProjectProofread,
  type StylePresetItem,
} from '@/api/quality'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  projectId: string
  modelValue: string
  budgetLimitCny?: number
  disabled?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: string): void
  (e: 'started', taskId: string, label: string): void
}>()

const toast = useToastStore()
const presets = ref<StylePresetItem[]>([
  { id: 'default', name: '标准自然口语', description: '自然流畅、符合角色语气的通用风格' },
  { id: 'galgame_daily', name: '日常恋爱 / Galgame', description: '口语轻快细腻，保留角色口癖与称谓层次' },
  { id: 'light_novel', name: '日系轻小说', description: '轻小说叙事节奏，不擅自添加代词' },
  { id: 'fantasy_rpg', name: '奇幻 RPG / 史诗', description: '世界观凝练，技能道具简洁统一' },
  { id: 'literal_faithful', name: '忠实直译 / 考据', description: '尽量贴合原句信息与结构' },
  { id: 'adult_explicit', name: '成人向直白自然', description: '亲密描写直接自然，避免翻译腔' },
])
const summaryCount = ref(0)
const onlyIssues = ref(false)
const busy = ref<'summary' | 'proofread' | null>(null)

const currentDesc = computed(
  () => presets.value.find((p) => p.id === props.modelValue)?.description || ''
)

async function loadMeta() {
  try {
    const [pRes, sRes] = await Promise.all([
      fetchStylePresets().catch(() => null),
      fetchSceneSummaries(props.projectId).catch(() => null),
    ])
    if (pRes?.presets?.length) presets.value = pRes.presets
    if (sRes?.summaries) summaryCount.value = Object.keys(sRes.summaries).length
  } catch {
    // ignore
  }
}

async function handleGenerateSummaries() {
  busy.value = 'summary'
  try {
    const res = await generateSceneSummaries(props.projectId, false)
    emit('started', res.task_id, '生成章节摘要')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动章节摘要生成失败')
  } finally {
    busy.value = null
  }
}

async function handleProofread() {
  busy.value = 'proofread'
  try {
    const payload: Record<string, unknown> = {
      style_preset: props.modelValue,
      only_issues: onlyIssues.value,
      respect_locked: true,
    }
    if (props.budgetLimitCny && props.budgetLimitCny > 0) {
      payload.budget_limit_cny = props.budgetLimitCny
    }
    const res = await startProjectProofread(props.projectId, payload)
    emit('started', res.task_id, '独立审校润色')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动独立校对失败')
  } finally {
    busy.value = null
  }
}

onMounted(loadMeta)
</script>

<template>
  <div class="rounded-xl border border-zinc-200 bg-white p-4 text-xs dark:border-white/10 dark:bg-zinc-900">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-2">
        <Palette class="h-4 w-4 text-indigo-500" />
        <span class="text-sm font-semibold">翻译质量增强</span>
        <select
          :value="modelValue"
          aria-label="翻译风格预设"
          class="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
          @change="(e) => emit('update:modelValue', (e.target as HTMLSelectElement).value)"
        >
          <option v-for="p in presets" :key="p.id" :value="p.id">
            {{ p.name }}
          </option>
        </select>
        <span class="text-[11px] text-zinc-500 dark:text-zinc-400">
          已生成章节摘要 {{ summaryCount }} 章
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          :disabled="disabled || busy !== null"
          class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleGenerateSummaries"
        >
          <Loader2 v-if="busy === 'summary'" class="h-3.5 w-3.5 animate-spin" />
          <BookOpen v-else class="h-3.5 w-3.5 text-indigo-500" />
          <span>生成章节摘要</span>
        </button>

        <label class="inline-flex cursor-pointer items-center gap-1 text-[11px] text-zinc-500 dark:text-zinc-400">
          <input v-model="onlyIssues" type="checkbox" />
          <span>仅校对质检异常</span>
        </label>

        <button
          type="button"
          :disabled="disabled || busy !== null"
          class="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 px-2.5 py-1.5 text-xs font-medium text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300"
          @click="handleProofread"
        >
          <Loader2 v-if="busy === 'proofread'" class="h-3.5 w-3.5 animate-spin" />
          <CheckCheck v-else class="h-3.5 w-3.5" />
          <span>独立校对</span>
        </button>
      </div>
    </div>

    <p v-if="currentDesc" class="mt-2 text-[11px] text-zinc-500 dark:text-zinc-400">
      {{ currentDesc }}（自动结合角色语气、章节摘要与已锁定译名）
    </p>
  </div>
</template>
