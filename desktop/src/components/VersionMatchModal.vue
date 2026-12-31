<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { FolderSync, Gamepad2, GitMerge, Loader2, PlusCircle, X } from 'lucide-vue-next'
import { getCoverUrl, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { formatProjectIdentity, getProjectDisplayTitle, getProjectSubtitle, openProject } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import InstallationCandidates from './InstallationCandidates.vue'

const app = useAppStore()
const toast = useToastStore()

export interface VersionMatchContext {
  pickedPath: string
  matchedProject?: ProjectSummary | null
  candidates?: ProjectSummary[]
  reason?: string
  matchType?: string
  confidence?: number
  version?: string
  engine?: string
}

const props = defineProps<{ context: VersionMatchContext }>()
const emit = defineEmits<{ close: [] }>()
const selectedId = ref<string>()
const targetId = computed(() => props.context.candidates?.length ? selectedId.value : props.context.matchedProject?.id)

function onEscKey(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault()
    emit('close')
  }
}
onMounted(() => window.addEventListener('keydown', onEscKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onEscKey))
const busyAction = ref<'attach' | 'relocate' | 'new' | ''>('')

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

async function handleChoice(choice: 'attach' | 'relocate' | 'new') {
  if (busyAction.value || (choice !== 'new' && !targetId.value)) return
  busyAction.value = choice
  try {
    const payload =
      choice === 'attach'
        ? { game_dir: props.context.pickedPath, attach_to_project_id: targetId.value }
        : choice === 'relocate'
          ? { game_dir: props.context.pickedPath, relocate_project_id: targetId.value }
          : { game_dir: props.context.pickedPath, force_new: true }
    const candidate = props.context.candidates?.find(row => row.id === targetId.value)
    const res = await openProject({ ...payload, candidate_revision: choice === 'new' ? undefined : candidate?.candidate_revision })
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
    <div class="kt-surface kt-border max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-xl border shadow-2xl">
      <div class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <GitMerge class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">确认安装目录归属</h3>
        </div>
        <button type="button" class="kt-text-muted hover:text-[var(--text-primary)]" @click="emit('close')">
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="space-y-4 p-5 text-xs">
        <div class="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--accent)]/25 bg-[var(--accent)]/10 px-3 py-2 text-[var(--accent)]">
          <span>{{ context.reason || '识别到库中已有同一款作品' }}</span>
          <span v-if="context.confidence" class="ml-auto rounded bg-[var(--accent)]/20 px-1.5 py-0.5 font-mono text-[11px]">
            匹配度 {{ Math.round(context.confidence * 100) }}%
          </span>
        </div>

        <InstallationCandidates
          v-if="context.candidates?.length"
          v-model="selectedId"
          :candidates="context.candidates"
          :disabled="Boolean(busyAction)"
        />
        <div v-else-if="context.matchedProject" class="space-y-1.5">
          <span class="text-[11px] font-medium text-zinc-500">库中匹配到的已有作品</span>
          <div class="kt-elevated kt-border flex items-center gap-3.5 rounded-xl border p-3">
            <div class="kt-surface kt-border h-20 w-28 shrink-0 overflow-hidden rounded-lg border">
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
                <span class="truncate text-sm font-semibold">
                  {{ getProjectDisplayTitle(context.matchedProject) }}
                </span>
                <span class="kt-surface kt-border rounded border px-1.5 py-0.5 font-mono text-[10px]">
                  {{ context.matchedProject.engine }}
                </span>
                <span
                  v-if="(context.matchedProject.installations?.length || context.matchedProject.version_count || 1) > 1"
                  class="rounded bg-[var(--accent)]/15 px-1.5 py-0.5 font-mono text-[10px] text-[var(--accent)]"
                >
                  已有 {{ context.matchedProject.installations?.length || context.matchedProject.version_count }} 个版本
                </span>
              </div>
              <p v-if="getProjectSubtitle(context.matchedProject)" class="truncate text-[11px] text-zinc-400">
                {{ getProjectSubtitle(context.matchedProject) }}
              </p>
              <p class="kt-text-sec truncate text-[11px]" :title="formatProjectIdentity(context.matchedProject)">
                {{ formatProjectIdentity(context.matchedProject) }}
              </p>
              <p class="font-mono text-[11px] text-zinc-500">
                时长 {{ formatHours(context.matchedProject.play_seconds) }} ·
                已译 {{ getProjectTranslatedLines(context.matchedProject) }} 句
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
          <div class="kt-border-strong rounded-lg border border-dashed px-3 py-2.5">
            <div class="flex flex-wrap items-center gap-2">
              <span class="truncate font-mono text-xs font-medium" :title="context.pickedPath">
                {{ context.pickedPath }}
              </span>
              <span v-if="context.version" class="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                检测到 v{{ context.version }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div class="kt-bar kt-border flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <button
          type="button"
          :disabled="Boolean(busyAction)"
          class="kt-border inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleChoice('new')"
        >
          <Loader2 v-if="busyAction === 'new'" class="h-3.5 w-3.5 animate-spin" />
          <PlusCircle v-else class="h-3.5 w-3.5" />
          <span>单独入库</span>
        </button>
        <button
          type="button"
          :disabled="Boolean(busyAction) || !targetId"
          title="若旧目录已移动/删除，直接用此目录替换原路径"
          class="kt-border inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs kt-text-sec hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleChoice('relocate')"
        >
          <Loader2 v-if="busyAction === 'relocate'" class="h-3.5 w-3.5 animate-spin" />
          <FolderSync v-else class="h-3.5 w-3.5" />
          <span>替换原路径</span>
        </button>
        <button
          type="button"
          :disabled="Boolean(busyAction) || !targetId"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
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
