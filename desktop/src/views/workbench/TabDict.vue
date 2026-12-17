<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import {
  Check,
  Download,
  History,
  Loader2,
  Lock,
  RotateCw,
  Search,
  ShieldAlert,
  Upload,
} from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { browsePath } from '@/api/projects'
import {
  exportReviewCsv,
  fetchEntries,
  fetchQaReport,
  importReviewCsv,
  retranslateSingleLine,
  runProjectQa,
  saveOverrideEntry,
  type DictEntry,
  type QaReport,
} from '@/api/workbench'
import MemoryHistoryPanel from '@/views/workbench/MemoryHistoryPanel.vue'
import QaScoreCard from '@/views/workbench/QaScoreCard.vue'
import SceneProofreader from '@/views/workbench/SceneProofreader.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const viewMode = ref<'dict' | 'scene' | 'history'>('dict')
const historyInspectSrc = ref('')
const searchQuery = ref('')
const filterKey = ref('all')
const page = ref(1)
const pageSize = 50
const total = ref(0)
const items = ref<DictEntry[]>([])
const loading = ref(false)
const runningQa = ref(false)
const qaReport = ref<QaReport | null>(null)

const editingSrc = ref<string | null>(null)
const editingDst = ref('')
const savingSrc = ref<string | null>(null)
const retranslatingSrc = ref<string | null>(null)

const filters = [
  { key: 'all', label: '全部' },
  { key: 'untranslated', label: '未翻' },
  { key: 'translated', label: '已翻' },
  { key: 'locked', label: '人工锁定' },
  { key: 'qa', label: 'QA 异常' },
]

// 将引擎控制符拆出来高亮渲染
const TOKEN_SPLIT_RE = /(\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|\[[^\[\]]*\]|\{[^{}]*\}|<\/?[A-Za-z][^>]*>)/g

function splitTokens(text: string): { text: string; isToken: boolean }[] {
  if (!text) return []
  return text.split(TOKEN_SPLIT_RE).filter(Boolean).map((part) => ({
    text: part,
    isToken: TOKEN_SPLIT_RE.test(part) && ((TOKEN_SPLIT_RE.lastIndex = 0) === 0),
  }))
}

async function loadEntries() {
  loading.value = true
  try {
    const res = await fetchEntries(props.project.id, {
      q: searchQuery.value.trim(),
      filter: filterKey.value,
      page: page.value,
      size: pageSize,
    })
    items.value = res.items || []
    total.value = Number(res.total || 0)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载词典失败')
  } finally {
    loading.value = false
  }
}

function startEdit(entry: DictEntry) {
  editingSrc.value = entry.src
  editingDst.value = entry.dst || ''
}

async function commitEdit(entry: DictEntry) {
  if (editingSrc.value !== entry.src) return
  savingSrc.value = entry.src
  try {
    const res = await saveOverrideEntry(props.project.id, entry.src, editingDst.value)
    entry.dst = res.dst
    entry.locked = res.locked
    editingSrc.value = null
    toast.success('已保存并锁定译文')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingSrc.value = null
  }
}

async function handleRetranslate(entry: DictEntry) {
  retranslatingSrc.value = entry.src
  try {
    const res = await retranslateSingleLine(props.project.id, entry.src, entry.dst || '')
    entry.dst = res.dst
    toast.success('定向重翻完成')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重翻失败')
  } finally {
    retranslatingSrc.value = null
  }
}

async function loadQaSummary() {
  try {
    const res = await fetchQaReport(props.project.id, 1)
    qaReport.value = res.summary ? res : null
  } catch {
    qaReport.value = null
  }
}

async function handleRunQa() {
  runningQa.value = true
  try {
    const res = await runProjectQa(props.project.id)
    qaReport.value = res
    const issueSum = Object.values(res.counts || {}).reduce((a, b) => a + b, 0)
    const scoreHint = res.summary ? `，质量分 ${res.summary.score} (${res.summary.grade})` : ''
    toast.success(`质检完成：检查 ${res.total_checked} 条，发现 ${issueSum} 处问题${scoreHint}`)
    filterKey.value = 'qa'
    page.value = 1
    await loadEntries()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '质检失败')
  } finally {
    runningQa.value = false
  }
}

