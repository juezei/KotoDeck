<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ProjectSummary, TitleCandidate } from '@/api/client'
import { adoptProjectTitle } from '@/api/projectMetadata'
import TitleProvenance from '@/components/TitleProvenance.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { rankCommunityTitles, titleRegions } from '@/utils/communityTitles'
import TitleUsage from './TitleUsage.vue'

const props = defineProps<{ project: ProjectSummary; candidates: TitleCandidate[] }>()
const emit = defineEmits<{ adopted: [project: ProjectSummary] }>()
const app = useAppStore()
const toast = useToastStore()
const selected = ref<{ candidate: TitleCandidate; revision: string }>()
const busy = ref(false)
const preferenceKey = 'kotodeck_community_title_region'
const preference = ref('')
try {
  preference.value = localStorage.getItem(preferenceKey) || ''
} catch { /* Use the session preference when storage is unavailable. */ }
watch(preference, value => {
  try { localStorage.setItem(preferenceKey, value) } catch { /* Keep the current selection. */ }
})
const ranked = computed(() => {
  const rows = new Map(props.candidates.map(item => [item.id, item]))
  for (const item of props.project.title_candidates || []) {
    const searched = rows.get(item.id)
    if (!searched) rows.set(item.id, item)
    else {
      const saved = item.usage_revision || ''
      const fetched = searched.usage_revision || ''
      const newer = saved.length > fetched.length || (saved.length === fetched.length && saved >= fetched)
      const current = newer && item.usage_evidence ? item : searched
      rows.set(item.id, { ...(item.confirmed ? item : searched), usage_evidence: current.usage_evidence })
    }
  }
  return rankCommunityTitles(Array.from(rows.values()), preference.value)
})

watch([() => props.project.id, () => props.project.active_installation_id || props.project.game_dir, () => props.project.release_id],
  () => { selected.value = undefined })

async function confirm() {
  const choice = selected.value
  if (!choice || busy.value) return
  const projectId = props.project.id
  busy.value = true
  try {
    const { project } = await adoptProjectTitle(projectId, choice.candidate.id, choice.revision, choice.candidate.relation === 'uncertain')
    const updated = app.upsertProject(project)
    if (props.project.id === projectId) emit('adopted', updated)
    selected.value = undefined
    toast.success('已采用中文译名')
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '采用中文译名失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section v-if="ranked.rows.length" aria-label="译名候选" class="kt-border space-y-2 rounded-lg border p-3">
    <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
      <h4 class="font-semibold">译名候选</h4>
      <label v-if="ranked.summaries.size" class="kt-text-sec">社区用法偏好
        <select v-model="preference" class="kt-elevated rounded p-1" aria-label="社区用法偏好">
          <option value="">不限地区</option>
          <option v-for="(label, key) in titleRegions" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
    </div>
    <p v-if="project.title_machine_review" class="text-xs text-[var(--amber)]">历史机翻译名待复核，确认后可重新显示。</p>
    <ul class="max-h-64 space-y-2 overflow-y-auto">
      <li v-for="item in ranked.rows" :key="item.id" class="kt-border flex flex-wrap items-start justify-between gap-2 border-b p-2 text-xs">
        <div class="min-w-0 flex-1">
          <p class="break-words font-semibold">{{ item.text }}</p>
          <TitleProvenance :item="{ title_zh_kind: item.kind, title_zh_source: item.source,
            title_zh_locale: item.language || '语言未标注', external_id: item.external_id }" />
          <p class="kt-text-sec truncate" :title="item.edition">{{ item.release_id || item.edition || '发行版未标注' }}</p>
          <p v-if="item.original_text !== item.text" class="kt-text-sec truncate" :title="item.original_text">商店原文 {{ item.original_text }}</p>
          <p v-if="item.relation !== 'same'" class="break-words text-[var(--amber)]">{{ item.reason || '请核对候选所属发行版' }}</p>
          <TitleUsage v-if="ranked.summaries.has(item.id)" :key="project.id + item.id" :project="project"
            :item="item" :summary="ranked.summaries.get(item.id)" />
        </div>
        <div class="space-y-1 text-right">
          <p class="kt-text-sec">{{ item.confirmed ? '已确认' : '未确认' }}</p>
          <button v-if="item.relation !== 'conflict' && !(item.confirmed && project.title_zh === item.text)"
            type="button" class="kt-border rounded-md border px-2 py-1 text-[var(--accent)] disabled:opacity-50"
            :disabled="busy" @click="selected = { candidate: item, revision: project.title_zh_revision || '' }">只采用译名</button>
        </div>
      </li>
    </ul>
    <div v-if="selected" class="kt-elevated kt-border space-y-2 rounded-md border p-2 text-xs" aria-live="polite">
      <p class="break-words">采用「{{ selected.candidate.text }}」为中文展示名？</p>
      <p v-if="selected.candidate.relation === 'uncertain'" class="text-[var(--amber)]">请先核对编号、作品原名与发行版，确认候选属于当前作品。</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="kt-border rounded border px-2 py-1" :disabled="busy" @click="selected = undefined">取消</button>
        <button type="button" class="kt-accent-btn rounded px-2 py-1 disabled:opacity-50" :disabled="busy" @click="confirm">
          {{ busy ? '正在采用…' : '确认采用' }}
        </button>
      </div>
    </div>
  </section>
</template>
