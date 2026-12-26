<script setup lang="ts">
import { ref, watch } from 'vue'
import { Loader2, Replace, X } from 'lucide-vue-next'
import { batchReplaceTranslations, type BatchReplaceResult } from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ projectId: string }>()
const emit = defineEmits<{
  close: []
  replaced: []
}>()

const app = useAppStore()
const toast = useToastStore()

const findText = ref('')
const replaceText = ref('')
const includeLocked = ref(false)
const caseSensitive = ref(true)
const busy = ref(false)
const preview = ref<BatchReplaceResult | null>(null)
watch(() => props.projectId, () => { preview.value = null })

async function handlePreview() {
  if (busy.value) return
  if (!findText.value) {
    toast.info('请输入要查找的译文关键词')
    return
  }
  busy.value = true
  preview.value = null
  const projectId = props.projectId
  try {
    const res = await batchReplaceTranslations(projectId, {
      find: findText.value,
      replace: replaceText.value,
      dry_run: true,
      include_locked: includeLocked.value,
      case_sensitive: caseSensitive.value,
    })
    if (props.projectId !== projectId) return
    preview.value = res.result
    if (res.result.matched === 0) {
      toast.info('未在当前词库译文中找到匹配项')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '预览替换失败')
  } finally {
    busy.value = false
  }
}

async function handleExecute() {
  if (!findText.value) return
  if (!preview.value) {
    await handlePreview()
    return
  }
  if (preview.value.replaced === 0) return
  const confirmedPreview = preview.value
  const ok = await toast.confirm({
    title: '确认批量替换译文',
    message:
      `将把「${findText.value}」替换为「${replaceText.value}」\n` +
      `预计替换 ${preview.value.replaced} 条` +
      (preview.value.skipped_locked > 0 ? `，跳过已锁定 ${preview.value.skipped_locked} 条` : '') +
      (preview.value.skipped_invalid > 0 ? `，跳过控制符异常 ${preview.value.skipped_invalid} 条` : '') +
      '\n（本次修改将记入「记忆与历史」，支持整批撤销）',
    confirmText: '确认替换',
  })
  if (!ok || confirmedPreview !== preview.value) return
  busy.value = true
  try {
    const res = await batchReplaceTranslations(props.projectId, {
      find: findText.value,
      replace: replaceText.value,
      dry_run: false,
      include_locked: includeLocked.value,
      case_sensitive: caseSensitive.value,
    })
    if (res.project) app.upsertProject(res.project)
    preview.value = null
    toast.success(`已批量替换 ${res.result.replaced} 条译文（可在「记忆与历史」整批撤销）`)
    emit('replaced')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量替换失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="kt-surface kt-border space-y-2.5 rounded-xl border p-3.5 text-xs">
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-1.5 font-semibold">
        <Replace class="h-3.5 w-3.5 text-[var(--accent)]" />
        <span>批量查找与替换译文</span>
      </div>
      <button
        type="button"
        class="kt-text-muted rounded p-0.5 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        @click="emit('close')"
      >
        <X class="h-3.5 w-3.5" />
      </button>
    </div>

    <fieldset :disabled="busy" class="flex flex-wrap items-center gap-2">
      <input
        v-model="findText"
        type="text"
        placeholder="查找译文内容..."
        class="kt-elevated kt-border min-w-[160px] flex-1 rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        @input="preview = null"
        @keydown.enter.prevent="handlePreview"
      />
      <input
        v-model="replaceText"
        type="text"
        placeholder="替换为..."
        class="kt-elevated kt-border min-w-[160px] flex-1 rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        @input="preview = null"
        @keydown.enter.prevent="handlePreview"
      />
      <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1">
        <input v-model="includeLocked" type="checkbox" class="accent-[var(--accent)]" @change="preview = null" />
        <span>含已锁定</span>
      </label>
      <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1">
        <input v-model="caseSensitive" type="checkbox" class="accent-[var(--accent)]" @change="preview = null" />
        <span>区分大小写</span>
      </label>
      <button
        type="button"
        :disabled="busy || !findText"
        class="kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-45"
        @click="handlePreview"
      >
        <Loader2 v-if="busy" class="h-3.5 w-3.5 animate-spin" />
        <span>预览影响</span>
      </button>
      <button
        type="button"
        :disabled="busy || !findText"
        class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-3 py-1.5 font-medium disabled:opacity-45"
        @click="handleExecute"
      >
        <span>执行替换</span>
      </button>
    </fieldset>

    <div v-if="preview" class="kt-elevated kt-border space-y-1.5 rounded-lg border p-2.5 font-mono text-[11px]">
      <div>
        命中 {{ preview.matched }} 条 · 将替换 <strong class="text-[var(--accent)]">{{ preview.replaced }}</strong> 条
        <template v-if="preview.skipped_locked > 0"> · 跳过已锁定 {{ preview.skipped_locked }} 条</template>
        <template v-if="preview.skipped_invalid > 0"> · 跳过控制符异常 {{ preview.skipped_invalid }} 条</template>
      </div>
      <div v-for="(s, idx) in preview.samples.slice(0, 3)" :key="idx" class="kt-text-sec truncate">
        {{ s.before }} → <span class="text-[var(--emerald)]">{{ s.after }}</span>
      </div>
    </div>
  </div>
</template>
