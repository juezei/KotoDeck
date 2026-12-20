<script setup lang="ts">
import { ref } from 'vue'
import { FolderSync, Gamepad2, GitMerge, Loader2, PlusCircle, X } from 'lucide-vue-next'
import { getCoverUrl, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { getProjectDisplayTitle, getProjectSubtitle, openProject } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

export interface VersionMatchContext {
  pickedPath: string
  matchedProject: ProjectSummary
  reason?: string
  matchType?: string
  confidence?: number
  version?: string
  engine?: string
}

const props = defineProps<{ context: VersionMatchContext }>()
const emit = defineEmits<{ close: [] }>()

const app = useAppStore()
const toast = useToastStore()
const busyAction = ref<'attach' | 'relocate' | 'new' | ''>('')

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

async function handleChoice(choice: 'attach' | 'relocate' | 'new') {
  busyAction.value = choice
  try {
    const payload =
      choice === 'attach'
        ? { game_dir: props.context.pickedPath, attach_to_project_id: props.context.matchedProject.id }
        : choice === 'relocate'
          ? { game_dir: props.context.pickedPath, relocate_project_id: props.context.matchedProject.id }
          : { game_dir: props.context.pickedPath, force_new: true }
    const res = await openProject(payload)
    if (res.project) {
      app.upsertProject(res.project)
      const title = getProjectDisplayTitle(res.project)
      toast.success(
        choice === 'attach'
          ? `已作为新版本归入：${title}`
          : choice === 'relocate'
            ? `已更新游戏目录：${title}`
            : `已作为独立新游戏入库：${title}`
      )
    }
    emit('close')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '入库操作失败')
  } finally {
    busyAction.value = ''
  }
}
</script>

<template>
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs"
    @click.self="emit('close')"
  >
    <div class="w-full max-w-xl overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-xl dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-white/10">
        <div class="flex items-center gap-2">
          <GitMerge class="h-4 w-4 text-indigo-500" />
          <h3 class="text-sm font-semibold">检测到疑似同一作品的不同版本</h3>
        </div>
        <button type="button" class="text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200" @click="emit('close')">
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="space-y-4 p-5 text-xs">
        <div class="flex flex-wrap items-center gap-2 rounded-lg border border-indigo-500/25 bg-indigo-500/10 px-3 py-2 text-indigo-700 dark:text-indigo-300">
          <span>{{ context.reason || '识别到库中已有同一款作品' }}</span>
          <span v-if="context.confidence" class="ml-auto rounded bg-indigo-600/20 px-1.5 py-0.5 font-mono text-[11px]">
            匹配度 {{ Math.round(context.confidence * 100) }}%
          </span>
        </div>

        <!-- 已入库目标游戏可视化卡片（含封面图） -->
        <div class="space-y-1.5">
          <span class="text-[11px] font-medium text-zinc-500">库中匹配到的已有作品</span>
          <div class="flex items-center gap-3.5 rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
            <div class="h-20 w-28 shrink-0 overflow-hidden rounded-lg border border-zinc-200 bg-zinc-200 dark:border-white/10 dark:bg-zinc-800">
              <img
                v-if="(context.matchedProject.cover || context.matchedProject.has_cover) && app.canLoadCovers"
                :src="getCoverUrl(context.matchedProject.id, `${context.matchedProject.updated_at || 0}_${app.coverRev}`)"
                :alt="context.matchedProject.name"
                class="h-full w-full object-cover"
              />
              <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
                <Gamepad2 class="h-7 w-7" :stroke-width="1.5" />
              </div>
            </div>
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="truncate text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  {{ getProjectDisplayTitle(context.matchedProject) }}
                </span>
                <span class="rounded bg-zinc-200 px-1.5 py-0.5 font-mono text-[10px] dark:bg-white/10">
                  {{ context.matchedProject.engine }}
                </span>
                <span
                  v-if="(context.matchedProject.installations?.length || context.matchedProject.version_count || 1) > 1"
                  class="rounded bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] text-indigo-600 dark:text-indigo-300"
                >
                  已有 {{ context.matchedProject.installations?.length || context.matchedProject.version_count }} 个版本
                </span>
              </div>
              <p v-if="getProjectSubtitle(context.matchedProject)" class="truncate text-[11px] text-zinc-400">
                {{ getProjectSubtitle(context.matchedProject) }}
              </p>
              <p class="font-mono text-[11px] text-zinc-500">
                时长 {{ formatHours(context.matchedProject.play_seconds) }} ·
                已译 {{ getProjectTranslatedLines(context.matchedProject) || context.matchedProject.cache_size || 0 }} 句
              </p>
              <p class="truncate font-mono text-[11px] text-zinc-400" :title="context.matchedProject.game_dir">
                现有路径：{{ context.matchedProject.game_dir }}
              </p>
            </div>
          </div>
        </div>

        <!-- 本次新选入的目录 -->
        <div class="space-y-1.5">
          <span class="text-[11px] font-medium text-zinc-500">本次新选择的目录</span>
          <div class="rounded-lg border border-dashed border-zinc-300 px-3 py-2.5 dark:border-white/15">
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-mono text-xs font-medium text-zinc-800 dark:text-zinc-200">
                {{ context.pickedPath }}
              </span>
              <span v-if="context.version" class="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                检测到 v{{ context.version }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-end gap-2 border-t border-zinc-200 bg-zinc-50/60 px-5 py-3 dark:border-white/10 dark:bg-zinc-950/50">
        <button
          type="button"
          :disabled="Boolean(busyAction)"
          class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleChoice('new')"
        >
          <Loader2 v-if="busyAction === 'new'" class="h-3.5 w-3.5 animate-spin" />
          <PlusCircle v-else class="h-3.5 w-3.5" />
          <span>单独入库</span>
        </button>
        <button
          type="button"
          :disabled="Boolean(busyAction)"
          title="若旧目录已移动/删除，直接用此目录替换原路径"
          class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleChoice('relocate')"
        >
          <Loader2 v-if="busyAction === 'relocate'" class="h-3.5 w-3.5 animate-spin" />
          <FolderSync v-else class="h-3.5 w-3.5" />
          <span>替换原路径</span>
        </button>
        <button
          type="button"
          :disabled="Boolean(busyAction)"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          @click="handleChoice('attach')"
        >
          <Loader2 v-if="busyAction === 'attach'" class="h-3.5 w-3.5 animate-spin" />
          <GitMerge v-else class="h-3.5 w-3.5" />
          <span>归入同作品（共享词库）</span>
        </button>
      </div>
    </div>
  </div>
</template>
