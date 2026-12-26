<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import {
  AlertTriangle,
  CheckCircle2,
  FileArchive,
  Loader2,
  MinusCircle,
  RefreshCw,
  ShieldAlert,
  Stethoscope,
  Wrench,
  X,
} from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  exportProjectDiagnostics,
  fetchProjectHealth,
  repairProjectHealth,
  type HealthCheckItem,
  type ProjectHealthReport,
} from '@/api/health'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{
  close: []
  navigate: [target: 'info' | 'saves' | 'settings' | 'workbench']
}>()

function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))

const app = useAppStore()
const toast = useToastStore()

const loading = ref(false)
const report = ref<ProjectHealthReport | null>(null)
const busyAction = ref<string | null>(null)
const lastExportPath = ref('')

const BACKEND_REPAIR_ACTIONS = new Set([
  'normalize_game_dir',
  'redetect_exe',
  'sync_versions',
  'remount',
  'clean_residue',
  'enable_auto_font',
  'backup_now',
])

async function loadHealth() {
  loading.value = true
  try {
    const res = await fetchProjectHealth(props.project.id)
    report.value = res.health
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '执行健康检查失败')
  } finally {
    loading.value = false
  }
}

async function handleRepair(item: HealthCheckItem) {
  const act = item.repair_action
  if (!act) return
  if (act === 'open_migrate' || act === 'open_info') {
    emit('navigate', 'info')
    return
  }
  if (act === 'open_saves') {
    emit('navigate', 'saves')
    return
  }
  if (act === 'open_settings') {
    emit('navigate', 'settings')
    return
  }
  if (act === 'open_workbench') {
    emit('navigate', 'workbench')
    return
  }
  if (!BACKEND_REPAIR_ACTIONS.has(act)) return

  busyAction.value = act
  try {
    const res = await repairProjectHealth(props.project.id, act)
    report.value = res.health
    if (res.project) app.upsertProject(res.project)
    toast.success(res.result.message || '修复完成')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '自动修复失败')
  } finally {
    busyAction.value = null
  }
}

