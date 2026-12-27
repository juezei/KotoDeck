<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, Compass, FolderSearch, Loader2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { getProjectCapabilities, getEngineDisplayName, getProjectDisplayTitle } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useFirstGuide } from '@/stores/firstGuide'

const props = defineProps<{ project: ProjectSummary | null; adding: boolean }>()
defineEmits<{ scan: []; add: [] }>()
const guide = useFirstGuide()
const app = useAppStore()
const caps = computed(() => getProjectCapabilities(props.project))
const official = computed(() => props.project?.translation_mode === 'official_zh')

function continueGuide() {
  if (!props.project) return
  const tab = official.value || !caps.value.canStaticExtract ? 'overview' : 'pipeline'
  app.openWorkbench(props.project.id, tab)
}
</script>

<template>
  <section
    aria-label="首次成功向导"
    tabindex="-1"
    class="kt-surface mb-5 flex flex-wrap items-center gap-4 rounded-xl border p-4 text-xs"
    :class="{ 'mx-auto mt-8 max-w-2xl sm:p-6': !project }"
  >
    <div class="min-w-0 flex-1 basis-56 space-y-1.5" aria-live="polite">
      <h2 class="flex items-center gap-2 text-sm font-semibold">
        <Compass class="h-4 w-4 shrink-0 text-[var(--accent)]" />首次成功向导 · {{ project ? '已入库' : '第 1 步 · 选择游戏' }}
      </h2>
      <template v-if="project">
        <p class="truncate font-medium" :title="getProjectDisplayTitle(project)">{{ getProjectDisplayTitle(project) }}</p>
        <p class="kt-text-sec break-all">
          {{ getEngineDisplayName(project.engine) }} · {{ official ? '自带官中' : caps.tierLabel }}
          <template v-if="!official && caps.extractionLabel"> · {{ caps.extractionLabel }}</template>
        </p>
      </template>
      <p v-else class="kt-text-sec leading-relaxed">
        游戏库还是空的。扫描存放游戏的目录，勾选一款入库。向导会根据引擎带你提取原文、查看或翻译，再挂载或导出。仅支持 OCR 的游戏可用伴随窗读屏。跳过后可从「更多操作」重开。
      </p>
    </div>
    <div class="flex flex-wrap items-center gap-2" :class="{ 'w-full': !project }">
      <button v-if="project" type="button" class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-2 font-medium" @click="continueGuide">
        继续向导 <ArrowRight class="h-3.5 w-3.5" />
      </button>
      <template v-else>
        <button type="button" class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-2 font-medium" @click="$emit('scan')">
          <FolderSearch class="h-4 w-4" />去扫盘入库
        </button>
        <button type="button" :disabled="adding" class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 disabled:opacity-50" @click="$emit('add')">
          <Loader2 v-if="adding" class="h-3.5 w-3.5 animate-spin" />添加单个游戏
        </button>
      </template>
      <button type="button" class="kt-text-sec rounded-lg px-2 py-2 hover:bg-[var(--bg-hover)]" title="可在游戏库的更多操作中重新打开" @click="guide.setActive(false)">跳过向导</button>
    </div>
  </section>
</template>
