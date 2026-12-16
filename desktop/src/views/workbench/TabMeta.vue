<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Loader2, Plus, Save, Sparkles, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  buildProjectProfiles,
  extractProjectTerms,
  fetchGlossary,
  fetchTerms,
  saveGlossary,
  saveTerms,
  type GlossaryItem,
} from '@/api/workbench'
import RulesPanel from '@/views/workbench/RulesPanel.vue'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const toast = useToastStore()

const glossary = ref<GlossaryItem[]>([])
const termRows = ref<{ src: string; dst: string }[]>([])
const loading = ref(false)
const savingGlossary = ref(false)
const savingTerms = ref(false)

async function loadData() {
  loading.value = true
  try {
    const [g, t] = await Promise.all([
      fetchGlossary(props.project.id),
      fetchTerms(props.project.id),
    ])
    glossary.value = g.glossary || []
    termRows.value = Object.entries(t.terms || {}).map(([src, dst]) => ({ src, dst }))
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载人设与术语失败')
  } finally {
    loading.value = false
  }
}

function addGlossaryRow() {
  glossary.value.push({ var: '', name: '', zh: '', style: '', note: '' })
}

function removeGlossaryRow(idx: number) {
  glossary.value.splice(idx, 1)
}

async function handleSaveGlossary() {
  savingGlossary.value = true
  try {
    const clean = glossary.value.filter((x) => x.name.trim() || x.zh.trim())
    await saveGlossary(props.project.id, clean)
    glossary.value = clean
    toast.success(`已保存 ${clean.length} 条角色人设`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存角色人设失败')
  } finally {
    savingGlossary.value = false
  }
}

function addTermRow() {
  termRows.value.push({ src: '', dst: '' })
}

function removeTermRow(idx: number) {
  termRows.value.splice(idx, 1)
}

async function handleSaveTerms() {
  savingTerms.value = true
  try {
    const obj: Record<string, string> = {}
    for (const row of termRows.value) {
      const k = row.src.trim()
      if (k) obj[k] = row.dst.trim()
    }
    await saveTerms(props.project.id, obj)
    toast.success(`已保存 ${Object.keys(obj).length} 条固定术语`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存术语失败')
  } finally {
    savingTerms.value = false
  }
}

async function handleAutoProfiles() {
  try {
    await buildProjectProfiles(props.project.id)
    toast.success('已启动 AI 自动抽样生成角色人设任务（可在任务中心查看进度）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动人设提取失败')
  }
}

async function handleAutoTerms() {
  try {
    await extractProjectTerms(props.project.id)
    toast.success('已启动 AI 自动提取专有术语任务（可在任务中心查看进度）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动术语提取失败')
  }
}

watch(() => props.project.id, loadData)
onMounted(loadData)
</script>

<template>
  <div v-if="loading" class="flex items-center justify-center py-14 text-sm text-zinc-500">
    <Loader2 class="mr-2 h-4 w-4 animate-spin" />
    <span>加载中...</span>
  </div>

  <div v-else class="space-y-5">
  <!-- 左右双栏 -->
  <div class="grid grid-cols-1 gap-5 lg:grid-cols-2">
    <!-- 左栏：角色人设卡 -->
    <section class="flex flex-col rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-white/10">
        <h3 class="text-sm font-semibold">角色人设卡 ({{ glossary.length }})</h3>
        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleAutoProfiles"
          >
            <Sparkles class="h-3.5 w-3.5 text-indigo-500" />
            <span>AI 生成</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2 py-1 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="addGlossaryRow"
          >
            <Plus class="h-3.5 w-3.5" />
            <span>新增</span>
          </button>
          <button
            type="button"
            :disabled="savingGlossary"
            class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleSaveGlossary"
          >
            <Save class="h-3.5 w-3.5" />
            <span>保存</span>
          </button>
        </div>
      </div>

      <div class="max-h-[540px] divide-y divide-zinc-200 overflow-y-auto p-3 dark:divide-white/10">
        <div v-if="glossary.length === 0" class="py-10 text-center text-xs text-zinc-400">
          暂无角色人设，可点击「AI 生成」或手动新增
        </div>
        <div v-for="(item, idx) in glossary" :key="idx" class="space-y-2 py-2.5 first:pt-0">
          <div class="grid grid-cols-[1fr_1fr_auto] gap-2">
            <input
              v-model="item.name"
              placeholder="原名"
              class="rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <input
              v-model="item.zh"
              placeholder="中文译名"
              class="rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <button
              type="button"
              class="rounded-lg p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
              @click="removeGlossaryRow(idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
          <input
            v-model="item.style"
            placeholder="说话语气 / 称谓关系 / 人设备注"
            class="w-full rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs text-zinc-600 outline-none focus:border-indigo-500 dark:border-white/10 dark:text-zinc-300"
          />
        </div>
      </div>
    </section>

    <!-- 右栏：固定术语表 -->
    <section class="flex flex-col rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-white/10">
        <h3 class="text-sm font-semibold">固定术语表 ({{ termRows.length }})</h3>
        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleAutoTerms"
          >
            <Sparkles class="h-3.5 w-3.5 text-indigo-500" />
            <span>AI 提取</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2 py-1 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="addTermRow"
          >
            <Plus class="h-3.5 w-3.5" />
            <span>新增</span>
          </button>
          <button
            type="button"
            :disabled="savingTerms"
            class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleSaveTerms"
          >
            <Save class="h-3.5 w-3.5" />
            <span>保存</span>
          </button>
        </div>
      </div>

      <div class="max-h-[540px] space-y-2 overflow-y-auto p-3">
        <div v-if="termRows.length === 0" class="py-10 text-center text-xs text-zinc-400">
          暂无固定术语，可点击「AI 提取」或手动新增
        </div>
        <div v-for="(row, idx) in termRows" :key="idx" class="grid grid-cols-[1fr_1fr_auto] gap-2">
          <input
            v-model="row.src"
            placeholder="原文术语"
            class="rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
          />
          <input
            v-model="row.dst"
            placeholder="统一译名"
            class="rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
          />
          <button
            type="button"
            class="rounded-lg p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
            @click="removeTermRow(idx)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </section>
  </div>

  <!-- 下方：三层翻译规则 -->
  <RulesPanel :project="project" />
  </div>
</template>