async function handleExportDiagnostics() {
  busyAction.value = 'export'
  try {
    const res = await exportProjectDiagnostics(props.project.id)
    lastExportPath.value = res.result.zip_path
    toast.success(`已导出脱敏诊断报告：${res.result.zip_path}`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导出诊断报告失败')
  } finally {
    busyAction.value = null
  }
}

onMounted(() => {
  void loadHealth()
})
</script>

<template>
  <div
    class="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
    @click.self="emit('close')"
  >
    <div class="kt-surface kt-border flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl border shadow-2xl">
      <div class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <div class="flex items-center gap-2">
          <Stethoscope class="h-4 w-4 text-[var(--accent)]" />
          <h3 class="text-sm font-semibold">游戏健康检查与修复</h3>
          <span
            v-if="report"
            class="rounded-full px-2 py-0.5 font-mono text-[11px] font-medium"
            :class="
              report.overall === 'ok'
                ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                : report.overall === 'warn'
                  ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
                  : 'bg-rose-500/15 text-rose-700 dark:text-rose-300'
            "
          >
            <template v-if="report.counts.na">通过 {{ report.counts.ok }} / {{ report.applicable ?? (report.checks.length - report.counts.na) }} 项</template>
            <template v-else>健康分 {{ report.score }}</template>
          </span>
        </div>
        <button
          type="button"
          class="kt-text-muted hover:text-[var(--text-primary)]"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="space-y-3 overflow-y-auto p-5 text-xs">
        <div v-if="loading && !report" class="flex items-center justify-center py-12 text-zinc-500">
          <Loader2 class="mr-2 h-4 w-4 animate-spin" />
          <span>正在检查主程序、版本、挂载依赖、残留、字体与备份...</span>
        </div>

        <template v-else-if="report">
          <div class="kt-elevated kt-border flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3.5 py-2.5">
            <div class="flex flex-wrap items-center gap-3 font-mono text-[11px]">
              <span class="text-emerald-600 dark:text-emerald-400">正常 {{ report.counts.ok }}</span>
              <span class="text-amber-600 dark:text-amber-400">需关注 {{ report.counts.warn }}</span>
              <span class="text-rose-600 dark:text-rose-400">异常 {{ report.counts.error }}</span>
              <span v-if="(report.counts.na || 0) > 0" class="kt-text-muted">不适用 {{ report.counts.na }}</span>
            </div>
            <span class="text-[11px] text-zinc-400">引擎：{{ report.engine }}</span>
          </div>

          <p v-if="report.applicable != null" class="kt-text-muted">
            适用 {{ report.applicable }} 项 · 健康分 {{ report.score }}（正常计满分，需关注计半分，异常计零分）
          </p>
          <div class="space-y-2.5">
            <div
              v-for="item in report.checks"
              :key="item.key"
              class="flex flex-wrap items-start justify-between gap-3 rounded-lg border p-3"
              :class="
                item.status === 'error'
                  ? 'border-rose-500/35 bg-rose-500/5'
                  : item.status === 'warn'
                    ? 'border-amber-500/35 bg-amber-500/5'
                    : item.status === 'na'
                      ? 'kt-elevated kt-border opacity-85'
                      : 'kt-surface kt-border'
              "
            >
              <div class="min-w-0 flex-1 space-y-1">
                <div class="flex items-center gap-2">
                  <CheckCircle2 v-if="item.status === 'ok'" class="h-4 w-4 shrink-0 text-emerald-500" />
                  <AlertTriangle v-else-if="item.status === 'warn'" class="h-4 w-4 shrink-0 text-amber-500" />
                  <MinusCircle v-else-if="item.status === 'na'" class="kt-text-muted h-4 w-4 shrink-0" />
                  <ShieldAlert v-else class="h-4 w-4 shrink-0 text-rose-500" />
                  <span class="font-semibold">{{ item.title }}</span>
                  <span class="kt-text-sec">— {{ item.summary }}</span>
                </div>
                <p v-if="item.detail" class="pl-6 text-[11px] text-zinc-500 dark:text-zinc-400">
                  {{ item.detail }}
                </p>
              </div>

              <button
                v-if="item.repair_action && item.repair_label"
                type="button"
                :disabled="busyAction !== null"
                class="inline-flex shrink-0 items-center gap-1 rounded-md border border-[var(--accent)]/40 bg-[var(--accent)]/10 px-2.5 py-1 text-[11px] font-medium text-[var(--accent)] hover:bg-[var(--accent)]/20 disabled:opacity-40"
                @click="handleRepair(item)"
              >
                <Loader2 v-if="busyAction === item.repair_action" class="h-3 w-3 animate-spin" />
                <Wrench v-else class="h-3 w-3" />
                <span>{{ item.repair_label }}</span>
              </button>
            </div>
          </div>

          <div
            v-if="lastExportPath"
            class="rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-3 py-2 text-[11px] text-emerald-700 dark:text-emerald-300"
          >
            已导出脱敏诊断包（已排除 API Key、个人用户名路径与游戏正文）：
            <span class="font-mono break-all">{{ lastExportPath }}</span>
          </div>
        </template>
      </div>

      <div class="kt-border flex flex-wrap items-center justify-between gap-2 border-t px-5 py-3 text-xs">
        <button
          type="button"
          :disabled="loading || busyAction !== null"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="loadHealth"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="{ 'animate-spin': loading }" />
          <span>重新体检</span>
        </button>

        <button
          type="button"
          :disabled="busyAction !== null"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium disabled:opacity-50"
          @click="handleExportDiagnostics"
        >
          <Loader2 v-if="busyAction === 'export'" class="h-3.5 w-3.5 animate-spin" />
          <FileArchive v-else class="h-3.5 w-3.5" />
          <span>导出脱敏诊断报告</span>
        </button>
      </div>
    </div>
  </div>
</template>
