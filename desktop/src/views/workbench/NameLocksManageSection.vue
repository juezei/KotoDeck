<script setup lang="ts">
import { ref } from 'vue'
import { AlertTriangle, Lock, Plus, RotateCcw, Trash2, Unlock } from 'lucide-vue-next'
import type {
  NameConflictItem,
  NameLockItem,
  NameLockKind,
  RetranslateSnapshotSummary,
} from '@/api/nameLocks'

defineProps<{
  locks: NameLockItem[]
  conflicts: NameConflictItem[]
  snapshots: RetranslateSnapshotSummary[]
  busy: boolean
}>()

const emit = defineEmits<{
  (e: 'addManual', payload: { src: string; dst: string; kind: NameLockKind }): void
  (e: 'unlock', src: string): void
  (e: 'remove', src: string): void
  (e: 'relock', item: { src: string; dst: string; kind: NameLockKind; character: string }): void
  (e: 'rollback', snapshotId: string): void
}>()

const manualSrc = ref('')
const manualDst = ref('')
const manualKind = ref<NameLockKind>('full_name')
const editDrafts = ref<Record<string, string>>({})

const kindLabels: Record<NameLockKind, string> = {
  full_name: '全名',
  short_name: '简称',
  nickname: '昵称',
  honorific: '敬称',
  alias: '别名',
}

function submitManual() {
  const s = manualSrc.value.trim()
  const d = manualDst.value.trim()
  if (!s || !d) return
  emit('addManual', { src: s, dst: d, kind: manualKind.value })
  manualSrc.value = ''
  manualDst.value = ''
}

function saveRelock(lk: NameLockItem) {
  const nextDst = (editDrafts.value[lk.src] ?? lk.dst).trim()
  if (!nextDst) return
  emit('relock', { src: lk.src, dst: nextDst, kind: lk.kind, character: lk.character || lk.src })
}

function formatTime(ts?: number): string {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false })
}
</script>

