<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, FolderSearch, Loader2, X } from 'lucide-vue-next'
import { browsePath, formatProjectIdentity, getEngineCapabilities, scanGamesRoot, type ScannedGameItem } from '@/api/projects'
import {
  batchOpenProjects,
  type BatchOpenItem,
  type PendingMergeConfirmation,
} from '@/api/libraryOrg'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import InstallationCandidates from './InstallationCandidates.vue'

const emit = defineEmits<{ close: []; openTrash: [id: string] }>()

function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))

const app = useAppStore()
const toast = useToastStore()

const rootDir = ref('')
const scanning = ref(false)
const importing = ref(false)
const scanError = ref('')
const scanWarning = ref('')
const foundGames = ref<ScannedGameItem[]>([])
const selectedDirs = ref<Set<string>>(new Set())
const autoGroupVersions = ref(true)
const bingCoverFallback = ref(true)

// 空字符串表示单独入库。编号多义时必须逐项选择，不能默认创建重复项目。
const pendingQueue = ref<PendingMergeConfirmation[]>([])
const pendingChoices = ref<Record<string, string | undefined>>({})
const hasUndecided = computed(() => pendingQueue.value.some(p => pendingChoices.value[p.game_dir] === undefined))
const accumulatedTouchedIds = ref<string[]>([])

const selectableCount = computed(() => selectedDirs.value.size)

function reportTrashMatches(res: Awaited<ReturnType<typeof batchOpenProjects>>) {
  const exact = res.errors.find((item) => item.trashed_project_id)?.trashed_project_id
  const similar = res.trash_hints?.find((item) => item.trash_match === 'similar')?.trash_projects?.[0]?.id
  const id = exact || similar
  if (id) toast.info(exact ? '部分安装已在回收站，可恢复原记录。' : '回收站有名称相似的项目，请核对。', {
    durationMs: 9000, action: { label: '打开回收站', onClick: () => emit('openTrash', id) },
  })
}

function isAlreadyInstalled(g: ScannedGameItem): boolean {
  if (g.status === 'installed') return true
  if (g.status === 'upgrade_candidate' || g.status === 'new') return false
  return Boolean(g.matched)
}

async function pickFolder() {
  try {
    const res = await browsePath('folder')
    if (res.path) {
      rootDir.value = res.path
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '打开目录选择框失败')
  }
}

async function runScan() {
  if (!rootDir.value.trim()) {
    toast.info('请先选择或输入游戏存放根目录')
    return
  }
  scanning.value = true
  scanError.value = ''
  scanWarning.value = ''
  pendingQueue.value = []
  pendingChoices.value = {}
  accumulatedTouchedIds.value = []
  try {
    const res = await scanGamesRoot(rootDir.value.trim(), 5)
    foundGames.value = res.games || []
    scanWarning.value = res.warning || ''
    const next = new Set<string>()
    for (const g of foundGames.value) {
      if (!isAlreadyInstalled(g) && g.status !== 'trashed') next.add(g.game_dir)
    }
    selectedDirs.value = next
    if (!scanWarning.value && foundGames.value.length === 0) {
      toast.info('未在该目录下扫描到受支持的游戏')
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '扫盘失败，请检查目录权限或查看日志'
    scanError.value = msg
    foundGames.value = []
    selectedDirs.value = new Set()
    toast.error(msg)
  } finally {
    scanning.value = false
  }
}

function toggleSelect(dir: string) {
  const next = new Set(selectedDirs.value)
  if (next.has(dir)) next.delete(dir)
  else next.add(dir)
  selectedDirs.value = next
}

function mergeTouchedIds(ids?: string[], projects?: Array<{ id: string }>) {
  const seen = new Set(accumulatedTouchedIds.value)
  for (const id of ids ?? (projects || []).map((p) => p.id)) {
    if (id) seen.add(id)
  }
  accumulatedTouchedIds.value = [...seen]
}

async function finalizeAndClose(msg: string) {
  toast.success(msg)
  app.setBatchImporting(false)
  if (bingCoverFallback.value) {
    await app.refreshProjects({ bingFallbackIds: [...accumulatedTouchedIds.value], preserveOrder: true })
  } else {
    await app.refreshProjects({
      bingFallbackIds: [],
      disableBingIds: [...accumulatedTouchedIds.value],
      preserveOrder: true,
    })
  }
  emit('close')
}

async function importSelected() {
  if (selectedDirs.value.size === 0) return
  importing.value = true
  app.setBatchImporting(true)
  try {
    const items: BatchOpenItem[] = []
    for (const dir of selectedDirs.value) {
      const item = foundGames.value.find((g) => g.game_dir === dir)
      // 扫盘后项目归属可能变化；仅人工确认后才发送 attach_to_project_id。
      items.push({ game_dir: dir, engine: item?.engine, force_new: !autoGroupVersions.value })
    }
    const res = await batchOpenProjects({
      items,
      auto_group_versions: autoGroupVersions.value,
    })
    reportTrashMatches(res)
    if (Array.isArray(res.projects)) {
      app.setProjects(res.projects)
    }
    mergeTouchedIds(res.touched_ids, res.projects)

    const pending = res.pending_confirmations || []
    if (pending.length > 0) {
      pendingQueue.value = pending
      pendingChoices.value = {}
      for (const p of pending) {
        if (!p.candidate_projects?.length) pendingChoices.value[p.game_dir] = ''
      }
      app.setBatchImporting(false)
      toast.info(
        `已处理高置信项（新入库 ${res.imported || 0}、归并 ${res.merged || 0}），另有 ${pending.length} 项低置信疑似归并需人工确认`
      )
      return
    }

    const newCount = res.imported || 0
    const mergedCount = res.merged || 0
    const skippedCount = (res.skipped || 0) + (res.failed || 0)
    const failSuffix = skippedCount > 0 ? `（${skippedCount} 项跳过）` : ''
    const summary =
      mergedCount > 0
        ? `已入库 ${newCount} 款新游戏，归并 ${mergedCount} 个同作品版本${failSuffix}，正在后台分批补全中文名与封面...`
        : `已成功入库 ${newCount} 款游戏${failSuffix}，正在后台分批补全中文名与封面...`
    await finalizeAndClose(summary)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '批量入库失败')
  } finally {
    app.setBatchImporting(false)
    importing.value = false
  }
}

