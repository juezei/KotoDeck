<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { ChineseLocalizationSource, ProjectSummary } from '@/api/client'
import { chineseLocalizationLabel, previewChineseTranslations, reviewChineseLocalization } from '@/api/chineseLocalization'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const app = useAppStore()
const toast = useToastStore()
const localization = computed(() => props.project.chinese_localization)
const installId = computed(() => props.project.active_installation_id ?? '')
const hasManualTag = computed(() => Boolean(localization.value?.manual_source))
const manualEvidence = computed(() => {
  const note = localization.value?.manual_evidence
  return Array.isArray(note) ? note.join('\n') : note ?? ''
})
const source = ref<ChineseLocalizationSource>('unknown')
const evidence = ref('')
const editing = ref(false)
const busy = ref<'save' | 'clear' | 'preview'>()
const feedback = ref<{ type: 'success' | 'error'; message: string }>()
const editButton = ref<HTMLButtonElement>()
const sourceSelect = ref<HTMLSelectElement>()
const preview = ref<Awaited<ReturnType<typeof previewChineseTranslations>>>()

watch([() => props.project.id, installId, () => props.project.game_dir], () => {
  preview.value = undefined
  editing.value = false
  feedback.value = undefined
})

async function editEvidence() {
  source.value = localization.value?.manual_source ?? 'unknown'
  evidence.value = manualEvidence.value
  feedback.value = undefined
  editing.value = true
  await nextTick()
  sourceSelect.value?.focus()
}

async function closeEditor() {
  editing.value = false
  await nextTick()
  editButton.value?.focus()
}

async function saveEvidence(clear = false) {
  const pid = props.project.id
  const id = installId.value
  const path = props.project.game_dir
  if (busy.value || !id || !path) return
  feedback.value = undefined
  busy.value = clear ? 'clear' : 'save'
  const isCurrent = () => pid === props.project.id && id === installId.value && path === props.project.game_dir
  try {
    const result = await reviewChineseLocalization(pid, id, {
      manual_source: clear ? null : source.value,
      expected_game_dir: path,
      manual_evidence: clear ? '' : evidence.value.trim(),
    })
    const current = app.projects.find(project => project.id === pid)
    if (current) {
      const active = current.active_installation_id === id && current.game_dir === path
      const installations = current.installations?.map(install => install.id === id && install.game_dir === path
        ? { ...install, chinese_localization: result.localization } : install)
      app.upsertProject({
        ...current,
        installations,
        ...(active && { chinese_localization: result.localization }),
      })
    }
    const action = clear ? '已清除手动标签' : '已保存手动标签'
    const message = `${action}（${chineseLocalizationLabel(result.localization)}）`
    toast.success(message)
    if (isCurrent()) {
      feedback.value = { type: 'success', message }
      editing.value = false
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : clear ? '清除标签失败' : '保存标签失败'
    toast.error(message)
    if (isCurrent()) feedback.value = { type: 'error', message }
  } finally {
    busy.value = undefined
    if (isCurrent() && !editing.value) await closeEditor()
  }
}

async function loadPreview(offset = 0) {
  const pid = props.project.id
  const id = installId.value
  const path = props.project.game_dir
  if (busy.value) return
  busy.value = 'preview'
  try {
    const result = await previewChineseTranslations(pid, id, offset)
    if (pid === props.project.id && id === installId.value && path === props.project.game_dir) {
      preview.value = result
    }
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '读取内置译文失败')
  } finally {
    busy.value = undefined
  }
}
</script>

