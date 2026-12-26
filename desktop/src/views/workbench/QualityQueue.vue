<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { fetchQualityQueue, setQueueDecision, type Decision, type QualityKind, type QueueFilter, type QualityPage, type QueueRow } from '@/api/qualityQueue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ projectId: string; active: boolean; revision: number }>()
const emit = defineEmits<{ locate: [row: QueueRow]; reuse: [src: string] }>()
const app = useAppStore()
const toast = useToastStore()
const filters = reactive<QueueFilter>({ kind: 'all', state: 'pending', page: 1, size: 25, query: '' })
const labels: Record<QualityKind, string> = {
  failed: '翻译失败', qa: 'QA 异常', memory: '可复用记忆', untranslated: '未译',
  locked: '人工锁定', google: '机翻兜底', translated: '已译',
}
const states = { pending: '待处理', done: '已完成', ignored: '已忽略' }
const result = ref<QualityPage>()
const busy = ref(false)
const error = ref('')
const search = ref('')
const summary = computed(() => result.value?.summary)
const pages = computed(() => Math.max(1, Math.ceil((result.value?.total || 0) / filters.size)))
const mountLabel = computed(() => {
  const s = summary.value
  if (!s || s.ocr_only) return '仅 OCR'
  if (!s.can_mount) return '不支持运行期挂载'
  if (s.mounted) return '已挂载'
  return s.mount_ready ? '可挂载' : '待检查游戏目录或补充命中译文'
})
let generation = 0
async function load(page = 1) {
  const request = ++generation
  busy.value = true
  error.value = ''
  try {
    const data = await fetchQualityQueue(props.projectId, { ...filters, page })
    if (request !== generation) return
    result.value = data
    filters.page = data.page
  } catch (err) {
    if (request === generation) error.value = err instanceof Error ? err.message : '读取队列失败'
  } finally {
    if (request === generation) busy.value = false
  }
}
async function decide(row: QueueRow, state: Decision) {
  if (busy.value) return
  busy.value = true
  try {
    await setQueueDecision(props.projectId, filters, row, state)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存处理状态失败')
  } finally {
    await load(filters.page)
  }
}
function reset() {
  filters.kind = 'all'
  filters.state = 'all'
  filters.query = search.value = ''
  void load()
}
watch(() => [props.active, props.revision], () => {
  if (props.active) void load(filters.page)
}, { immediate: true })
</script>

<template>
  <section class="kt-border kt-surface space-y-3 rounded-xl border p-4 text-xs" :aria-busy="busy">
    <div v-if="summary" class="flex flex-wrap items-center gap-3">
      <strong v-if="!summary.ocr_only">覆盖 {{ summary.translated }}/{{ summary.total }}（{{ summary.coverage_pct }}%）</strong>
      <span>自动 QA {{ summary.qa_checked_at ? new Date(summary.qa_checked_at * 1000).toLocaleString() : '未运行' }}</span>
      <span v-if="summary.qa_stale" class="text-[var(--amber)]">报告已过期，请重新质检</span>
      <span>上次异常 {{ summary.counts.qa }} 句 · 失败 {{ summary.counts.failed }} · 锁定 {{ summary.counts.locked }}</span>
      <button v-if="summary.can_mount" @click="app.workbenchTab = 'pipeline'">{{ mountLabel }} · 去流水线</button>
      <span v-else>{{ mountLabel }}</span>
      <button v-if="summary.ocr_fallback" @click="app.workbenchTab = 'ocr'">打开 OCR</button>
    </div>
    <form class="flex flex-wrap items-center gap-2" @submit.prevent="filters.query = search.trim(); load()">
      <select v-model="filters.kind" aria-label="队列类型" :disabled="busy" @change="load()">
        <option value="all">全部行动项</option>
        <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }} {{ summary?.counts[key] }}</option>
      </select>
      <select v-model="filters.state" aria-label="处理状态" :disabled="busy" @change="load()">
        <option value="all">全部状态</option>
        <option v-for="(label, key) in states" :key="key" :value="key">{{ label }} {{ result?.states[key] }}</option>
      </select>
      <input v-model="search" class="kt-border min-w-0 rounded border bg-transparent px-2 py-1" placeholder="搜索原文或译文" />
      <button :disabled="busy">{{ busy ? '加载中…' : '查询' }}</button>
      <button type="button" :disabled="busy" @click="reset">重置筛选</button>
    </form>
    <p v-if="error" role="alert">{{ error }} <button @click="load(filters.page)">重试</button></p>
    <template v-else-if="result">
      <p v-if="result.warnings?.length" data-testid="quality-queue-warning" role="status" class="break-all text-[var(--amber)]">
        {{ result.warnings.join(' ') }}
      </p>
      <p class="kt-text-sec">类型统计全部原文，同句可有多个标签。状态仅统计当前类型和搜索范围内的条目。</p>
      <p class="kt-text-sec">完成和忽略只更新队列状态。译文、QA 问题或记忆候选发生变化后，该句会回到待处理。</p>
      <p v-if="!result.total && !busy">当前没有匹配项</p>
      <div v-for="row in result.items" :key="row.src" class="kt-border flex flex-wrap items-center gap-3 border-t py-2">
        <div class="min-w-0 flex-1 basis-72 space-y-1">
          <div class="kt-text-sec">{{ row.tags.map(tag => labels[tag]).join(' · ') }} · {{ states[row.state] }}</div>
          <p class="line-clamp-2 break-all whitespace-pre-wrap" :title="row.src">{{ row.src }}</p>
          <p v-if="row.dst" class="kt-text-sec line-clamp-2 break-all" :title="row.dst">{{ row.dst }}</p>
          <p v-if="row.memory_dst" class="kt-text-sec line-clamp-2 break-all" :title="row.memory_dst">记忆候选：{{ row.memory_dst }}</p>
          <p v-if="row.note" class="line-clamp-2 break-all text-[var(--amber)]" :title="row.note">{{ row.note }}</p>
        </div>
        <div class="flex flex-wrap gap-2">
          <button :disabled="busy" @click="emit('locate', row)">定位校对</button>
          <button v-if="row.tags.includes('memory')" :disabled="busy" @click="emit('reuse', row.src)">复用记忆</button>
          <button v-if="row.state === 'pending'" :disabled="busy" @click="decide(row, 'done')">完成</button>
          <button v-if="row.state === 'pending'" :disabled="busy" @click="decide(row, 'ignored')">忽略</button>
          <button v-else :disabled="busy" @click="decide(row, 'pending')">重新打开</button>
        </div>
      </div>
      <div class="flex flex-wrap items-center justify-end gap-2">
        <span>共 {{ result.total }} 句 · {{ result.page }} / {{ pages }}</span>
        <button :disabled="busy || result.page <= 1" @click="load(result.page - 1)">上一页</button>
        <button :disabled="busy || result.page >= pages" @click="load(result.page + 1)">下一页</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
button, select { background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 6px; padding: 4px 8px; }
button:hover { color: var(--accent); }
button:disabled { opacity: .5; }
</style>
