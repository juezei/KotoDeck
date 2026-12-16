<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Globe, Loader2, Play, Square, X } from 'lucide-vue-next'
import { cancelTask, getTaskPercent, startBatchScrape, type TaskItem } from '@/api/projects'
import { subscribeTaskStream } from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const toast = useToastStore()

const onlyMissing = ref(true)
const applyCover = ref(true)
const selectedSources = ref<string[]>(['local', 'dlsite', 'bangumi', 'vndb'])

const running = ref(false)
const taskId = ref('')
const taskState = ref<TaskItem | null>(null)
let unsub: (() => void) | null = null

const sourceOptions = [
  { key: 'local', label: '本地名称库' },
  { key: 'dlsite', label: 'DLsite (RJ号)' },
  { key: 'bangumi', label: 'Bangumi (中文译名)' },
  { key: 'vndb', label: 'VNDB' },
]

const missingCount = computed(() =>
  app.projects.filter((p) => !(p.title_zh || '').trim() || !p.has_cover).length
)

const progressObj = computed(() => (taskState.value?.progress || {}) as Record<string, unknown>)

function toggleSource(key: string) {
  if (selectedSources.value.includes(key)) {
    if (selectedSources.value.length > 1) {
      selectedSources.value = selectedSources.value.filter((x) => x !== key)
    }
  } else {
    selectedSources.value = [...selectedSources.value, key]
  }
}

async function handleStart() {
  running.value = true
  taskState.value = null
  try {
    const res = await startBatchScrape({
      only_missing: onlyMissing.value,
      apply_cover: applyCover.value,
      sources: selectedSources.value,
    })
    taskId.value = res.task_id
    unsub?.()
    unsub = subscribeTaskStream(
      res.task_id,
      (t) => {
        taskState.value = t
      },
      async (finalTask) => {
        taskState.value = finalTask
        running.value = false
        await app.refreshProjects()
        app.bumpCoverRev()
        if (finalTask.status === 'done') {
          const r = (finalTask.result || {}) as Record<string, number>
          toast.success(`批量刮削完成：更新 ${r.updated || 0} 款，跳过 ${r.skipped || 0} 款，失败 ${r.failed || 0} 款`)
        } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
          toast.info('已取消批量刮削')
        } else {
          toast.error(finalTask.error || '批量刮削失败')
        }
      }
    )
  } catch (err) {
    running.value = false
    toast.error(err instanceof Error ? err.message : '启动批量刮削失败')
  }
}

async function handleCancel() {
  if (!taskId.value) return
  try {
    await cancelTask(taskId.value)
  } catch {
    // ignore
  }
}

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
    <div class="flex w-full max-w-lg flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white dark:border-white/10 dark:bg-zinc-900">
      <header class="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex items-center gap-2">
          <Globe class="h-4 w-4 text-indigo-500" />
          <h3 class="text-sm font-semibold">一键批量刮削元数据与封面</h3>
        </div>
        <button
          type="button"
          class="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5 dark:hover:text-zinc-200"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </header>

      <div class="space-y-4 p-5 text-xs">
        <p class="leading-relaxed text-zinc-500 dark:text-zinc-400">
          当前游戏库共 <strong class="font-mono text-zinc-800 dark:text-zinc-200">{{ app.projects.length }}</strong> 款游戏，
          其中 <strong class="font-mono text-indigo-600 dark:text-indigo-400">{{ missingCount }}</strong> 款缺少中文译名或封面。
          批量刮削只会补全缺失字段，绝不覆盖你已手动填写的译名或已有封面。
        </p>

        <div class="space-y-2 rounded-lg border border-zinc-200 p-3 dark:border-white/10">
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="onlyMissing" type="checkbox" :disabled="running" class="accent-indigo-600" />
            <span>仅处理缺少中文译名或封面的游戏（推荐）</span>
          </label>
          <label class="flex cursor-pointer items-center gap-2">
            <input v-model="applyCover" type="checkbox" :disabled="running" class="accent-indigo-600" />
            <span>自动下载缺失的高清封面图</span>
          </label>
        </div>

        <div class="space-y-1.5">
          <span class="text-zinc-500">启用数据源</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="s in sourceOptions"
              :key="s.key"
              type="button"
              :disabled="running"
              class="rounded-md border px-2.5 py-1 text-[11px] transition-colors disabled:opacity-60"
              :class="
                selectedSources.includes(s.key)
                  ? 'border-indigo-500/40 bg-indigo-500/12 text-indigo-600 dark:text-indigo-300'
                  : 'border-zinc-200 text-zinc-400 dark:border-white/10'
              "
              @click="toggleSource(s.key)"
            >
              {{ s.label }}
            </button>
          </div>
        </div>

        <!-- 实时进度 -->
        <div v-if="taskState" class="space-y-2 rounded-lg border border-indigo-500/30 bg-indigo-500/8 p-3">
          <div class="flex items-center justify-between font-mono text-[11px]">
            <span class="truncate text-indigo-700 dark:text-indigo-300">
              {{
                running
                  ? `正在刮削：${String(progressObj.current_name || '准备中...')}`
                  : taskState.status === 'done'
                    ? '批量刮削已完成'
                    : `任务状态：${taskState.status}`
              }}
            </span>
            <span class="shrink-0 font-semibold">{{ getTaskPercent(taskState) }}%</span>
          </div>
          <div class="h-1.5 w-full overflow-hidden rounded-full bg-indigo-500/20">
            <div
              class="h-full rounded-full bg-indigo-500 transition-all"
              :style="{ width: `${getTaskPercent(taskState)}%` }"
            />
          </div>
          <p class="font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
            进度 {{ Number(progressObj.done || 0) }} / {{ Number(progressObj.total || 0) }} ·
            更新 {{ Number(progressObj.updated || 0) }} ·
            跳过 {{ Number(progressObj.skipped || 0) }} ·
            失败 {{ Number(progressObj.failed || 0) }}
          </p>
        </div>
      </div>

      <footer class="flex items-center justify-end gap-2 border-t border-zinc-200 px-5 py-3 dark:border-white/10">
        <button
          v-if="running"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-medium text-rose-500 hover:bg-rose-500/10"
          @click="handleCancel"
        >
          <Square class="h-3.5 w-3.5" />
          <span>停止任务</span>
        </button>
        <button
          v-else
          type="button"
          class="rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="emit('close')"
        >
          关闭
        </button>
        <button
          type="button"
          :disabled="running || app.projects.length === 0"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="handleStart"
        >
          <Loader2 v-if="running" class="h-3.5 w-3.5 animate-spin" />
          <Play v-else class="h-3.5 w-3.5" />
          <span>{{ running ? '刮削中...' : '开始批量刮削' }}</span>
        </button>
      </footer>
    </div>
  </div>
</template>
