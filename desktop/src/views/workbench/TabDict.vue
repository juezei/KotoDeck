<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Download, Loader2, Replace, Search, ShieldAlert, Upload } from 'lucide-vue-next'
import { getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { wolfModelActionBlock } from '@/api/wolf'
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
import DictBatchReplaceBar from '@/views/workbench/DictBatchReplaceBar.vue'
import MemoryHistoryPanel from '@/views/workbench/MemoryHistoryPanel.vue'
import QualityQueue from './QualityQueue.vue'
import QaScoreCard from '@/views/workbench/QaScoreCard.vue'
import SceneProofreader from '@/views/workbench/SceneProofreader.vue'
import TextFilters from './TextFilters.vue'
import VirtualDictTable from '@/views/workbench/VirtualDictTable.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const savedFilterByProject = new Map<string, { filterKey: string; fileFilter: string; searchQuery: string }>()

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const initState = savedFilterByProject.get(props.project.id)
type ViewMode = 'dict' | 'scene' | 'history' | 'queue'
const viewMode = ref<ViewMode>('dict')
const queueRevision = ref(0)
const memorySrc = ref('')
const target = ref<DictEntry>()
let requestId = 0

function switchMode(mode: ViewMode) {
  target.value = undefined
  memorySrc.value = historyInspectSrc.value = ''
  viewMode.value = mode
  if (mode === 'dict') void loadEntries()
}
const historyInspectSrc = ref('')
const showBatchReplace = ref(false)
const searchQuery = ref(initState?.searchQuery || '')
const filterKey = ref(initState?.filterKey || 'all')
const fileFilter = ref(initState?.fileFilter || '')
const textFilters = ref({ role: '', kind: '', scene: '' })
const roles = ref<string[]>([])
const availableFiles = ref<string[]>([])
const startPage = ref(1)
const loadedEndPage = ref(1)
const pageSize = ref(100)
const jumpPageInput = ref('')
const total = ref(0)
const items = ref<DictEntry[]>([])
const loading = ref(false)
const loadingMore = ref(false)
const runningQa = ref(false)
const qaReport = ref<QaReport | null>(null)
const savingSrc = ref<string | null>(null)
const retranslatingSrc = ref<string | null>(null)
const tableRef = ref<InstanceType<typeof VirtualDictTable> | null>(null)

const filters = [
  { key: 'all', label: '全部' },
  { key: 'untranslated', label: '未翻' },
  { key: 'translated', label: '已翻' },
  { key: 'locked', label: '人工锁定' },
  { key: 'qa', label: 'QA 异常' },
]

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const hasMoreAfter = computed(() => loadedEndPage.value * pageSize.value < total.value)

function persistFilterState() {
  savedFilterByProject.set(props.project.id, {
    filterKey: filterKey.value,
    fileFilter: fileFilter.value,
    searchQuery: searchQuery.value,
  })
}

function handleJumpPage() {
  const n = Number.parseInt(jumpPageInput.value, 10)
  if (!Number.isFinite(n)) return
  const clamped = Math.min(totalPages.value, Math.max(1, n))
  jumpPageInput.value = ''
  void loadEntries(clamped)
}

async function loadEntries(targetStartPage = 1) {
  const request = ++requestId
  loading.value = true
  startPage.value = Math.max(1, targetStartPage)
  loadedEndPage.value = startPage.value
  try {
    const res = await fetchEntries(props.project.id, {
      q: searchQuery.value.trim(),
      filter: filterKey.value,
      ...Object.fromEntries(Object.entries(textFilters.value).filter(([, value]) => value)),
      file: fileFilter.value || undefined,
      page: startPage.value,
      size: pageSize.value,
    })
    if (request !== requestId) return
    items.value = res.items || []
    total.value = Number(res.total || 0)
    const maxP = Math.max(1, Math.ceil(total.value / pageSize.value))
    if (startPage.value > maxP) {
      startPage.value = maxP
      loadedEndPage.value = maxP
    }
    roles.value = res.roles || []
    if (Array.isArray(res.files)) availableFiles.value = res.files
    tableRef.value?.resetScrollTop()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载词典失败')
  } finally {
    if (request === requestId) loading.value = false
  }
}

async function handleLoadMore() {
  if (loading.value || loadingMore.value || !hasMoreAfter.value) return
  const request = requestId
  const nextPage = loadedEndPage.value + 1
  loadingMore.value = true
  try {
    const res = await fetchEntries(props.project.id, {
      q: searchQuery.value.trim(),
      filter: filterKey.value,
      ...Object.fromEntries(Object.entries(textFilters.value).filter(([, value]) => value)),
      file: fileFilter.value || undefined,
      page: nextPage,
      size: pageSize.value,
    })
    if (request !== requestId) return
    const incoming = res.items || []
    if (incoming.length > 0) {
      const seen = new Set(items.value.map((x) => x.src))
      const appended = incoming.filter((x) => !seen.has(x.src))
      items.value = [...items.value, ...appended]
      loadedEndPage.value = nextPage
    }
    total.value = Number(res.total ?? total.value)
  } catch {
    // ignore transient scroll-append error
  } finally {
    loadingMore.value = false
  }
}

async function commitEdit(entry: DictEntry, nextDst: string) {
  savingSrc.value = entry.src
  try {
    const res = await saveOverrideEntry(props.project.id, entry.src, nextDst)
    entry.dst = res.dst
    entry.locked = res.locked
    if (res.project) app.upsertProject(res.project)
    void loadQaSummary()
    toast.success('已保存并锁定译文')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingSrc.value = null
  }
}

async function handleRetranslate(entry: DictEntry) {
  if (wolfModelActionBlock(props.project)) return
  retranslatingSrc.value = entry.src
  try {
    if (entry.locked) return
    const res = await retranslateSingleLine(props.project.id, entry.src, entry.dst || '')
    entry.dst = res.dst
    if (res.project) app.upsertProject(res.project)
    void loadQaSummary()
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
    queueRevision.value++
    if (issueSum > 0 && viewMode.value === 'dict' && !target.value) {
      filterKey.value = 'qa'
      await loadEntries(1)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '质检失败')
  } finally {
    runningQa.value = false
  }
}

async function handleExportCsv() {
  try {
    const res = await exportReviewCsv(props.project.id)
    if (!res.result.rows) {
      toast.info(`当前暂无质检异常可导出（已生成空表 ${res.result.csv}），可先运行质检`)
    } else {
      toast.success(`已导出 ${res.result.rows} 条质检记录至 ${res.result.csv}`)
    }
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
    await Promise.all([loadEntries(startPage.value), loadQaSummary()])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导入 CSV 失败')
  }
}

watch([filterKey, fileFilter, textFilters, pageSize], () => {
  persistFilterState()
  void loadEntries(1)
})

watch(searchQuery, () => {
  persistFilterState()
})

watch(
  () => [props.project.id, props.project.active_installation_id, props.project.last_extract_at] as const,
  ([pid]) => {
    textFilters.value = { role: '', kind: '', scene: '' }
    switchMode('dict')
    const saved = savedFilterByProject.get(pid)
    filterKey.value = saved?.filterKey || 'all'
    fileFilter.value = saved?.fileFilter || ''
    searchQuery.value = saved?.searchQuery || ''
    availableFiles.value = []
    void loadEntries(1)
    void loadQaSummary()
  },
)

watch(
  () => [props.project.cache_size, props.project.translated, props.project.total_lines],
  (next, prev) => {
    if (!prev || (next[0] === prev[0] && next[1] === prev[1] && next[2] === prev[2])) return
    if (!loading.value && savingSrc.value === null) {
      void loadEntries(startPage.value)
      void loadQaSummary()
    }
  },
)

onMounted(() => {
  void loadEntries(1)
  void loadQaSummary()
})
</script>

<template>
  <div class="space-y-4">
    <QaScoreCard
      :report="qaReport"
      :live-locked-count="project.locked_count"
      :translated-lines="getProjectTranslatedLines(project)"
      @filter-qa="switchMode('dict'); filterKey = 'qa'"
    />

    <!-- 顶部单行工具条 -->
    <div class="flex flex-wrap items-center gap-2.5">
      <div class="kt-bar kt-border flex items-center gap-1 rounded-lg border p-0.5">
        <button
          v-for="m in [
            { key: 'dict', label: '全量词典' },
            { key: 'queue', label: '行动队列' },
            { key: 'scene', label: '场景上下文' },
            { key: 'history', label: '记忆与历史' },
          ]"
          :key="m.key"
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            viewMode === m.key
              ? 'kt-accent-btn font-medium'
              : 'kt-text-sec hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'
          "
          @click="switchMode(m.key as ViewMode)"
        >
          {{ m.label }}
        </button>
      </div>

      <div v-if="viewMode === 'dict' && !target" class="kt-border flex flex-wrap items-center gap-1 rounded-lg border p-0.5">
        <button
          v-for="f in filters"
          :key="f.key"
          type="button"
          class="rounded-md px-2.5 py-1 text-xs transition-colors"
          :class="
            filterKey === f.key
              ? 'kt-accent-btn font-medium'
              : 'kt-text-sec hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'
          "
          @click="filterKey = f.key"
        >
          {{ f.label }}
        </button>
      </div>

      <TextFilters v-if="viewMode === 'dict' && !target && roles.length" v-model="textFilters" :roles="roles" />
      <select
        v-if="viewMode === 'dict' && !target && availableFiles.length > 0"
        v-model="fileFilter"
        aria-label="按文件筛选"
        class="kt-elevated kt-border max-w-[180px] rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
      >
        <option value="">全部文件 ({{ availableFiles.length }})</option>
        <option v-for="fn in availableFiles" :key="fn" :value="fn">{{ fn }}</option>
      </select>

      <form v-if="viewMode === 'dict' && !target" class="relative min-w-[200px] max-w-xs flex-1" @submit.prevent="loadEntries(1)">
        <Search class="kt-text-muted pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2" />
        <input
          v-model="searchQuery"
          type="text"
          placeholder="搜索原文或译文（回车）"
          class="kt-border w-full rounded-lg border bg-transparent py-1.5 pr-3 pl-8 text-xs outline-none focus:border-[var(--accent)]"
        />
      </form>

      <div class="ml-auto flex items-center gap-2">
        <button
          v-if="viewMode === 'dict' && !target"
          type="button"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          :class="showBatchReplace ? 'border-[var(--accent)] text-[var(--accent)]' : ''"
          @click="showBatchReplace = !showBatchReplace"
        >
          <Replace class="h-3.5 w-3.5" />
          <span>批量替换</span>
        </button>
        <button
          type="button"
          :disabled="runningQa"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleRunQa"
        >
          <Loader2 v-if="runningQa" class="h-3.5 w-3.5 animate-spin" />
          <ShieldAlert v-else class="h-3.5 w-3.5 text-[var(--amber)]" />
          <span>运行质检</span>
        </button>
        <button
          type="button"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          @click="handleExportCsv"
        >
          <Download class="h-3.5 w-3.5" />
          <span>导出质检 CSV</span>
        </button>
        <button
          type="button"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          @click="handleImportCsv"
        >
          <Upload class="h-3.5 w-3.5" />
          <span>导入 CSV</span>
        </button>
      </div>
    </div>

    <DictBatchReplaceBar
      v-if="viewMode === 'dict' && !target && showBatchReplace"
      :project-id="project.id"
      @close="showBatchReplace = false"
      @replaced="loadEntries(startPage); loadQaSummary()"
    />
    <QualityQueue
      v-show="viewMode === 'queue'" :key="project.id + project.active_installation_id"
      :project-id="project.id" :active="viewMode === 'queue'" :revision="queueRevision"
      @locate="row => { switchMode('dict'); target = row }"
      @reuse="src => { switchMode('history'); memorySrc = src }"
    />
    <button v-if="target || memorySrc" class="text-xs text-[var(--accent)]" @click="switchMode('queue')">返回行动队列</button>
    <!-- 场景上下文校对器 -->
    <SceneProofreader v-if="viewMode === 'scene'" :project="project" />

    <!-- 翻译记忆与版本历史 -->
    <MemoryHistoryPanel
      v-else-if="viewMode === 'history'"
      :project="project"
      :key="project.id + project.active_installation_id"
      :memory-src="memorySrc"
      :initial-src="historyInspectSrc"
    />

    <!-- 动态行高虚拟滚动三列校对大表 -->
    <VirtualDictTable
      v-else-if="viewMode === 'dict'"
      :key="target?.src || project.id"
      ref="tableRef"
      :items="target ? [target] : items"
      :total="target ? 1 : total"
      :loading="!target && loading"
      :loading-more="loadingMore"
      :saving-src="savingSrc"
      :retranslating-src="retranslatingSrc"
      :retranslation-block="wolfModelActionBlock(project)"
      @commit="commitEdit"
      @retranslate="handleRetranslate"
      @inspect-history="(src) => { historyInspectSrc = src; viewMode = 'history' }"
      @load-more="handleLoadMore"
    />

    <!-- 虚拟流式进度与批次快跳栏 -->
    <div v-if="viewMode === 'dict' && !target" class="kt-text-sec flex flex-wrap items-center justify-between gap-2 text-xs">
      <span class="font-mono tabular-nums">
        虚拟列表已缓冲 {{ items.length.toLocaleString() }} 条 · 共 {{ total.toLocaleString() }} 条
      </span>
      <div class="flex flex-wrap items-center gap-2">
        <select
          v-model.number="pageSize"
          aria-label="每页条数"
          class="kt-elevated kt-border rounded-lg border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
        >
          <option :value="50">50 条/批</option>
          <option :value="100">100 条/批</option>
          <option :value="200">200 条/批</option>
        </select>
        <button
          type="button"
          :disabled="startPage <= 1 || loading"
          class="kt-border rounded-lg border px-2.5 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
          @click="loadEntries(startPage - 1)"
        >
          上一批
        </button>
        <span class="font-mono tabular-nums">
          批次 {{ startPage }}<template v-if="loadedEndPage > startPage">–{{ loadedEndPage }}</template> / {{ totalPages }}
        </span>
        <button
          type="button"
          :disabled="!hasMoreAfter || loading"
          class="kt-border rounded-lg border px-2.5 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
          @click="loadEntries(loadedEndPage + 1)"
        >
          下一批
        </button>
        <form class="flex items-center gap-1" @submit.prevent="handleJumpPage">
          <input
            v-model="jumpPageInput"
            type="number"
            :min="1"
            :max="totalPages"
            placeholder="页码"
            class="kt-elevated kt-border w-16 rounded-lg border px-2 py-1 text-xs outline-none focus:border-[var(--accent)]"
          />
          <button
            type="submit"
            :disabled="loading || !jumpPageInput"
            class="kt-border rounded-lg border px-2 py-1 hover:bg-[var(--bg-hover)] disabled:opacity-40"
          >
            跳转
          </button>
        </form>
      </div>
    </div>
  </div>
</template>
