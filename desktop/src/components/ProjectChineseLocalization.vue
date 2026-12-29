<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ChineseLocalization, ProjectSummary } from '@/api/client'
import { chineseLocalizationLabel, previewChineseTranslations, reviewChineseLocalization } from '@/api/chineseLocalization'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const app = useAppStore()
const toast = useToastStore()
const localization = computed(() => props.project.chinese_localization)
const installId = computed(() => props.project.active_installation_id ?? '')
const present = ref<'present' | 'absent' | 'uncertain'>('uncertain')
const source = ref<ChineseLocalization['source']>('unknown')
const evidence = ref('')
const editing = ref(false)
const busy = ref(false)
const preview = ref<Awaited<ReturnType<typeof previewChineseTranslations>>>()

watch(() => [props.project.id, installId.value, props.project.game_dir], () => {
  preview.value = undefined
  editing.value = false
})

function editEvidence() {
  present.value = localization.value?.has_chinese === true ? 'present'
    : localization.value?.has_chinese === false ? 'absent' : 'uncertain'
  source.value = localization.value?.source ?? 'unknown'
  evidence.value = localization.value?.reviewed ? localization.value.reason : ''
  editing.value = true
}

async function saveEvidence() {
  const pid = props.project.id
  const id = installId.value
  const path = props.project.game_dir
  busy.value = true
  try {
    await reviewChineseLocalization(pid, id, {
      has_chinese: present.value === 'uncertain' ? null : present.value === 'present',
      source: present.value === 'present' ? source.value : 'unknown',
      evidence: evidence.value.trim(),
      expected_game_dir: path,
    })
    await app.refreshProjects({ preserveOrder: true })
    editing.value = false
    toast.success('已保存该安装的中文核验依据')
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '保存核验结果失败')
  } finally {
    busy.value = false
  }
}

async function loadPreview(offset = 0) {
  const pid = props.project.id
  const id = installId.value
  const path = props.project.game_dir
  busy.value = true
  try {
    const result = await previewChineseTranslations(pid, id, offset)
    if (pid === props.project.id && id === installId.value && path === props.project.game_dir) {
      preview.value = result
    }
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '读取内置译文失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section v-if="project.game_dir" class="kt-surface kt-border space-y-3 rounded-xl border p-4 text-xs" aria-label="安装中文来源">
    <div class="flex flex-wrap items-center gap-2">
      <h3 class="font-semibold">安装中文来源</h3>
      <span class="kt-elevated kt-border rounded-md border px-2 py-0.5" :title="localization?.reason">
        {{ chineseLocalizationLabel(localization) }}
      </span>
      <div class="ml-auto flex gap-2">
        <button v-if="installId" type="button" class="kt-border rounded-md border px-2.5 py-1" :disabled="busy" @click="editEvidence">
          核验来源
        </button>
        <button type="button" class="kt-border rounded-md border px-2.5 py-1" :disabled="busy"
          @click="preview ? preview = undefined : loadPreview()">
          {{ preview ? '收起译文对照' : '预览内置译文' }}
        </button>
      </div>
    </div>
    <ul v-if="localization?.evidence.length" class="kt-text-sec space-y-1 break-all">
      <li v-for="(item, index) in localization.evidence" :key="index">{{ item }}</li>
    </ul>
    <form v-if="editing" class="kt-border grid gap-2 rounded-lg border p-3 sm:grid-cols-2" @submit.prevent="saveEvidence">
      <label class="grid gap-1">
        中文情况
        <select v-model="present" class="kt-elevated kt-border rounded-md border p-1.5">
          <option value="uncertain">待核验</option>
          <option value="present">含中文</option>
          <option value="absent">无中文</option>
        </select>
      </label>
      <label v-if="present === 'present'" class="grid gap-1">
        已核验来源
        <select v-model="source" class="kt-elevated kt-border rounded-md border p-1.5">
          <option value="unknown">来源未知</option>
          <option value="official">官方中文</option>
          <option value="community">社区汉化</option>
          <option value="machine">内置机翻</option>
        </select>
      </label>
      <label class="grid gap-1 sm:col-span-2">
        当前安装版本的核验依据
        <textarea v-model="evidence" class="kt-elevated kt-border rounded-md border p-2" required maxlength="2000"
          placeholder="例如与当前安装匹配的发行说明、汉化说明或译文生成记录" />
      </label>
      <div class="flex gap-2 sm:col-span-2">
        <button type="submit" class="kt-accent-btn rounded-md px-2.5 py-1" :disabled="busy || !evidence.trim()">保存核验</button>
        <button type="button" class="kt-border rounded-md border px-2.5 py-1" @click="editing = false">取消</button>
      </div>
    </form>
    <div v-if="preview" class="space-y-2">
      <p v-if="preview.reason" class="kt-text-sec">{{ preview.reason }}</p>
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
        <button type="button" class="kt-border rounded-md border px-2 py-1" :disabled="busy || !preview.offset" @click="loadPreview(preview.offset - preview.limit)">上一页</button>
        <button type="button" class="kt-border rounded-md border px-2 py-1" :disabled="busy || !preview.has_more" @click="loadPreview(preview.offset + preview.limit)">下一页</button>
      </div>
    </div>
  </section>
</template>
