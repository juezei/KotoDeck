<script setup lang="ts">
import { ref } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { undoExtraction } from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const fields = { characters: '角色卡', positions: '原文位置', scenes: '场景', runtime: '运行期独有句' }
export interface SnapshotReview {
  token: string
  before: Record<keyof typeof fields, number>
  after: Record<keyof typeof fields, number>
  removed_names: string[]
  removed_sources: number
}
const props = defineProps<{ project: ProjectSummary; preview?: SnapshotReview; disabled: boolean }>()
defineEmits<{ apply: [token: string]; close: [] }>()
const app = useAppStore()
const toast = useToastStore()
const busy = ref(false)
async function undo() {
  const token = props.project.extraction_undo_token
  if (!token || busy.value || props.disabled) return
  busy.value = true
  try {
    const { project } = await undoExtraction(props.project.id, token)
    app.upsertProject(project)
    toast.success('已恢复上次原文与人设')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤回失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="kt-surface kt-border flex flex-wrap items-center gap-3 rounded-xl border p-3 text-xs">
    <template v-if="preview">
      <strong>重提预览</strong>
      <span v-for="(name, field) in fields" :key="field" :class="{ 'text-[var(--amber)]': preview.after[field] < preview.before[field] }">
        {{ name }} {{ preview.before[field] }} → {{ preview.after[field] }}
      </span>
      <span v-if="preview.removed_sources">将移出 {{ preview.removed_sources }} 条原文</span>
      <span v-if="preview.removed_names.length" class="truncate">移出角色 {{ preview.removed_names.join('、') }}</span>
      <button class="kt-accent-btn rounded-md px-3 py-2" :disabled="disabled" @click="$emit('apply', preview.token)">应用重提</button>
      <button :disabled="disabled" @click="$emit('close')">取消</button>
    </template>
    <template v-else>
      <span class="kt-text-sec">撤回会恢复上次原文和人设，保留词库译文。</span>
      <button class="text-[var(--accent)]" :disabled="disabled || busy" @click="undo">{{ busy ? '正在撤回' : '撤回重提' }}</button>
    </template>
  </section>
</template>
