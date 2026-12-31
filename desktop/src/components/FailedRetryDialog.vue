<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { startRetranslate, type RetryPreview } from '@/api/workbench'
import type { TaskItem } from '@/api/projects'

const props = defineProps<{ projectId: string; task?: TaskItem }>()
const emit = defineEmits<{ close: []; started: [taskId: string] }>()
const dialog = ref<HTMLDialogElement>()
const preview = ref<RetryPreview>()
const error = ref('')
const busy = ref(false)
const page = ref(0)
const size = 30
const targets = computed(() => preview.value?.texts.slice(page.value * size, (page.value + 1) * size))
const queueId = props.task?.result?.queue_id ?? props.task?.queue_id
const binding = queueId ? { retry_task_id: props.task?.id, retry_queue_id: queueId } : undefined

async function load() {
  error.value = ''
  busy.value = true
  page.value = 0
  try {
    const result = binding
      ? await startRetranslate(props.projectId, 'failed', binding)
      : await startRetranslate(props.projectId, 'failed')
    if (!result.preview_token || result.scope !== (binding ? 'task' : 'project')) {
      throw new Error('未能核对重试范围，请刷新任务')
    }
    preview.value = result
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法预览失败项'
  } finally {
    busy.value = false
  }
}

async function submit() {
  if (busy.value || !preview.value?.texts.length) return
  busy.value = true
  try {
    const result = await startRetranslate(props.projectId, 'failed', {
      ...binding, preview_token: preview.value.preview_token, confirmed: true,
    })
    emit('started', result.task_id)
  } catch (err) {
    preview.value = undefined
    error.value = err instanceof Error ? err.message : '请重新预览失败项'
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  dialog.value?.showModal?.()
  void load()
})
</script>

<template>
  <dialog ref="dialog" aria-labelledby="retry-title" @cancel.prevent="!busy && emit('close')"
    class="kt-surface kt-border m-auto w-[min(32rem,90vw)] space-y-3 rounded-xl border p-5 text-sm text-[var(--text-primary)] backdrop:bg-black/50">
    <h2 id="retry-title" class="font-semibold">{{ binding ? '本次任务失败项' : '项目失败项' }}</h2>
    <p v-if="task && !binding" class="text-[var(--amber)]">旧记录缺少任务范围。以下是当前安装的项目失败项，可能包含其他任务。</p>
    <p v-if="error" role="alert" class="break-words text-[var(--amber)]">{{ error }}</p>
    <template v-if="preview">
      <p class="kt-text-sec break-all text-xs">{{ projectId }} · {{ preview.installation }}</p>
      <template v-if="preview.texts.length">
        <p>待重试 {{ preview.texts.length }} 条 · 预估 ¥{{ preview.estimated.cost_cny.toFixed(4) }}
          <span v-if="preview.estimated.context_lines"> · 含上下文 {{ preview.estimated.context_lines }} 行
            <template v-if="preview.estimated.context_cost_cny != null">（¥{{ preview.estimated.context_cost_cny.toFixed(4) }}）</template>
          </span>
        </p>
        <ol class="kt-border max-h-[40vh] divide-y divide-[var(--border-subtle)] overflow-y-auto rounded border px-3">
          <li v-for="text in targets" :key="text" class="py-2 text-xs break-words whitespace-pre-wrap">
            <p>{{ text }}</p>
            <p v-if="preview.reasons?.[text]" class="kt-text-sec mt-1">{{ preview.reasons[text] }}</p>
          </li>
        </ol>
        <div v-if="preview.texts.length > size" class="flex justify-between text-xs">
          <button :disabled="!page" @click="page--">上一页</button>
          {{ page + 1 }} / {{ Math.ceil(preview.texts.length / size) }}
          <button :disabled="(page + 1) * size >= preview.texts.length" @click="page++">下一页</button>
        </div>
      </template>
      <p v-else>当前安装没有仍待翻译的失败项。</p>
    </template>
    <div class="flex items-center justify-end gap-3 text-xs">
      <span v-if="busy" role="status">{{ preview ? '正在提交…' : '核对中…' }}</span>
      <button type="button" :disabled="busy" @click="emit('close')">关闭</button>
      <button v-if="error" type="button" :disabled="busy" @click="load">重新预览</button>
      <button v-if="preview?.texts.length" type="button" class="kt-accent-btn rounded-lg px-3 py-2 disabled:opacity-50"
        :disabled="busy" @click="submit">确认重试{{ binding ? '本次任务' : '项目' }}失败项</button>
    </div>
  </dialog>
</template>
