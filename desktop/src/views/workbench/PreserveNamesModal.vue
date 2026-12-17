<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Check, FolderOpen, Loader2, Sparkles, UserCheck, X } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  confirmNameLocks,
  extractNameCandidates,
  fetchNameLocks,
  fetchRetranslateSnapshots,
  rollbackRetranslateSnapshot,
  startPreserveNamesRetranslate,
  unlockNameLock,
  type NameCandidateExtraction,
  type NameConflictItem,
  type NameLockItem,
  type NameLockKind,
  type RetranslateSnapshotSummary,
} from '@/api/nameLocks'
import { browsePath } from '@/api/projects'
import NameLocksManageSection from '@/views/workbench/NameLocksManageSection.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'started', taskId: string): void
}>()

const app = useAppStore()
const toast = useToastStore()

const oldJsonPath = ref('')
const extraction = ref<NameCandidateExtraction | null>(null)
const draftDst = ref<Record<string, string>>({})
const selectedSrcs = ref<Record<string, boolean>>({})

const locks = ref<NameLockItem[]>([])
const conflicts = ref<NameConflictItem[]>([])
const snapshots = ref<RetranslateSnapshotSummary[]>([])

const keepOldStyle = ref(false)
const incremental = ref(false)
const busy = ref<string | null>(null)

const kindLabels: Record<NameLockKind, string> = {
  full_name: '全名',
  short_name: '简称',
  nickname: '昵称',
  honorific: '敬称',
  alias: '别名',
}

const selectedToConfirmCount = computed(() => {
  if (!extraction.value) return 0
  return extraction.value.candidates.filter(
    (c) => selectedSrcs.value[c.src] && (draftDst.value[c.src] || '').trim()
  ).length
})

const lockedCount = computed(() => locks.value.filter((x) => x.locked).length)

async function refreshState() {
  try {
    const [nl, sn] = await Promise.all([
      fetchNameLocks(props.project.id),
      fetchRetranslateSnapshots(props.project.id),
    ])
    locks.value = nl.locks || []
    conflicts.value = nl.conflicts || []
    snapshots.value = sn.snapshots || []
  } catch {
    // ignore initial load failure
  }
}

async function pickOldJson() {
  try {
    const mod = await import('@tauri-apps/plugin-dialog')
    const picked = await mod.open({
      multiple: false,
      title: '选择旧版翻译 JSON / zlib 词典',
      filters: [{ name: '词典文件', extensions: ['json', 'zlib', 'mp3'] }],
    })
    if (typeof picked === 'string' && picked) {
      oldJsonPath.value = picked
      await handleExtract()
      return
    }
    if (picked === null) return
  } catch {
    // fallback to backend picker
  }
  try {
    const res = await browsePath('file')
    if (res.path) {
      oldJsonPath.value = res.path
      await handleExtract()
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择文件失败')
  }
}

async function handleExtract() {
  const p = oldJsonPath.value.trim()
  if (!p) return
  busy.value = 'extract'
  try {
    const res = await extractNameCandidates(props.project.id, p)
    extraction.value = res.extraction
    const dstMap: Record<string, string> = {}
    const selMap: Record<string, boolean> = {}
    for (const c of res.extraction.candidates) {
      const initDst = c.existing_lock?.dst || c.suggested_dst || ''
      dstMap[c.src] = initDst
      selMap[c.src] = Boolean(initDst)
    }
    draftDst.value = dstMap
    selectedSrcs.value = selMap
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '提取旧译名候选失败')
  } finally {
    busy.value = null
  }
}

async function handleBatchConfirm() {
  if (!extraction.value) return
  const items = extraction.value.candidates
    .filter((c) => selectedSrcs.value[c.src] && (draftDst.value[c.src] || '').trim())
    .map((c) => ({
      src: c.src,
      dst: (draftDst.value[c.src] || '').trim(),
      kind: c.kind,
      character: c.character || c.src,
      locked: true,
      source: c.source,
    }))
  if (items.length === 0) {
    toast.info('请先勾选并填写要确认的人名译名')
    return
  }
  busy.value = 'confirm'
  try {
    const res = await confirmNameLocks(props.project.id, items)
    locks.value = res.result.locks || []
    const rej = res.result.locked_rejected?.length || 0
    toast.success(
      rej > 0
        ? `已确认 ${res.result.confirmed} 个人名（${rej} 个已锁定项需先解锁再更名）`
        : `已确认并锁定 ${res.result.confirmed} 个人名译名`
    )
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量确认失败')
  } finally {
    busy.value = null
  }
}