async function handleExportCsv() {
  try {
    const res = await exportReviewCsv(props.project.id)
    toast.success(`已导出 ${res.result.rows} 行至 ${res.result.csv}`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导出 CSV 失败')
  }
}

async function handleImportCsv() {
  try {
    const picked = await browsePath('file')
    if (!picked.path) return
    const res = await importReviewCsv(props.project.id, picked.path)
    if (res.project) app.upsertProject(res.project)
    toast.success('CSV 校对回填完成')
    await loadEntries()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导入 CSV 失败')
  }
}

watch([filterKey], () => {
  page.value = 1
  loadEntries()
})

watch(() => props.project.id, () => {
  page.value = 1
  loadEntries()
  loadQaSummary()
})

onMounted(() => {
  loadEntries()
  loadQaSummary()
})
</script>

<template>
  <div class="space-y-4">
    <QaScoreCard :report="qaReport" @filter-qa="filterKey = 'qa'; page = 1" />

    <!-- 顶部工具条 -->
    <div class="flex flex-wrap items-center gap-2.5">
      <div class="flex items-center gap-1 rounded-lg border border-zinc-200 bg-zinc-50 p-0.5 dark:border-white/10 dark:bg-zinc-900">
        <button
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="viewMode === 'dict' ? 'bg-indigo-600 font-medium text-white' : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'"
          @click="viewMode = 'dict'"
        >
          全量词典
        </button>
        <button
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="viewMode === 'scene' ? 'bg-indigo-600 font-medium text-white' : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'"
          @click="viewMode = 'scene'"
        >
          场景上下文
        </button>
        <button
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="viewMode === 'history' ? 'bg-indigo-600 font-medium text-white' : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'"
          @click="viewMode = 'history'"
        >
          记忆与历史
        </button>
      </div>

      <div v-if="viewMode === 'dict'" class="flex flex-wrap items-center gap-1 rounded-lg border border-zinc-200 p-0.5 dark:border-white/10">
        <button
          v-for="f in filters"
          :key="f.key"
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            filterKey === f.key
              ? 'bg-indigo-600 font-medium text-white'
              : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-white/5'
          "
          @click="filterKey = f.key"
        >
          {{ f.label }}
        </button>
      </div>

      <form v-if="viewMode === 'dict'" class="relative min-w-[200px] flex-1 max-w-xs" @submit.prevent="page = 1; loadEntries()">
        <Search class="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-zinc-400" />
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索原文或译文（回车）"
          class="w-full rounded-lg border border-zinc-200 bg-transparent py-1.5 pr-3 pl-8 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
        />
      </form>

      <div class="ml-auto flex items-center gap-2">
        <button
          type="button"
          :disabled="runningQa"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleRunQa"
        >
          <Loader2 v-if="runningQa" class="h-3.5 w-3.5 animate-spin" />
          <ShieldAlert v-else class="h-3.5 w-3.5 text-amber-500" />
          <span>运行质检</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleExportCsv"
        >
          <Download class="h-3.5 w-3.5" />
          <span>导出 CSV</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleImportCsv"
        >
          <Upload class="h-3.5 w-3.5" />
          <span>导入 CSV</span>
        </button>
      </div>
    </div>

    <!-- 场景上下文校对器 -->
    <SceneProofreader v-if="viewMode === 'scene'" :project="project" />

    <!-- 翻译记忆与版本历史 -->
    <MemoryHistoryPanel
      v-else-if="viewMode === 'history'"
      :project="project"
      :initial-src="historyInspectSrc"
    />

    <!-- 三列校对大表 -->
    <div v-else class="overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <div class="grid grid-cols-[1fr_1fr_110px] border-b border-zinc-200 bg-zinc-50 px-4 py-2 text-xs font-medium text-zinc-500 dark:border-white/10 dark:bg-zinc-900/80 dark:text-zinc-400">
        <span>原文（控制符高亮）</span>
        <span>译文（双击直接编辑并锁定）</span>
        <span class="text-right">操作</span>
      </div>

      <div v-if="loading" class="flex items-center justify-center py-14 text-sm text-zinc-500">
        <Loader2 class="mr-2 h-4 w-4 animate-spin" />
        <span>加载词典条目...</span>
      </div>

      <div v-else-if="items.length === 0" class="py-14 text-center text-sm text-zinc-500">
        当前筛选条件下没有词典条目
      </div>

      <div v-else class="divide-y divide-zinc-200 dark:divide-white/10">
        <div
          v-for="entry in items"
          :key="entry.src"
          class="grid grid-cols-[1fr_1fr_110px] items-start gap-3 px-4 py-2.5 text-xs leading-relaxed hover:bg-zinc-50/70 dark:hover:bg-white/[0.02]"
        >
          <!-- 原文 -->
          <div class="min-w-0 break-words whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">
            <template v-for="(seg, idx) in splitTokens(entry.src)" :key="idx">
              <span
                v-if="seg.isToken"
                class="mx-0.5 inline-block rounded bg-amber-500/15 px-1 font-mono text-[11px] text-amber-700 dark:text-amber-300"
              >
                {{ seg.text }}
              </span>
              <span v-else>{{ seg.text }}</span>
            </template>
          </div>

          <!-- 译文（双击编辑） -->
          <div class="min-w-0" @dblclick="startEdit(entry)">
            <div v-if="editingSrc === entry.src" class="flex items-start gap-1.5">
              <textarea
                v-model="editingDst"
                rows="2"
                class="min-w-0 flex-1 rounded-lg border border-indigo-500 bg-transparent p-1.5 text-xs outline-none"
                @keydown.ctrl.enter="commitEdit(entry)"
                @keydown.esc="editingSrc = null"
              />
              <button
                type="button"
                :disabled="savingSrc === entry.src"
                class="rounded-lg bg-indigo-600 p-1.5 text-white hover:bg-indigo-500 disabled:opacity-50"
                title="保存并锁定 (Ctrl+Enter)"
                @click="commitEdit(entry)"
              >
                <Check class="h-3.5 w-3.5" />
              </button>
            </div>
            <div v-else class="cursor-text break-words whitespace-pre-wrap">
              <span v-if="entry.dst" class="text-zinc-900 dark:text-zinc-100">{{ entry.dst }}</span>
              <span v-else class="italic text-zinc-400">（未翻译，双击输入）</span>
            </div>
          </div>

          <!-- 操作 -->
          <div class="flex items-center justify-end gap-1">
            <span
              v-if="entry.locked"
              class="rounded p-1 text-emerald-600 dark:text-emerald-400"
              title="已人工锁定"
            >
              <Lock class="h-3.5 w-3.5" />
            </span>
            <button
              type="button"
              class="rounded-md border border-zinc-200 px-1.5 py-1 text-[11px] text-zinc-500 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-400 dark:hover:bg-white/5"
              title="查看该句来源与版本历史"
              @click="historyInspectSrc = entry.src; viewMode = 'history'"
            >
              <History class="h-3 w-3" />
            </button>
            <button
              type="button"
              :disabled="retranslatingSrc === entry.src"
              class="rounded-md border border-zinc-200 px-2 py-1 text-[11px] text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
              title="AI 定向重翻本句"
              @click="handleRetranslate(entry)"
            >
              <Loader2 v-if="retranslatingSrc === entry.src" class="h-3 w-3 animate-spin" />
              <RotateCw v-else class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 分页 -->
    <div v-if="viewMode === 'dict'" class="flex items-center justify-between text-xs text-zinc-500">
      <span class="font-mono tabular-nums">共 {{ total.toLocaleString() }} 条</span>
      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="page <= 1 || loading"
          class="rounded-lg border border-zinc-200 px-2.5 py-1 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:hover:bg-white/5"
          @click="page--; loadEntries()"
        >
          上一页
        </button>
        <span class="font-mono tabular-nums">
          第 {{ page }} / {{ Math.max(1, Math.ceil(total / pageSize)) }} 页
        </span>
        <button
          type="button"
          :disabled="page * pageSize >= total || loading"
          class="rounded-lg border border-zinc-200 px-2.5 py-1 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:hover:bg-white/5"
          @click="page++; loadEntries()"
        >
          下一页
        </button>
      </div>
    </div>
  </div>
</template>
