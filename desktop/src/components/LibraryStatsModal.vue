<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { BarChart3, Clock, Flame, Gamepad2, Loader2, Trophy, X } from 'lucide-vue-next'
import { fetchLibraryAnalytics, type LibraryAnalytics } from '@/api/projects'
import { getPlayStatusMeta } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const toast = useToastStore()

const loading = ref(false)
const selectedYear = ref<number>(new Date().getFullYear())
const data = ref<LibraryAnalytics | null>(null)

async function loadAnalytics(year?: number) {
  loading.value = true
  try {
    const res = await fetchLibraryAnalytics(year ?? selectedYear.value)
    data.value = res
    selectedYear.value = res.year
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载游玩数据看板失败')
  } finally {
    loading.value = false
  }
}

function formatHours(sec: number): string {
  if (!sec || sec <= 0) return '0.0h'
  if (sec < 3600) return `${Math.max(1, Math.round(sec / 60))}m`
  return `${(sec / 3600).toFixed(1)}h`
}

// 将全年热力图按周（列）× 7天（行）组织，首周前补齐空白格
const heatmapWeeks = computed(() => {
  const days = data.value?.heatmap || []
  if (days.length === 0) return []
  const firstDow = new Date(`${days[0].date}T00:00:00`).getDay() // 0=Sun
  const padded: Array<{ date: string; seconds: number; level: number } | null> = [
    ...Array(firstDow).fill(null),
    ...days,
  ]
  const weeks: Array<Array<{ date: string; seconds: number; level: number } | null>> = []
  for (let i = 0; i < padded.length; i += 7) {
    weeks.push(padded.slice(i, i + 7))
  }
  return weeks
})

const maxRankSeconds = computed(() => {
  const top = data.value?.top_played || []
  return top.length > 0 ? Math.max(1, top[0].play_seconds) : 1
})

const engineEntries = computed(() =>
  Object.entries(data.value?.engine_counts || {}).sort((a, b) => b[1] - a[1])
)

function cellColor(lvl: number): string {
  if (lvl >= 4) return 'bg-emerald-500'
  if (lvl === 3) return 'bg-emerald-500/75'
  if (lvl === 2) return 'bg-emerald-500/45'
  if (lvl === 1) return 'bg-emerald-500/25'
  return 'bg-zinc-200/70 dark:bg-white/8'
}

function openGame(projectId: string) {
  emit('close')
  app.openWorkbench(projectId)
}

function handleKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    ev.preventDefault()
    emit('close')
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
  void loadAnalytics()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs">
    <div class="kt-surface kt-border flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border shadow-2xl">
      <header class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <BarChart3 class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">游玩时长数据看板</h3>
        </div>
        <div class="flex items-center gap-2">
          <select
            v-if="data && data.available_years.length > 0"
            v-model.number="selectedYear"
            class="kt-elevated kt-border rounded-lg border px-2.5 py-1 font-mono text-xs outline-none focus:border-[var(--accent)]"
            @change="loadAnalytics(selectedYear)"
          >
            <option v-for="y in data.available_years" :key="y" :value="y">{{ y }} 年</option>
          </select>
          <button
            type="button"
            class="rounded p-1 kt-text-muted hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            @click="emit('close')"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
      </header>

      <div v-if="loading && !data" class="flex items-center justify-center py-20 text-xs text-zinc-500">
        <Loader2 class="mr-2 h-4 w-4 animate-spin" />
        <span>汇总游戏库统计数据...</span>
      </div>

      <div v-else-if="data" class="min-h-0 flex-1 space-y-5 overflow-y-auto p-5">
        <!-- 核心指标卡 -->
        <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div class="kt-elevated kt-border rounded-xl border p-3.5">
            <div class="flex items-center gap-1.5 text-xs kt-text-sec">
              <Clock class="h-3.5 w-3.5 text-[var(--accent)]" />
              <span>累计游玩时长</span>
            </div>
            <p class="mt-1.5 font-mono text-xl font-bold">{{ formatHours(data.overview.total_play_seconds) }}</p>
            <p class="mt-0.5 text-[11px] text-zinc-400">共启动 {{ data.overview.total_launches }} 次</p>
          </div>

          <div
            class="rounded-xl border border-zinc-200 p-3.5 dark:border-white/10"
            :title="`已汉化口径：自带官中 ${data.overview.official_zh_games ?? 0} 款 + 已挂载 ${data.overview.mounted_games ?? 0} 款 + 有词库 ${data.overview.dict_translated_games ?? 0} 款`"
          >
            <div class="flex items-center gap-1.5 text-xs text-zinc-500">
              <Gamepad2 class="h-3.5 w-3.5 text-emerald-500" />
              <span>已入库 / 已汉化</span>
            </div>
            <p class="mt-1.5 font-mono text-xl font-bold">
              {{ data.overview.total_games }}
              <span class="text-sm font-normal text-zinc-400">/ {{ data.overview.translated_games }}</span>
            </p>
            <p class="mt-0.5 text-[11px] text-zinc-400">
              <template v-if="data.overview.official_zh_games !== undefined">
                官中 {{ data.overview.official_zh_games }} · 挂载 {{ data.overview.mounted_games || 0 }} · 词库 {{ data.overview.dict_translated_games || 0 }}
              </template>
              <template v-else>
                已有封面 {{ data.overview.covered_games }} 款
              </template>
            </p>
          </div>
          <div class="rounded-xl border border-zinc-200 p-3.5 dark:border-white/10">
            <div class="flex items-center gap-1.5 text-xs text-zinc-500">
              <Flame class="h-3.5 w-3.5 text-amber-500" />
              <span>{{ data.year }} 活跃天数</span>
            </div>
            <p class="mt-1.5 font-mono text-xl font-bold">{{ data.overview.active_days }} 天</p>
            <p class="mt-0.5 text-[11px] text-zinc-400">
              最长连续 {{ data.overview.longest_streak }} 天
            </p>
          </div>

          <div class="rounded-xl border border-zinc-200 p-3.5 dark:border-white/10">
            <div class="flex items-center gap-1.5 text-xs text-zinc-500">
              <Trophy class="h-3.5 w-3.5 text-rose-500" />
              <span>单日最高</span>
            </div>
            <p class="mt-1.5 font-mono text-xl font-bold">
              {{ formatHours(data.overview.peak_day_seconds) }}
            </p>
            <p class="mt-0.5 font-mono text-[11px] text-zinc-400">
              {{ data.overview.peak_day || '暂无记录' }}
            </p>
          </div>
        </div>

        <!-- 年度游玩热力图 -->
        <section class="rounded-xl border border-zinc-200 p-4 dark:border-white/10">
          <div class="mb-3 flex items-center justify-between text-xs">
            <span class="font-semibold">{{ data.year }} 年度游玩热力图</span>
            <div class="flex items-center gap-1 text-[11px] text-zinc-400">
              <span>少</span>
              <span v-for="l in [0, 1, 2, 3, 4]" :key="l" class="h-2.5 w-2.5 rounded-[2px]" :class="cellColor(l)" />
              <span>多</span>
            </div>
          </div>
          <div class="overflow-x-auto pb-1">
            <div class="inline-flex gap-[3px]">
              <div v-for="(week, wi) in heatmapWeeks" :key="wi" class="flex flex-col gap-[3px]">
                <div
                  v-for="(cell, di) in week"
                  :key="di"
                  class="h-2.5 w-2.5 rounded-[2px]"
                  :class="cell ? cellColor(cell.level) : 'bg-transparent'"
                  :title="cell ? `${cell.date}：${formatHours(cell.seconds)}` : ''"
                />
              </div>
            </div>
          </div>
        </section>

        <!-- 下半区：时长排行 + 引擎/状态分布 -->
        <div class="grid grid-cols-1 gap-4 lg:grid-cols-[1.5fr_1fr]">
          <section class="rounded-xl border border-zinc-200 p-4 dark:border-white/10">
            <h4 class="mb-3 text-xs font-semibold">游玩时长排行榜 (Top 10)</h4>
            <div v-if="data.top_played.length === 0" class="py-8 text-center text-xs text-zinc-400">
              暂无游玩记录，通过 KotoDeck 启动游戏后将自动统计时长
            </div>
            <div v-else class="space-y-2.5">
              <button
                v-for="(item, idx) in data.top_played.slice(0, 10)"
                :key="item.id"
                type="button"
                class="block w-full rounded-lg p-1.5 text-left hover:bg-zinc-100/80 dark:hover:bg-white/5"
                @click="openGame(item.id)"
              >
                <div class="flex items-center justify-between gap-2 text-xs">
                  <div class="flex min-w-0 items-center gap-2">
                    <span class="w-5 shrink-0 font-mono text-[11px] text-zinc-400">#{{ idx + 1 }}</span>
                    <span class="truncate font-medium">{{ item.title }}</span>
                    <span
                      class="shrink-0 rounded px-1.5 py-0.5 text-[10px]"
                      :class="getPlayStatusMeta(item.play_status).badgeClass"
                    >
                      {{ getPlayStatusMeta(item.play_status).label }}
                    </span>
                  </div>
                  <span class="shrink-0 font-mono text-xs text-[var(--accent)]">
                    {{ formatHours(item.play_seconds) }}
                  </span>
                </div>
                <div class="kt-elevated mt-1 h-1.5 w-full overflow-hidden rounded-full">
                  <div
                    class="h-full rounded-full bg-[var(--accent)]"
                    :style="{ width: `${Math.max(4, Math.round((item.play_seconds / maxRankSeconds) * 100))}%` }"
                  />
                </div>
              </button>
            </div>
          </section>

          <section class="kt-elevated kt-border space-y-4 rounded-xl border p-4">
            <div>
              <h4 class="mb-2.5 text-xs font-semibold">游玩状态分布</h4>
              <div class="grid grid-cols-2 gap-2 text-xs">
                <div
                  v-for="k in ['unplayed', 'playing', 'completed', 'dropped']"
                  :key="k"
                  class="kt-surface kt-border flex items-center justify-between rounded-lg border px-2.5 py-1.5"
                >
                  <span class="text-zinc-500">{{ getPlayStatusMeta(k).label }}</span>
                  <span class="font-mono font-semibold">{{ data.status_counts[k] || 0 }}</span>
                </div>
              </div>
            </div>

            <div class="border-t border-zinc-200 pt-3 dark:border-white/10">
              <h4 class="mb-2.5 text-xs font-semibold">引擎分布</h4>
              <div class="space-y-1.5 text-xs">
                <div v-for="[eng, cnt] in engineEntries" :key="eng" class="flex items-center justify-between">
                  <span class="font-mono text-zinc-500">{{ eng }}</span>
                  <span class="font-mono font-semibold">{{ cnt }} 款</span>
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>
