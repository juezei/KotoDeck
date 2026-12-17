<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  AlertTriangle,
  Check,
  Database,
  GitCompare,
  History,
  Loader2,
  RotateCcw,
  Search,
  UploadCloud,
} from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  applyTmReuse,
  fetchEntryDiff,
  fetchEntryHistory,
  fetchHistoryBatches,
  previewTmReuse,
  syncProjectToTm,
  undoEntryRevision,
  undoHistoryBatch,
  type EntryDiffResponse,
  type EntryHistoryResponse,
  type HistoryBatchItem,
  type TmPreviewResult,
} from '@/api/memoryHistory'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  project: ProjectSummary
  initialSrc?: string
}>()

const app = useAppStore()
const toast = useToastStore()

const busy = ref<string | null>(null)
const tmPreview = ref<TmPreviewResult | null>(null)
const confirmPicks = ref<Record<string, string>>({})

const batches = ref<HistoryBatchItem[]>([])
const inspectSrc = ref(props.initialSrc || '')
const entryHistory = ref<EntryHistoryResponse | null>(null)
const entryDiff = ref<EntryDiffResponse | null>(null)

const scopeLabel: Record<string, string> = {
  project: '本项目',
  series: '同系列',
  global: '全局库',
}

const confirmedPickList = computed(() => {
  if (!tmPreview.value) return []
  return tmPreview.value.needs_confirm
    .filter((row) => Boolean(confirmPicks.value[row.src]))
    .map((row) => ({
      src: row.src,
      dst: confirmPicks.value[row.src],
      scope: row.best.scope,
    }))
})

async function loadBatches() {
  try {
    const res = await fetchHistoryBatches(props.project.id, 40)
    batches.value = res.batches || []
  } catch {
    batches.value = []
  }
}

async function handleSyncTm() {
  busy.value = 'sync'
  try {
    const res = await syncProjectToTm(props.project.id)
    toast.success(`已同步 ${res.result.entries_synced} 条词库到记忆库（系列：${res.result.series_key || '无'}）`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '同步记忆库失败')
  } finally {
    busy.value = null
  }
}

async function handlePreviewTm() {
  busy.value = 'preview'
  try {
    const res = await previewTmReuse(props.project.id)
    tmPreview.value = res.preview
    confirmPicks.value = {}
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '匹配记忆库失败')
  } finally {
    busy.value = null
  }
}

async function handleApplyAuto() {
  if (!tmPreview.value || tmPreview.value.auto_reusable.length === 0) return
  busy.value = 'apply_auto'
  try {
    const items = tmPreview.value.auto_reusable.map((r) => ({
      src: r.src,
      dst: r.best.dst,
      scope: r.best.scope,
    }))
    const res = await applyTmReuse(props.project.id, items, '翻译记忆自动复用')
    if (res.project) app.upsertProject(res.project)
    toast.success(`已复用 ${res.result.applied} 条记忆译文（可随时整批撤销）`)
    await Promise.all([handlePreviewTm(), loadBatches()])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用记忆失败')
  } finally {
    busy.value = null
  }
}

async function handleApplyConfirmed() {
  const list = confirmedPickList.value
  if (list.length === 0) return
  busy.value = 'apply_confirm'
  try {
    const res = await applyTmReuse(props.project.id, list, '短句/多义词场景确认复用')
    if (res.project) app.upsertProject(res.project)
    toast.success(`已应用 ${res.result.applied} 条确认译文`)
    await Promise.all([handlePreviewTm(), loadBatches()])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用失败')
  } finally {
    busy.value = null
  }
}

async function handleInspectEntry() {
  const s = inspectSrc.value.trim()
  if (!s) return
  busy.value = 'entry'
  entryDiff.value = null
  try {
    entryHistory.value = await fetchEntryHistory(props.project.id, s)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '查询单句历史失败')
  } finally {
    busy.value = null
  }
}

async function handleDiffLatest(fromRevId?: number, toRevId?: number) {
  const s = inspectSrc.value.trim()
  if (!s) return
  busy.value = 'diff'
  try {
    const res = await fetchEntryDiff(props.project.id, s, fromRevId, toRevId)
    entryDiff.value = res.diff
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '对比版本失败')
  } finally {
    busy.value = null
  }
}

async function handleUndoEntry(toRevId?: number) {
  const s = inspectSrc.value.trim()
  if (!s) return
  busy.value = 'undo_entry'
  try {
    const res = await undoEntryRevision(props.project.id, s, toRevId)
    if (res.project) app.upsertProject(res.project)
    toast.success(res.result.removed ? '已撤销单句修改（恢复为空）' : `已恢复单句为「${res.result.restored_dst}」`)
    await Promise.all([handleInspectEntry(), loadBatches()])
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '撤销单句失败')
  } finally {
    busy.value = null
  }
}