async function applyPendingConfirmations() {
  if (pendingQueue.value.length === 0 || hasUndecided.value || importing.value) return
  importing.value = true
  app.setBatchImporting(true)
  try {
    const items: BatchOpenItem[] = pendingQueue.value.map((p) => {
      const choice = pendingChoices.value[p.game_dir]
      if (choice) {
        return {
          game_dir: p.game_dir,
          engine: p.engine,
          attach_to_project_id: choice,
          candidate_revision: p.candidate_projects?.find(row => row.id === choice)?.candidate_revision,
        }
      }
      return {
        game_dir: p.game_dir,
        engine: p.engine,
        force_new: true,
      }
    })
    const res = await batchOpenProjects({
      items,
      auto_group_versions: true,
    })
    reportTrashMatches(res)
    if (Array.isArray(res.projects)) {
      app.setProjects(res.projects)
    }
    mergeTouchedIds(res.touched_ids, res.projects)
    if (res.failed) {
      const errors = new Map(res.errors.map(item => [item.game_dir, item.error]))
      pendingQueue.value = pendingQueue.value.filter(p => errors.has(p.game_dir))
      toast.error(res.errors[0]?.error || '部分目录入库失败，请重新扫描')
      return
    }
    pendingQueue.value = []
    pendingChoices.value = {}
    const msg = `待确认项处理完成：单独入库 ${res.imported || 0} 款，归并 ${res.merged || 0} 个版本，正在后台补全中文名与封面...`
    await finalizeAndClose(msg)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '处理待确认项失败')
  } finally {
    app.setBatchImporting(false)
    importing.value = false
  }
}
</script>

