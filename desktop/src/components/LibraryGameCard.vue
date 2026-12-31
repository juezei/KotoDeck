<script setup lang="ts">
import { computed } from 'vue'
import { Check, Play, Star } from 'lucide-vue-next'
import { getCoverUrl, getTranslationProgress } from '@/api/client'
import type { WorkCard } from '@/api/workGroups'
import { chineseLocalizationLabel, showChineseLocalization, verifiedOfficial } from '@/api/chineseLocalization'
import { getProjectCapabilities, getProjectDisplayTitle, getProjectSubtitle, getTaskPercent, type TaskItem } from '@/api/projects'
import CoverImage from '@/components/CoverImage.vue'
import { getPlayStatusMeta } from '@/constants/playStatus'

const props = defineProps<{
  project: WorkCard
  translationTask?: TaskItem
  portraitMode: boolean
  canLoadCovers: boolean
  coverRev: number
  selected: boolean
  batchMode: boolean
  launching: boolean
}>()

const emit = defineEmits<{
  click: []
  dblclick: []
  launch: []
  openWorkGroup: []
}>()

const versionCount = computed(() => props.project.installations?.length || props.project.version_count || 0)
const engineCaps = computed(() => getProjectCapabilities(props.project))

const displayTitle = computed(() => getProjectDisplayTitle(props.project))
const subtitle = computed(() => getProjectSubtitle(props.project))

const statusBadge = computed(() => {
  const p = props.project
  const task = props.translationTask
  if (task) {
    const percent = getTaskPercent(task)
    const phase = typeof task.progress === 'object' ? task.progress?.phase : undefined
    const otherStage = phase && ['extract', 'profiles', 'extract_terms', 'mount', 'done'].includes(phase)
    const label = otherStage ? '流水线运行中' : '翻译中'
    return {
      label: percent > 0 ? `${label} ${percent}%` : label,
      title: task.title,
      textClass: 'text-[var(--amber)]',
      dotClass: 'bg-[var(--amber)]',
    }
  }
  if (showChineseLocalization(p)) {
    const official = verifiedOfficial(p.chinese_localization)
    return {
      label: chineseLocalizationLabel(p.chinese_localization),
      title: p.chinese_localization?.reason || p.chinese_detect_reason,
      textClass: official ? 'text-[var(--emerald)]' : 'kt-text-sec',
      dotClass: official ? 'bg-[var(--emerald)]' : 'bg-[var(--text-muted)]',
    }
  }
  if (!engineCaps.value.canStaticExtract) {
    return { label: '仅 OCR', textClass: 'text-zinc-400', dotClass: 'bg-zinc-400', title: engineCaps.value.tierTitle }
  }
  if (engineCaps.value.canMount && p.hook_installed) {
    return { label: '已挂载', textClass: 'text-[var(--accent)]', dotClass: 'bg-[var(--accent)]' }
  }
  const { total, done: translated, pct, status } = getTranslationProgress(p)
  const caps = engineCaps.value
  if (status) {
    return { label: status, title: caps.extractionReason, textClass: 'kt-text-sec', dotClass: 'bg-[var(--accent)]' }
  }
  if (caps.extractionLabel) {
    const progress = total > 0 ? `已译 ${translated} / ${total} 句` : ''
    return {
      label: p.extraction_summary ? caps.extractionLabel : caps.tierLabel,
      title: [caps.tierLabel, caps.extractionLabel, caps.extractionReason, progress].filter(Boolean).join(' · '),
      textClass: 'text-[var(--accent)]',
      dotClass: 'bg-[var(--accent)]',
    }
  }
  if (total > 0 && translated > 0) {
    if (pct >= 100) {
      return { label: '已译完', textClass: 'text-emerald-400', dotClass: 'bg-emerald-400', title: `已译完 ${translated.toLocaleString()} / ${total.toLocaleString()} 句` }
    }
    return {
      label: pct ? `已译 ${pct}%` : '已译 <1%',
      textClass: 'text-[var(--amber)]',
      dotClass: 'bg-[var(--amber)]',
      title: `已翻译 ${translated.toLocaleString()} / ${total.toLocaleString()} 句`,
    }
  }
  if (total > 0) {
    return {
      label: '已提取',
      textClass: 'text-sky-400',
      dotClass: 'bg-sky-400',
      title: `已提取 ${total.toLocaleString()} 句原文，尚未开始翻译`,
    }
  }
  if (p.has_external_translation) {
    return { label: '含汉化包', textClass: 'text-violet-400', dotClass: 'bg-violet-400', title: p.external_translation_hint || undefined }
  }
  if (engineCaps.value.tier === 'extract_only') {
    return { label: '离线提取', textClass: 'text-sky-400/90', dotClass: 'bg-sky-400/80', title: engineCaps.value.tierTitle }
  }
  return {
    label: p.last_extract_at ? '未提取到文本' : '待提取',
    title: p.last_extract_reason,
    textClass: 'kt-text-muted',
    dotClass: 'bg-[var(--text-muted)]/50',
  }
})

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}
</script>

