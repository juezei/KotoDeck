<script setup lang="ts">
import { ref } from 'vue'
import { AlertTriangle, Eye, Loader2 } from 'lucide-vue-next'
import {
  previewProjectUpgrade,
  type UpgradeDiffCategory,
  type UpgradeDiffPreview,
} from '@/api/upgradeDiff'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  projectId: string
  newGameDir: string
}>()

const toast = useToastStore()
const loading = ref(false)
const preview = ref<UpgradeDiffPreview | null>(null)
const activeTab = ref<UpgradeDiffCategory>('added')

const tabs: Array<{ key: UpgradeDiffCategory; label: string }> = [
  { key: 'reusable', label: '可复用' },
  { key: 'added', label: '新增' },
  { key: 'changed', label: '变更' },
  { key: 'obsolete', label: '失效' },
  { key: 'conflicts', label: '冲突' },
]

async function handlePreview() {
  const dir = props.newGameDir.trim()
  if (!dir) {
    toast.info('请先选择新版游戏目录')
    return
  }
  loading.value = true
  try {
    const res = await previewProjectUpgrade(props.projectId, dir)
    preview.value = res.preview
    activeTab.value = res.preview.counts.conflicts > 0 ? 'conflicts' : 'added'
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '预览升级差异失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="space-y-2.5">
    <div class="flex items-center justify-between gap-2">
      <span class="text-[11px] text-zinc-500 dark:text-zinc-400">
        升级会保留旧版本在「多版本安装目录」中随时可启动，仅按需补译新增内容
      </span>
      <button
        type="button"
        :disabled="loading || !newGameDir.trim()"
        class="inline-flex shrink-0 items-center gap-1 rounded-lg border border-indigo-500/40 px-2.5 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-500/10 disabled:opacity-40 dark:text-indigo-300"
        @click="handlePreview"
      >
        <Loader2 v-if="loading" class="h-3.5 w-3.5 animate-spin" />
        <Eye v-else class="h-3.5 w-3.5" />
        <span>预览升级差异</span>
      </button>
    </div>

    <div
      v-if="preview"
      class="space-y-2.5 rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-xs dark:border-white/10 dark:bg-zinc-950"
    >
      <div class="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
        <span>
          新版共 {{ preview.counts.new_unique }} 句（继承复用率
          {{ preview.reuse_rate === null ? '—' : `${preview.reuse_rate.toFixed(1)}%` }}）
        </span>
        <span class="text-emerald-600 dark:text-emerald-400">旧版本将保留可启动</span>
      </div>

      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="t in tabs"
          :key="t.key"
          type="button"
          class="rounded-full border px-2.5 py-0.5 text-[11px] transition-colors"
          :class="
            activeTab === t.key
              ? 'border-indigo-500 bg-indigo-500/10 font-medium text-indigo-600 dark:text-indigo-300'
              : 'border-zinc-200 text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300'
          "
          @click="activeTab = t.key"
        >
          <span>{{ t.label }}</span>
          <span class="ml-1 font-mono tabular-nums">{{ preview.counts[t.key] }}</span>
        </button>
      </div>

      <div class="max-h-40 space-y-1.5 overflow-y-auto rounded border border-zinc-200 bg-white p-2 dark:border-white/10 dark:bg-zinc-900">
        <template v-if="activeTab === 'reusable'">
          <div v-if="preview.samples.reusable.length === 0" class="py-3 text-center text-zinc-400">暂无可复用条目</div>
          <div v-for="(it, i) in preview.samples.reusable" :key="i" class="truncate font-mono text-[11px]">
            <span class="text-zinc-500">{{ it.src }}</span> → <span>{{ it.dst }}</span>
          </div>
        </template>

        <template v-else-if="activeTab === 'added'">
          <div v-if="preview.samples.added.length === 0" class="py-3 text-center text-zinc-400">无新增原文</div>
          <div v-for="(it, i) in preview.samples.added" :key="i" class="truncate font-mono text-[11px]">
            + {{ it.src }}
          </div>
        </template>

        <template v-else-if="activeTab === 'changed'">
          <div v-if="preview.samples.changed.length === 0" class="py-3 text-center text-zinc-400">无变更原文</div>
          <div v-for="(it, i) in preview.samples.changed" :key="i" class="space-y-0.5 border-b border-zinc-100 pb-1 text-[11px] last:border-0 dark:border-white/5">
            <div class="truncate font-mono text-zinc-400">旧：{{ it.old_src }}（{{ it.similarity }}%）</div>
            <div class="truncate font-mono">新：{{ it.new_src }}</div>
            <div v-if="it.old_dst" class="truncate text-zinc-500">旧译：{{ it.old_dst }}</div>
          </div>
        </template>

        <template v-else-if="activeTab === 'obsolete'">
          <div v-if="preview.samples.obsolete.length === 0" class="py-3 text-center text-zinc-400">无失效旧句</div>
          <div v-for="(it, i) in preview.samples.obsolete" :key="i" class="truncate font-mono text-[11px] text-zinc-500">
            - {{ it.src }}
          </div>
        </template>

        <template v-else>
          <div v-if="preview.samples.conflicts.length === 0" class="py-3 text-center text-emerald-600 dark:text-emerald-400">
            未检出冲突项
          </div>
          <div
            v-for="(it, i) in preview.samples.conflicts"
            :key="i"
            class="space-y-0.5 rounded bg-amber-500/8 px-2 py-1 text-[11px]"
          >
            <div class="flex items-center gap-1 font-medium text-amber-700 dark:text-amber-300">
              <AlertTriangle class="h-3 w-3 shrink-0" />
              <span>{{ it.reason }}</span>
            </div>
            <div class="truncate font-mono text-zinc-600 dark:text-zinc-300">{{ it.src }}</div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