async function handleUndoBatch(batch: HistoryBatchItem) {
  busy.value = `undo_${batch.batch_id}`
  try {
    const res = await undoHistoryBatch(props.project.id, batch.batch_id)
    if (res.project) app.upsertProject(res.project)
    toast.success(`已整批撤销「${batch.label}」（还原 ${res.result.restored} 条，移除 ${res.result.removed} 条）`)
    await loadBatches()
    if (inspectSrc.value.trim()) await handleInspectEntry()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '整批撤销失败')
  } finally {
    busy.value = null
  }
}

function fmtTime(ts?: number): string {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false })
}

watch(() => props.initialSrc, (val) => {
  if (val) {
    inspectSrc.value = val
    void handleInspectEntry()
  }
})

onMounted(() => {
  void loadBatches()
  if (inspectSrc.value.trim()) void handleInspectEntry()
})
</script>

<template>
  <div class="space-y-4 text-xs">
    <!-- 1. 三层翻译记忆复用 -->
    <div class="space-y-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <Database class="h-4 w-4 text-indigo-500" />
          <div>
            <h3 class="text-sm font-semibold">分层翻译记忆（项目 → 系列 → 全局）</h3>
            <p class="text-[11px] text-zinc-500 dark:text-zinc-400">
              长句单义可直接复用；短句和多义词强制列出候选与来源，结合场景确认后写入。
            </p>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            :disabled="busy !== null"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1.5 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleSyncTm"
          >
            <Loader2 v-if="busy === 'sync'" class="h-3.5 w-3.5 animate-spin" />
            <UploadCloud v-else class="h-3.5 w-3.5" />
            <span>同步当前词库到记忆库</span>
          </button>
          <button
            type="button"
            :disabled="busy !== null"
            class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handlePreviewTm"
          >
            <Loader2 v-if="busy === 'preview'" class="h-3.5 w-3.5 animate-spin" />
            <Search v-else class="h-3.5 w-3.5" />
            <span>扫描可复用记忆</span>
          </button>
        </div>
      </div>

      <div v-if="tmPreview" class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-zinc-50 px-3 py-2 font-mono text-[11px] dark:bg-zinc-950">
          <span>
            未翻 {{ tmPreview.missing_total }} 句 · 命中 {{ tmPreview.counts.matched }}（自动复用 {{ tmPreview.counts.auto_reusable }} · 待场景确认 {{ tmPreview.counts.needs_confirm }}）
          </span>
          <button
            v-if="tmPreview.auto_reusable.length > 0"
            type="button"
            :disabled="busy !== null"
            class="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 font-sans text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            @click="handleApplyAuto"
          >
            <Check class="h-3.5 w-3.5" />
            <span>一键复用 {{ tmPreview.auto_reusable.length }} 条</span>
          </button>
        </div>

        <!-- 短句/多义词待场景确认 -->
        <div v-if="tmPreview.needs_confirm.length > 0" class="space-y-2">
          <div class="flex items-center justify-between">
            <span class="inline-flex items-center gap-1 font-medium text-amber-700 dark:text-amber-300">
              <AlertTriangle class="h-3.5 w-3.5" />
              <span>短句 / 多义词待结合场景确认 ({{ tmPreview.needs_confirm.length }})</span>
            </span>
            <button
              type="button"
              :disabled="busy !== null || confirmedPickList.length === 0"
              class="rounded bg-amber-600 px-2.5 py-1 font-medium text-white hover:bg-amber-500 disabled:opacity-40"
              @click="handleApplyConfirmed"
            >
              应用已确认 ({{ confirmedPickList.length }})
            </button>
          </div>
          <div class="max-h-52 space-y-2 overflow-y-auto">
            <div
              v-for="row in tmPreview.needs_confirm"
              :key="row.src"
              class="rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="font-mono font-medium">{{ row.src }}</span>
                <span class="text-[11px] text-amber-700 dark:text-amber-300">{{ row.confirm_reason }}</span>
              </div>
              <div class="mt-1.5 flex flex-wrap gap-1.5">
                <button
                  v-for="(cand, ci) in row.candidates"
                  :key="`${row.src}-${ci}`"
                  type="button"
                  class="rounded border px-2 py-0.5 text-[11px] transition-colors"
                  :class="
                    confirmPicks[row.src] === cand.dst
                      ? 'border-indigo-500 bg-indigo-500/15 font-medium text-indigo-700 dark:text-indigo-300'
                      : 'border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900 dark:text-zinc-300'
                  "
                  @click="confirmPicks[row.src] = confirmPicks[row.src] === cand.dst ? '' : cand.dst"
                >
                  {{ cand.dst }} · {{ scopeLabel[cand.scope] || cand.scope }}
                  <span v-if="cand.source_project_name" class="opacity-70">({{ cand.source_project_name }})</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 2. 单句来源、版本对比与单句撤销 -->
    <div class="space-y-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center gap-2">
        <GitCompare class="h-4 w-4 text-indigo-500" />
        <h3 class="text-sm font-semibold">单句来源查询、版本对比与撤销</h3>
      </div>

      <form class="flex flex-wrap items-center gap-2" @submit.prevent="handleInspectEntry">
        <input
          v-model="inspectSrc"
          type="text"
          placeholder="输入原文（或在词典表点击某行的「历史」按钮）"
          class="min-w-[200px] flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
        />
        <button
          type="submit"
          :disabled="busy !== null || !inspectSrc.trim()"
          class="rounded-lg border border-zinc-200 px-3 py-1.5 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:hover:bg-white/5"
        >
          查询版本
        </button>
      </form>

      <div v-if="entryHistory" class="space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-zinc-50 px-3 py-2 dark:bg-zinc-950">
          <div>
            <span class="text-zinc-500">当前译文：</span>
            <span class="font-medium">{{ entryHistory.current?.dst || '（空）' }}</span>
            <span v-if="entryHistory.current?.source" class="ml-2 rounded bg-zinc-200 px-1.5 py-0.5 font-mono text-[10px] dark:bg-white/10">
              来源 {{ entryHistory.current.source }}
            </span>
          </div>
          <div v-if="entryHistory.revisions.length > 0" class="flex items-center gap-1.5">
            <button
              type="button"
              :disabled="busy !== null"
              class="rounded border border-zinc-200 px-2 py-0.5 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
              @click="handleDiffLatest()"
            >
              对比最新改动
            </button>
            <button
              type="button"
              :disabled="busy !== null"
              class="inline-flex items-center gap-1 rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-700 hover:bg-amber-500/10 dark:text-amber-300"
              @click="handleUndoEntry()"
            >
              <RotateCcw class="h-3 w-3" />
              <span>撤销单句修改</span>
            </button>
          </div>
        </div>

        <div v-if="entryDiff" class="rounded-lg border border-indigo-500/30 bg-indigo-500/5 p-2.5 font-mono text-[11px]">
          <div class="text-rose-600 dark:text-rose-400">- 旧版：{{ entryDiff.from_dst || '（空）' }}</div>
          <div class="text-emerald-700 dark:text-emerald-300">+ 新版：{{ entryDiff.to_dst || '（空）' }}</div>
        </div>

        <div v-if="entryHistory.revisions.length === 0" class="py-3 text-center text-zinc-400">
          该词条暂无历史修改记录
        </div>
        <div v-else class="max-h-40 divide-y divide-zinc-200 overflow-y-auto rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
          <div
            v-for="rev in entryHistory.revisions"
            :key="rev.rev_id"
            class="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5"
          >
            <div class="min-w-0 flex-1">
              <span class="font-mono text-[10px] text-zinc-400">#{{ rev.rev_id }}</span>
              <span class="ml-1.5 font-medium">{{ rev.new_dst || '（删除）' }}</span>
              <span class="ml-2 text-[11px] text-zinc-400">{{ rev.batch_label }} · {{ rev.new_source }} · {{ fmtTime(rev.created_at) }}</span>
            </div>
            <button
              type="button"
              :disabled="busy !== null"
              class="rounded border border-zinc-200 px-2 py-0.5 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
              @click="handleUndoEntry(rev.rev_id)"
            >
              恢复此版
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 3. 整批修改历史与一键撤销 -->
    <div class="space-y-2.5 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center gap-2">
        <History class="h-4 w-4 text-indigo-500" />
        <h3 class="text-sm font-semibold">整批修改历史 ({{ batches.length }})</h3>
      </div>

      <div v-if="batches.length === 0" class="py-4 text-center text-zinc-400">
        暂无整批修改记录
      </div>
      <div v-else class="max-h-48 divide-y divide-zinc-200 overflow-y-auto rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
        <div
          v-for="b in batches"
          :key="b.batch_id"
          class="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
        >
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2">
              <span class="font-medium">{{ b.label }}</span>
              <span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] text-zinc-500 dark:bg-white/10 dark:text-zinc-300">
                {{ b.entry_count }} 条
              </span>
              <span v-if="b.undone" class="rounded bg-zinc-200 px-1.5 py-0.5 text-[10px] text-zinc-500 dark:bg-white/10">
                已撤销
              </span>
            </div>
            <div class="font-mono text-[11px] text-zinc-400">
              {{ b.source }} · {{ fmtTime(b.created_at) }}
            </div>
          </div>
          <button
            v-if="!b.undone && b.action !== 'undo_batch' && b.action !== 'undo_entry'"
            type="button"
            :disabled="busy !== null"
            class="inline-flex items-center gap-1 rounded-md border border-amber-500/40 px-2.5 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-500/10 disabled:opacity-40 dark:text-amber-300"
            @click="handleUndoBatch(b)"
          >
            <RotateCcw class="h-3 w-3" />
            <span>撤销整批</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