<template>
  <article
    class="kt-surface kt-card-lazy group cursor-pointer overflow-hidden rounded-xl border transition-all"
    :class="selected ? 'border-[var(--accent)] ring-1 ring-[var(--accent)]' : 'kt-border hover:kt-border-strong'"
    @click="emit('click')"
    @dblclick="emit('dblclick')"
  >
    <div
      class="kt-elevated overflow-hidden"
      :class="portraitMode ? 'aspect-[3/4]' : 'aspect-[16/10]'"
    >
      <CoverImage
        :src="canLoadCovers ? getCoverUrl(project, coverRev) : undefined"
        :alt="displayTitle"
        :engine="project.engine"
        :is-icon="Boolean(project.cover_is_icon)"
        :evidence-size="project.cover_evidence"
        :title-regions="project.cover_evidence?.title_regions"
        :complete="project.cover_contain"
        :target-ratio="portraitMode ? 3 / 4 : 16 / 10"
        hover-zoom
      />
    </div>

    <!-- 完整显示仍可能有贴边图题，角标和操作统一留在画面外。 -->
    <div class="mt-1.5 flex h-6 items-center justify-between px-2.5">
      <div class="flex items-center gap-1">
        <span
          class="rounded-md px-2 py-0.5 text-[10.5px] font-medium"
          :class="getPlayStatusMeta(project.play_status).badgeClass"
        >
          {{ getPlayStatusMeta(project.play_status).label }}
        </span>
        <span
          v-if="project.favorite"
          class="flex h-5 w-5 items-center justify-center text-[var(--amber)]"
        >
          <Star class="h-3 w-3 fill-current" />
        </span>
      </div>

      <div
        v-if="batchMode"
        class="flex h-6 w-6 items-center justify-center rounded-full border shadow-xs"
        :class="
          selected
            ? 'border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]'
            : 'kt-border-strong kt-elevated text-transparent'
        "
      >
        <Check class="h-3.5 w-3.5" :stroke-width="2.75" />
      </div>

      <button
        v-else
        type="button"
        :disabled="launching"
        class="kt-play-btn inline-flex h-6 items-center gap-1 rounded-md px-2.5 text-[11px] font-semibold opacity-0
               shadow-md transition-opacity group-hover:opacity-100 focus-visible:opacity-100 disabled:opacity-60"
        @click.stop="emit('launch')"
      >
        <Play class="h-3 w-3 fill-current" />
        <span>{{ launching ? '启动中' : '启动' }}</span>
      </button>
    </div>

    <!-- 固定高度标题区 + 引擎/版本/RJ 元数据行 + 语义分级状态 -->
    <div class="space-y-1 px-2.5 pt-1 pb-2.5">
      <h2 class="line-clamp-1 text-xs font-semibold leading-4" :title="displayTitle">
        {{ displayTitle }}
      </h2>
      <p class="kt-text-muted min-h-[15px] truncate text-[11px] leading-[15px]" :title="subtitle || undefined">
        {{ subtitle || '\u00A0' }}
      </p>
      <p v-if="project.work_group_warning" class="line-clamp-2 break-all text-[11px] text-[var(--amber)]"
        :title="project.work_group_warning">已展开 · {{ project.work_group_warning }}</p>
      <button v-if="(project.work_group_id || project.work_group_owner_id) && !batchMode" type="button"
        class="text-[11px] text-[var(--accent)] hover:underline" @click.stop="emit('openWorkGroup')" @dblclick.stop>
        {{ project.work_group_warning ? '核对归并记录' : '查看归并安装' }}
      </button>
      <div class="kt-text-muted flex items-center justify-between gap-2 pt-0.5 font-mono text-[10.5px] tabular-nums">
        <span class="truncate">
          {{ engineCaps.engine === 'kirikiri' ? '吉里吉里' : project.engine || 'unknown' }}<template v-if="versionCount > 1"> · {{ versionCount }}版</template><template v-if="project.rj_code"> · {{ project.rj_code }}</template><template v-else-if="project.play_seconds"> · {{ formatHours(project.play_seconds) }}</template>
        </span>
        <span
          class="inline-flex shrink-0 items-center gap-1"
          :class="statusBadge.textClass"
          :title="statusBadge.title || project.external_translation_hint || undefined"
        >
          <span class="inline-block h-1.5 w-1.5 rounded-full" :class="statusBadge.dotClass" />
          {{ statusBadge.label }}
        </span>
      </div>
    </div>
  </article>
</template>