<template>
  <section v-if="project.game_dir" class="kt-surface kt-border space-y-3 rounded-xl border p-4 text-xs" aria-label="安装中文标签">
    <div class="flex flex-wrap items-center gap-2">
      <h3 class="font-semibold">安装中文标签</h3>
      <span class="kt-elevated kt-border rounded-md border px-2 py-0.5">
        {{ chineseLocalizationLabel(localization) }}
      </span>
      <span class="kt-text-sec">标签仅用于展示</span>
      <div class="ml-auto flex flex-wrap gap-2">
        <button v-if="installId" ref="editButton" type="button" class="kt-border rounded-md border px-2.5 py-1 disabled:opacity-50"
          :aria-expanded="editing" :disabled="!!busy || editing" @click="editEvidence">
          手动标记
        </button>
        <button type="button" class="kt-border rounded-md border px-2.5 py-1 disabled:opacity-50" :disabled="!!busy"
          @click="preview ? preview = undefined : loadPreview()">
          {{ busy === 'preview' ? '正在读取…' : preview ? '收起译文对照' : '预览内置译文' }}
        </button>
      </div>
    </div>
    <p v-if="hasManualTag && manualEvidence" class="kt-text-sec whitespace-pre-wrap break-all">{{ manualEvidence }}</p>
    <form v-if="editing" class="kt-border rounded-lg border p-3" @submit.prevent="saveEvidence()"
      @keydown.esc.prevent="!busy && closeEditor()">
      <fieldset class="grid min-w-0 gap-2 sm:grid-cols-2" :disabled="!!busy">
        <label class="grid min-w-0 gap-1">
          手动标签
          <select ref="sourceSelect" v-model="source" class="kt-elevated kt-border rounded-md border p-1.5">
            <option value="unknown">未知</option>
            <option value="official">官中</option>
            <option value="community">精翻</option>
            <option value="machine">机翻</option>
          </select>
        </label>
        <label class="grid min-w-0 gap-1 sm:col-span-2">
          标签备注（选填）
          <textarea v-model="evidence" class="kt-elevated kt-border rounded-md border p-2" maxlength="2000"
            placeholder="例如与当前安装匹配的发行说明、汉化说明或译文生成记录" />
        </label>
        <div class="flex flex-wrap gap-2 sm:col-span-2">
          <button type="submit" class="kt-accent-btn rounded-md px-2.5 py-1 disabled:opacity-50">{{ busy === 'save' ? '正在保存…' : '保存标签' }}</button>
          <button v-if="hasManualTag" type="button"
            class="kt-border rounded-md border px-2.5 py-1 disabled:opacity-50" @click="saveEvidence(true)">
            {{ busy === 'clear' ? '正在清除…' : '清除标签' }}
          </button>
          <button type="button" class="kt-border rounded-md border px-2.5 py-1 disabled:opacity-50" @click="closeEditor">取消</button>
        </div>
      </fieldset>
    </form>
    <p v-if="feedback?.type === 'error'" role="alert" class="break-words text-[var(--rose)]">{{ feedback.message }}</p>
    <p v-else role="status" class="kt-text-sec break-words">{{ feedback?.message }}</p>
    <div v-if="preview" class="space-y-2">
      <p v-if="preview.reason && localization?.comparison_state !== 'unknown'" class="kt-text-sec">{{ preview.reason }}</p>
      <div v-if="preview.rows.length" class="kt-border max-h-80 overflow-auto rounded-md border">
        <table class="w-full table-fixed text-left">
          <thead class="kt-elevated sticky top-0">
            <tr><th class="p-2">原文</th><th class="p-2">安装内译文</th><th class="p-2">项目词库</th></tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in preview.rows" :key="index" class="kt-border border-t align-top">
              <td class="whitespace-pre-wrap break-words p-2">{{ row.src }}<small class="kt-text-muted block">{{ row.file }}{{ row.line ? ' · ' + row.line : '' }}</small></td>
              <td class="whitespace-pre-wrap break-words p-2">{{ row.dst }}</td>
              <td class="whitespace-pre-wrap break-words p-2">{{ row.cached || '待译' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="preview.offset || preview.has_more" class="flex gap-2">
        <button type="button" class="kt-border rounded-md border px-2 py-1" :disabled="!!busy || !preview.offset" @click="loadPreview(preview.offset - preview.limit)">上一页</button>
        <button type="button" class="kt-border rounded-md border px-2 py-1" :disabled="!!busy || !preview.has_more" @click="loadPreview(preview.offset + preview.limit)">下一页</button>
      </div>
    </div>
  </section>
</template>