<template>
  <div class="space-y-4">
    <!-- 手动补录习惯译名 -->
    <div class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
      <div class="mb-2 text-[11px] font-medium text-zinc-600 dark:text-zinc-300">
        手动补录习惯译名（无独立姓名键或新增别名时使用）
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <input
          v-model="manualSrc"
          type="text"
          placeholder="原名/昵称/敬称（如 みーちゃん）"
          class="min-w-[140px] flex-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <input
          v-model="manualDst"
          type="text"
          placeholder="确认中文译名（如 小美）"
          class="min-w-[130px] flex-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <select
          v-model="manualKind"
          aria-label="称呼类型"
          class="rounded-md border border-zinc-200 bg-white px-2 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        >
          <option value="full_name">全名</option>
          <option value="short_name">简称</option>
          <option value="nickname">昵称</option>
          <option value="honorific">敬称</option>
          <option value="alias">别名</option>
        </select>
        <button
          type="button"
          :disabled="busy || !manualSrc.trim() || !manualDst.trim()"
          class="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
          @click="submitManual"
        >
          <Plus class="h-3.5 w-3.5" />
          <span>锁定添加</span>
        </button>
      </div>
    </div>

    <!-- 已保存的习惯译名列表 -->
    <div class="space-y-2">
      <div class="flex items-center justify-between text-xs font-medium text-zinc-700 dark:text-zinc-200">
        <span>当前作品已保存译名 ({{ locks.length }})</span>
        <span class="text-[11px] font-normal text-zinc-400">已锁定项跨版本沿用，需先解锁才能更名</span>
      </div>

      <div
        v-if="locks.length === 0"
        class="rounded-lg border border-dashed border-zinc-300 py-5 text-center text-xs text-zinc-400 dark:border-white/10"
      >
        尚未确认任何习惯译名，请从旧 JSON 提取或上方手动补录
      </div>

      <div v-else class="max-h-48 divide-y divide-zinc-200 overflow-y-auto rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
        <div
          v-for="lk in locks"
          :key="lk.src"
          class="flex flex-wrap items-center justify-between gap-2 bg-white px-3 py-2 text-xs dark:bg-zinc-900"
        >
          <div class="flex min-w-0 flex-1 items-center gap-2">
            <span class="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500 dark:bg-white/10 dark:text-zinc-300">
              {{ kindLabels[lk.kind] || lk.kind }}
            </span>
            <span class="truncate font-mono text-zinc-700 dark:text-zinc-200">{{ lk.src }}</span>
            <span class="text-zinc-400">→</span>
            <template v-if="lk.locked">
              <span class="font-medium text-indigo-600 dark:text-indigo-300">{{ lk.dst }}</span>
              <Lock class="h-3 w-3 shrink-0 text-emerald-500" />
            </template>
            <template v-else>
              <input
                :value="editDrafts[lk.src] ?? lk.dst"
                type="text"
                class="w-28 rounded border border-amber-500/40 bg-amber-500/5 px-2 py-0.5 text-xs outline-none focus:border-indigo-500"
                @input="(e) => { editDrafts[lk.src] = (e.target as HTMLInputElement).value }"
              />
              <button
                type="button"
                :disabled="busy"
                class="rounded bg-emerald-600 px-2 py-0.5 text-[11px] text-white hover:bg-emerald-500 disabled:opacity-40"
                @click="saveRelock(lk)"
              >
                保存并锁定
              </button>
            </template>
          </div>

          <div class="flex items-center gap-1.5">
            <button
              v-if="lk.locked"
              type="button"
              :disabled="busy"
              class="inline-flex items-center gap-1 rounded border border-zinc-200 px-2 py-0.5 text-[11px] text-zinc-600 hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
              @click="emit('unlock', lk.src)"
            >
              <Unlock class="h-3 w-3" />
              <span>解锁</span>
            </button>
            <button
              type="button"
              :disabled="busy"
              title="移除此译名锁定"
              class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500 disabled:opacity-40"
              @click="emit('remove', lk.src)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 译后人名冲突待确认 -->
    <div
      v-if="conflicts.length > 0"
      class="space-y-1.5 rounded-lg border border-rose-500/30 bg-rose-500/8 p-3 text-xs"
    >
      <div class="flex items-center gap-1.5 font-medium text-rose-700 dark:text-rose-300">
        <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
        <span>上次重译检出 {{ conflicts.length }} 条人名冲突（未写入缓存，请核对或重试）</span>
      </div>
      <div class="max-h-32 space-y-1 overflow-y-auto font-mono text-[11px]">
        <div
          v-for="(cf, idx) in conflicts"
          :key="`${cf.src}-${idx}`"
          class="rounded bg-white/80 px-2 py-1 dark:bg-zinc-900/80"
        >
          <div>原文：{{ cf.src }}</div>
          <div class="text-emerald-700 dark:text-emerald-300">期望译名：{{ cf.src_name }} → {{ cf.expected }}</div>
          <div class="text-rose-600 dark:text-rose-400">实际译文：{{ cf.actual }}</div>
        </div>
      </div>
    </div>

    <!-- 切回旧包快照 -->
    <div v-if="snapshots.length > 0" class="space-y-1.5">
      <div class="text-xs font-medium text-zinc-700 dark:text-zinc-200">
        重译前旧方案快照（随时可切回还原旧正文）
      </div>
      <div class="max-h-32 divide-y divide-zinc-200 overflow-y-auto rounded-lg border border-zinc-200 dark:divide-white/10 dark:border-white/10">
        <div
          v-for="snap in snapshots"
          :key="snap.snapshot_id"
          class="flex items-center justify-between gap-2 bg-white px-3 py-2 text-xs dark:bg-zinc-900"
        >
          <div class="min-w-0">
            <div class="truncate font-medium">{{ snap.label }}</div>
            <div class="font-mono text-[11px] text-zinc-400">
              {{ formatTime(snap.exported_at) }} · {{ snap.entries_count }} 条译文
            </div>
          </div>
          <button
            type="button"
            :disabled="busy"
            class="inline-flex shrink-0 items-center gap-1 rounded-md border border-amber-500/40 px-2.5 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-500/10 disabled:opacity-40 dark:text-amber-300"
            @click="emit('rollback', snap.snapshot_id)"
          >
            <RotateCcw class="h-3 w-3" />
            <span>切回旧包</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