<template>
  <div
    class="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
    @click.self="emit('close')"
  >
    <div class="kt-surface kt-border flex max-h-[80vh] w-full max-w-2xl flex-col rounded-xl border shadow-lg">
      <div class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <AlertTriangle v-if="pendingQueue.length > 0" class="h-4 w-4 text-[var(--amber)]" />
          <FolderSearch v-else class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">
            {{ pendingQueue.length > 0 ? `待确认归并队列 (${pendingQueue.length})` : '批量扫盘入库' }}
          </h3>
        </div>
        <button
          type="button"
          class="kt-text-muted hover:text-[var(--text-primary)]"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <!-- 视图 A：低置信/不同名待确认归并队列 -->
      <div v-if="pendingQueue.length > 0" class="space-y-3 overflow-y-auto p-5">
        <div class="rounded-lg border border-[var(--amber)]/35 bg-[var(--amber)]/10 px-3.5 py-2.5 text-xs text-[var(--amber)]">
          归入已有作品会共享词库。请核对社团、编号和路径，编号归属有冲突时需逐项选择。
        </div>
        <div class="kt-border divide-y divide-[var(--border-subtle)] rounded-lg border">
          <div v-for="item in pendingQueue" :key="item.game_dir" class="space-y-2 px-3.5 py-3 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="truncate text-sm font-medium">{{ item.name }}</span>
                  <span class="kt-elevated kt-text-sec rounded px-1.5 py-0.5 font-mono text-[11px]">
                    {{ item.engine }}
                  </span>
                  <span v-if="!item.candidate_projects?.length" class="rounded bg-[var(--amber)]/15 px-1.5 py-0.5 font-mono text-[11px] text-[var(--amber)]">
                    标题相似度 {{ Math.round((item.title_similarity || 0) * 100) }}%
                  </span>
                </div>
                <p class="kt-text-muted mt-0.5 truncate font-mono text-[11px]" :title="item.game_dir">
                  {{ item.game_dir }}
                </p>
                <p v-if="item.matched_project_id" class="kt-text-sec mt-1 truncate">
                  疑似关联：{{ item.matched_project_name || item.matched_project_id }}
                </p>
                <p v-if="item.matched_project" class="kt-text-sec truncate" :title="formatProjectIdentity(item.matched_project)">
                  {{ formatProjectIdentity(item.matched_project) }}
                </p>
                <p v-if="item.reason" class="kt-text-sec mt-1 break-all">{{ item.reason }}</p>
              </div>
              <div class="flex shrink-0 items-center gap-1.5">
                <button
                  type="button"
                  class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors"
                  :class="
                    pendingChoices[item.game_dir] === ''
                      ? 'border-[var(--accent)] bg-[var(--accent)]/15 text-[var(--accent)]'
                      : 'kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
                  "
                  :disabled="importing"
                  @click="pendingChoices[item.game_dir] = ''"
                >
                  {{ item.candidate_projects?.length ? '单独入库' : '单独入库（推荐）' }}
                </button>
                <button
                  v-if="item.matched_project_id"
                  type="button"
                  :disabled="importing"
                  class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors"
                  :class="
                    pendingChoices[item.game_dir] === item.matched_project_id
                      ? 'border-[var(--amber)] bg-[var(--amber)]/15 text-[var(--amber)]'
                      : 'kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
                  "
                  @click="pendingChoices[item.game_dir] = item.matched_project_id"
                >
                  归入该作品
                </button>
              </div>
            </div>
            <InstallationCandidates
              v-if="item.candidate_projects?.length"
              v-model="pendingChoices[item.game_dir]"
              :candidates="item.candidate_projects"
              :disabled="importing"
            />
          </div>
        </div>
      </div>

      <!-- 视图 B：扫盘目录列表 -->
      <div v-else class="space-y-4 overflow-y-auto p-5">
        <div class="flex gap-2">
          <input
            v-model="rootDir"
            type="text"
            placeholder="输入或选择存放游戏的根目录，例如 D:\Games"
            class="kt-border min-w-0 flex-1 rounded-lg border bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-[var(--accent)]"
          />
          <button
            type="button"
            class="kt-border rounded-lg border px-3 py-1.5 text-sm hover:bg-[var(--bg-hover)]"
            @click="pickFolder"
          >
            浏览目录
          </button>
          <button
            type="button"
            :disabled="scanning"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium disabled:opacity-50"
            @click="runScan"
          >
            <Loader2 v-if="scanning" class="h-4 w-4 animate-spin" />
            <span>{{ scanning ? '扫描中' : '开始扫描' }}</span>
          </button>
        </div>

        <div
          v-if="scanError"
          role="alert"
          class="flex items-start gap-2 rounded-lg border border-[var(--rose)]/35 bg-[var(--rose)]/10 px-3.5 py-2.5 text-xs text-[var(--rose)]"
        >
          <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
          <div class="min-w-0 flex-1 break-words">
            <span class="font-medium">扫盘失败：</span>{{ scanError }}
          </div>
        </div>

        <p v-if="scanWarning" role="status" class="break-all text-xs text-[var(--amber)]">
          {{ scanWarning }}
        </p>
        <div v-if="foundGames.length > 0" class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="kt-text-sec text-xs">
              共发现 {{ foundGames.length }} 款游戏，已勾选 {{ selectableCount }} 款待入库：
            </p>
            <div class="flex flex-wrap items-center gap-4">
              <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1.5 text-xs">
                <input
                  v-model="autoGroupVersions"
                  type="checkbox"
                  class="kt-border h-3.5 w-3.5 rounded accent-[var(--accent)]"
                />
                <span>自动归并同作品的不同版本（共享词库）</span>
              </label>
              <label class="kt-text-sec inline-flex cursor-pointer items-center gap-1.5 text-xs">
                <input
                  v-model="bingCoverFallback"
                  type="checkbox"
                  class="kt-border h-3.5 w-3.5 rounded accent-[var(--accent)]"
                />
                <span>权威库未命中时用 Bing 搜图兜底封面</span>
              </label>
            </div>
          </div>
          <div class="kt-border divide-y divide-[var(--border-subtle)] rounded-lg border">
            <label
              v-for="g in foundGames"
              :key="g.game_dir"
              class="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-[var(--bg-hover)]"
            >
              <input
                type="checkbox"
                :checked="selectedDirs.has(g.game_dir)"
                :disabled="g.status === 'trashed'"
                class="kt-border h-4 w-4 rounded accent-[var(--accent)]"
                @change="toggleSelect(g.game_dir)"
              />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="truncate font-medium">{{ g.name }}</span>
                  <span class="kt-elevated kt-text-sec rounded px-1.5 py-0.5 font-mono text-[11px]">
                    {{ g.engine_display || g.engine }}
                  </span>
                  <span
                    v-if="!getEngineCapabilities(g.engine).canMount"
                    class="kt-elevated kt-text-sec rounded px-1.5 py-0.5 text-[11px]"
                    :title="getEngineCapabilities(g.engine).tierTitle"
                  >
                    {{ getEngineCapabilities(g.engine).tierLabel }}
                  </span>
                  <span
                    v-if="g.status === 'trashed'"
                    class="rounded bg-[var(--amber)]/15 px-1.5 py-0.5 text-[11px] text-[var(--amber)]"
                  >
                    已在回收站，可恢复
                  </span>
                  <span
                    v-else-if="isAlreadyInstalled(g)"
                    class="rounded bg-[var(--emerald)]/15 px-1.5 py-0.5 text-[11px] text-[var(--emerald)]"
                  >
                    已入库
                  </span>
                  <span
                    v-else-if="g.status === 'upgrade_candidate' && g.needs_confirm"
                    class="truncate rounded bg-[var(--amber)]/15 px-1.5 py-0.5 text-[11px] text-[var(--amber)]"
                    :title="g.reason"
                  >
                    疑似关联（需确认）→ {{ g.matched_project_name || g.matched_project_id || g.reason }}
                  </span>
                  <span
                    v-else-if="g.status === 'upgrade_candidate'"
                    class="rounded bg-[var(--accent)]/15 px-1.5 py-0.5 text-[11px] text-[var(--accent)]"
                  >
                    同作品新版本 → {{ g.matched_project_name || g.matched_project_id }}
                  </span>
                </div>
                <p class="kt-text-muted truncate font-mono text-xs">{{ g.game_dir }}</p>
                <p v-if="g.trash_match === 'similar'" class="text-xs text-[var(--amber)]">回收站有相似项目，请核对。</p>
              </div>
              <button
                v-if="g.status === 'trashed' || g.trash_match === 'similar'"
                type="button"
                class="kt-border shrink-0 rounded-lg border px-2 py-1 text-xs hover:bg-[var(--bg-hover)]"
                @click.prevent="emit('openTrash', g.trash_projects?.[0]?.id || g.matched_project_id || '')"
              >
                查看回收记录
              </button>
            </label>
          </div>
        </div>
      </div>

      <div class="kt-border flex items-center justify-end gap-2 border-t px-5 py-3">
        <button
          type="button"
          class="kt-border rounded-lg border px-3.5 py-1.5 text-sm hover:bg-[var(--bg-hover)]"
          @click="emit('close')"
        >
          {{ pendingQueue.length > 0 ? '暂不处理待确认项' : '关闭' }}
        </button>
        <button
          v-if="pendingQueue.length > 0"
          type="button"
          :disabled="importing || hasUndecided"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-medium disabled:opacity-50"
          @click="applyPendingConfirmations"
        >
          <Loader2 v-if="importing" class="h-4 w-4 animate-spin" />
          <span>确认并完成入库 ({{ pendingQueue.length }})</span>
        </button>
        <button
          v-else
          type="button"
          :disabled="importing || selectableCount === 0"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-medium disabled:opacity-50"
          @click="importSelected"
        >
          <Loader2 v-if="importing" class="h-4 w-4 animate-spin" />
          <span>入库选中 ({{ selectableCount }})</span>
        </button>
      </div>
    </div>
  </div>
</template>
