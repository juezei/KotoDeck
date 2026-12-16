<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Loader2, Plus, Save, ShieldBan, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { fetchRules, saveRules, type ProjectRules, type ReplaceRule } from '@/api/workbench'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const toast = useToastStore()

const loading = ref(false)
const saving = ref(false)
const dntText = ref('')
const preRules = ref<ReplaceRule[]>([])
const postRules = ref<ReplaceRule[]>([])
const conditionalBackup = ref<Array<Record<string, unknown>>>([])

async function loadRules() {
  loading.value = true
  try {
    const res = await fetchRules(props.project.id)
    const r = res.rules || { pre_replace: [], post_replace: [], dnt: [], conditional: [] }
    dntText.value = (r.dnt || []).join('\n')
    preRules.value = (r.pre_replace || []).map((x) => ({
      src: x.src || '',
      dst: x.dst || '',
      regex: Boolean(x.regex),
      once: Boolean(x.once),
    }))
    postRules.value = (r.post_replace || []).map((x) => ({
      src: x.src || '',
      dst: x.dst || '',
      regex: Boolean(x.regex),
      once: Boolean(x.once),
    }))
    conditionalBackup.value = Array.isArray(r.conditional) ? r.conditional : []
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载翻译规则失败')
  } finally {
    loading.value = false
  }
}

function addRule(list: ReplaceRule[]) {
  list.push({ src: '', dst: '', regex: false, once: false })
}

function removeRule(list: ReplaceRule[], idx: number) {
  list.splice(idx, 1)
}

async function handleSave() {
  saving.value = true
  try {
    const dnt = dntText.value
      .split(/[\r\n,，]+/)
      .map((x) => x.trim())
      .filter(Boolean)
    const payload: ProjectRules = {
      dnt,
      pre_replace: preRules.value.filter((x) => x.src.trim()),
      post_replace: postRules.value.filter((x) => x.src.trim()),
      conditional: conditionalBackup.value,
    }
    const res = await saveRules(props.project.id, payload)
    const saved = res.rules
    dntText.value = (saved.dnt || []).join('\n')
    preRules.value = saved.pre_replace || []
    postRules.value = saved.post_replace || []
    toast.success(
      `规则已保存（禁翻 ${saved.dnt.length} / 译前 ${saved.pre_replace.length} / 译后 ${saved.post_replace.length}）`
    )
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存规则失败')
  } finally {
    saving.value = false
  }
}

watch(() => props.project.id, loadRules)
onMounted(loadRules)
</script>

<template>
  <section class="rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-white/10">
      <div class="flex items-center gap-2">
        <ShieldBan class="h-4 w-4 text-indigo-500" />
        <h3 class="text-sm font-semibold">三层翻译规则（禁翻词典 / 译前替换 / 译后修正）</h3>
      </div>
      <button
        type="button"
        :disabled="saving || loading"
        class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        @click="handleSave"
      >
        <Loader2 v-if="saving" class="h-3.5 w-3.5 animate-spin" />
        <Save v-else class="h-3.5 w-3.5" />
        <span>保存规则</span>
      </button>
    </div>

    <div v-if="loading" class="flex items-center justify-center py-8 text-xs text-zinc-500">
      <Loader2 class="mr-2 h-4 w-4 animate-spin" />
      <span>加载规则中...</span>
    </div>

    <div v-else class="grid grid-cols-1 gap-4 p-4 lg:grid-cols-3">
      <!-- 1. 禁翻词典 DNT -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">禁翻词典 (DNT)</span>
          <span class="text-[11px] text-zinc-400">每行一个词，翻译期原样保护</span>
        </div>
        <textarea
          v-model="dntText"
          rows="7"
          placeholder="例如：&#10;HP&#10;MP&#10;Scarlet Law"
          class="w-full rounded-lg border border-zinc-200 bg-transparent p-2.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10"
        />
      </div>

      <!-- 2. 译前替换 -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">
            译前替换 ({{ preRules.length }})
          </span>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded border border-zinc-200 px-2 py-0.5 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="addRule(preRules)"
          >
            <Plus class="h-3 w-3" />
            <span>新增</span>
          </button>
        </div>
        <div class="max-h-44 space-y-2 overflow-y-auto pr-1">
          <div v-if="preRules.length === 0" class="rounded-lg border border-dashed border-zinc-200 py-6 text-center text-[11px] text-zinc-400 dark:border-white/10">
            送入模型前清洗或统一原文用词
          </div>
          <div v-for="(r, idx) in preRules" :key="idx" class="grid grid-cols-[1fr_1fr_auto_auto] items-center gap-1.5">
            <input
              v-model="r.src"
              placeholder="匹配原文"
              class="rounded border border-zinc-200 bg-transparent px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <input
              v-model="r.dst"
              placeholder="替换为"
              class="rounded border border-zinc-200 bg-transparent px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <label class="flex cursor-pointer items-center gap-0.5 text-[10px] text-zinc-500" title="启用正则">
              <input v-model="r.regex" type="checkbox" class="accent-indigo-600" />
              <span>正则</span>
            </label>
            <button
              type="button"
              class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
              @click="removeRule(preRules, idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      <!-- 3. 译后修正 -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">
            译后修正 ({{ postRules.length }})
          </span>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded border border-zinc-200 px-2 py-0.5 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="addRule(postRules)"
          >
            <Plus class="h-3 w-3" />
            <span>新增</span>
          </button>
        </div>
        <div class="max-h-44 space-y-2 overflow-y-auto pr-1">
          <div v-if="postRules.length === 0" class="rounded-lg border border-dashed border-zinc-200 py-6 text-center text-[11px] text-zinc-400 dark:border-white/10">
            模型输出后自动纠正固定错译或称呼
          </div>
          <div v-for="(r, idx) in postRules" :key="idx" class="grid grid-cols-[1fr_1fr_auto_auto] items-center gap-1.5">
            <input
              v-model="r.src"
              placeholder="匹配译文"
              class="rounded border border-zinc-200 bg-transparent px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <input
              v-model="r.dst"
              placeholder="修正为"
              class="rounded border border-zinc-200 bg-transparent px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <label class="flex cursor-pointer items-center gap-0.5 text-[10px] text-zinc-500" title="启用正则">
              <input v-model="r.regex" type="checkbox" class="accent-indigo-600" />
              <span>正则</span>
            </label>
            <button
              type="button"
              class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
              @click="removeRule(postRules, idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