async function handleAddManual(payload: { src: string; dst: string; kind: NameLockKind }) {
  busy.value = 'manual'
  try {
    const res = await confirmNameLocks(props.project.id, [
      { ...payload, character: payload.src, locked: true, source: 'manual' },
    ])
    locks.value = res.result.locks || []
    toast.success(`已锁定「${payload.src} → ${payload.dst}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加锁名失败')
  } finally {
    busy.value = null
  }
}

async function handleUnlock(src: string) {
  busy.value = 'unlock'
  try {
    const res = await unlockNameLock(props.project.id, src, false)
    locks.value = res.result.locks || []
    toast.info(`已解锁「${src}」，现在可修改译名并重新锁定`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '解锁失败')
  } finally {
    busy.value = null
  }
}

async function handleRemove(src: string) {
  busy.value = 'remove'
  try {
    const res = await unlockNameLock(props.project.id, src, true)
    locks.value = res.result.locks || []
    toast.info(`已移除「${src}」的译名锁定`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移除失败')
  } finally {
    busy.value = null
  }
}

async function handleRelock(item: { src: string; dst: string; kind: NameLockKind; character: string }) {
  busy.value = 'relock'
  try {
    const res = await confirmNameLocks(props.project.id, [{ ...item, locked: true }], true)
    locks.value = res.result.locks || []
    toast.success(`已更新并重新锁定「${item.src} → ${item.dst}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    busy.value = null
  }
}

async function handleRollback(snapshotId: string) {
  const ok = await toast.confirm({
    title: '切回重译前旧包',
    message: '确定还原到此旧方案快照吗？旧正文与原词库将完整恢复，已确认的人名锁定列表保持不变。',
    confirmText: '确认切回',
  })
  if (!ok) return
  busy.value = 'rollback'
  try {
    const res = await rollbackRetranslateSnapshot(props.project.id, { snapshot_id: snapshotId })
    if (res.project) app.upsertProject(res.project)
    toast.success('已切回旧方案并还原旧正文')
    await refreshState()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切回旧包失败')
  } finally {
    busy.value = null
  }
}

async function handleStartRetranslate() {
  busy.value = 'start'
  try {
    const res = await startPreserveNamesRetranslate(props.project.id, {
      old_dict_path: oldJsonPath.value.trim() || undefined,
      keep_old_style: keepOldStyle.value,
      incremental: incremental.value,
    })
    toast.success('已启动「保留旧人名，重译全文」任务（旧方案已自动保存为可切回快照）')
    emit('started', res.task_id)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动重译失败')
  } finally {
    busy.value = null
  }
}

onMounted(() => {
  void refreshState()
})
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
    <div class="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <header class="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex items-center gap-2">
          <UserCheck class="h-4 w-4 text-indigo-500" />
          <h3 class="text-sm font-semibold">保留习惯译名，重新精翻全文</h3>
        </div>
        <button
          type="button"
          class="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5 dark:hover:text-zinc-200"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </header>

      <div class="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
        <!-- 1. 从旧 JSON 提取候选 -->
        <div class="space-y-3 rounded-xl border border-zinc-200 p-3.5 dark:border-white/10">
          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              :disabled="busy !== null"
              class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              @click="pickOldJson"
            >
              <FolderOpen class="h-3.5 w-3.5" />
              <span>选择旧翻译 JSON</span>
            </button>
            <input
              v-model="oldJsonPath"
              type="text"
              placeholder="输入或选择旧版 ManualTransFile.json（只读解析，不修改原文件）"
              class="min-w-[200px] flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
              @keyup.enter="handleExtract"
            />
            <button
              type="button"
              :disabled="!oldJsonPath.trim() || busy !== null"
              class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs font-medium hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
              @click="handleExtract"
            >
              <Loader2 v-if="busy === 'extract'" class="h-3.5 w-3.5 animate-spin" />
              <span>提取候选</span>
            </button>
          </div>

          <div v-if="extraction" class="space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-zinc-500">
              <span>
                候选 {{ extraction.summary.total }} · 冲突 {{ extraction.summary.conflict }} ·
                待确认 {{ extraction.summary.needs_confirm }} · 就绪 {{ extraction.summary.ready }} ·
                待补录 {{ extraction.summary.pending_manual }}
              </span>
              <button
                type="button"
                :disabled="busy !== null || selectedToConfirmCount === 0"
                class="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 font-sans text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                @click="handleBatchConfirm"
              >
                <Check class="h-3.5 w-3.5" />
                <span>批量确认锁定 ({{ selectedToConfirmCount }})</span>
              </button>
            </div>

            <div class="max-h-56 space-y-2 overflow-y-auto">
              <div
                v-for="cand in extraction.candidates"
                :key="cand.src"
                class="rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-white/10 dark:bg-zinc-950"
              >
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <label class="inline-flex cursor-pointer items-center gap-2">
                    <input v-model="selectedSrcs[cand.src]" type="checkbox" />
                    <span class="rounded bg-zinc-200 px-1.5 py-0.5 text-[10px] dark:bg-white/10">
                      {{ kindLabels[cand.kind] || cand.kind }}
                    </span>
                    <span class="font-mono font-medium">{{ cand.src }}</span>
                    <span
                      v-if="cand.status === 'conflict'"
                      class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300"
                    >
                      多译名冲突
                    </span>
                    <span
                      v-else-if="cand.status === 'pending_manual'"
                      class="rounded bg-zinc-200 px-1.5 py-0.5 text-[10px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300"
                    >
                      待手动补录
                    </span>
                  </label>
                  <input
                    v-model="draftDst[cand.src]"
                    type="text"
                    placeholder="填写确认译名"
                    class="w-36 rounded border border-zinc-200 bg-white px-2 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
                    @input="selectedSrcs[cand.src] = Boolean((draftDst[cand.src] || '').trim())"
                  />
                </div>

                <!-- 多译名变体快速选择 -->
                <div v-if="cand.variants.length > 0" class="mt-1.5 flex flex-wrap items-center gap-1.5">
                  <span class="text-[11px] text-zinc-400">旧包候选：</span>
                  <button
                    v-for="v in cand.variants"
                    :key="`${cand.src}-${v.dst}`"
                    type="button"
                    class="rounded border px-2 py-0.5 text-[11px] transition-colors"
                    :class="
                      draftDst[cand.src] === v.dst
                        ? 'border-indigo-500 bg-indigo-500/10 text-indigo-600 dark:text-indigo-300'
                        : 'border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:bg-zinc-900 dark:text-zinc-300'
                    "
                    @click="draftDst[cand.src] = v.dst; selectedSrcs[cand.src] = true"
                  >
                    {{ v.dst }} ({{ v.count }}次)
                  </button>
                </div>

                <!-- 来源例句 -->
                <div v-if="cand.examples.length > 0" class="mt-1.5 truncate text-[11px] text-zinc-400">
                  例句：{{ cand.examples[0].src }} → {{ cand.examples[0].dst }}
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 2. 已确认译名管理、冲突与切回旧包 -->
        <NameLocksManageSection
          :locks="locks"
          :conflicts="conflicts"
          :snapshots="snapshots"
          :busy="busy !== null"
          @add-manual="handleAddManual"
          @unlock="handleUnlock"
          @remove="handleRemove"
          @relock="handleRelock"
          @rollback="handleRollback"
        />
      </div>

      <!-- 底部执行控制栏 -->
      <footer class="flex flex-wrap items-center justify-between gap-3 border-t border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex flex-wrap items-center gap-4 text-xs text-zinc-600 dark:text-zinc-300">
          <label class="inline-flex cursor-pointer items-center gap-1.5">
            <input v-model="keepOldStyle" type="checkbox" />
            <span>沿用旧文风（默认关闭）</span>
          </label>
          <label class="inline-flex cursor-pointer items-center gap-1.5">
            <input v-model="incremental" type="checkbox" />
            <span>增量模式（跳过已精翻句）</span>
          </label>
        </div>

        <div class="flex items-center gap-2">
          <button
            type="button"
            class="rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
            @click="emit('close')"
          >
            关闭
          </button>
          <button
            type="button"
            :disabled="busy !== null || lockedCount === 0"
            class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            @click="handleStartRetranslate"
          >
            <Loader2 v-if="busy === 'start'" class="h-3.5 w-3.5 animate-spin" />
            <Sparkles v-else class="h-3.5 w-3.5" />
            <span>保留旧人名，重译全文 ({{ lockedCount }} 锁名)</span>
          </button>
        </div>
      </footer>
    </div>
  </div>
</template>
