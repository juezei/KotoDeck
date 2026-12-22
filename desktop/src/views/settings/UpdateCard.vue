<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { ArrowDownToLine, Download, Loader2, Sparkles } from 'lucide-vue-next'
import { getTaskPercent, type TaskItem } from '@/api/projects'
import {
  applyUpdate,
  checkUpdate,
  type AppSettings,
  type UpdateCheckResult,
} from '@/api/system'
import { subscribeTaskStream } from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  form: Partial<AppSettings>
  versionInfo: { version: string; is_frozen: boolean }
}>()

const app = useAppStore()
const toast = useToastStore()

const checking = ref(false)
const updating = ref(false)
const updateTask = ref<TaskItem | null>(null)
const result = ref<UpdateCheckResult | null>(app.updateInfo)
let unsub: (() => void) | null = null

async function handleCheck() {
  checking.value = true
  try {
    const res = await checkUpdate({
      current_version: app.appVersion,
      update_channel: props.form.update_channel || 'stable',
    })
    result.value = res
    app.setUpdateInfo(res)
    if (res.error) {
      toast.error(res.error)
    } else if (res.has_update) {
      toast.success(`发现新版本：v${res.latest_version}`)
    } else {
      toast.info(`当前已是最新（v${res.latest_version || app.appVersion}）`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '检查更新失败')
  } finally {
    checking.value = false
  }
}

async function handleApplyUpdate() {
  const cur = result.value
  if (!cur?.download_url) {
    toast.error('当前 Release 缺少可下载的安装包资产')
    return
  }
  const ok = await toast.confirm({
    title: `升级到 v${cur.latest_version}`,
    message: props.versionInfo.is_frozen
      ? `将下载 ${cur.asset_name || '新版安装包'} 并在后台静默原地覆盖升级（自动保留 projects/ 词库与配置），完成后自动重启软件。确定继续吗？`
      : `当前处于源码开发模式，仅会下载 ${cur.asset_name || '安装包'} 到系统临时目录，不会自动覆盖源码。是否继续下载？`,
    confirmText: '开始下载并升级',
  })
  if (!ok) return

  updating.value = true
  updateTask.value = null
  try {
    const { task_id } = await applyUpdate({
      download_url: cur.download_url,
      sha256: cur.sha256 || '',
    })
    unsub?.()
    unsub = subscribeTaskStream(
      task_id,
      (t) => {
        updateTask.value = t
      },
      (finalTask) => {
        updateTask.value = finalTask
        updating.value = false
        if (finalTask.status === 'done') {
          const mode = String((finalTask.result as Record<string, unknown> | null)?.mode || '')
          if (mode === 'nsis_silent_upgrade' || mode === 'frozen_auto_restart') {
            toast.success('更新包已就绪，软件即将自动退出并静默覆盖重启...')
          } else {
            const p = String((finalTask.result as Record<string, unknown> | null)?.installer_path || '')
            toast.success(p ? `安装包已下载至：${p}` : '更新包下载完成')
          }
        } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
          toast.info('已取消下载更新')
        } else {
          toast.error(finalTask.error || '更新失败')
        }
      }
    )
  } catch (err) {
    updating.value = false
    toast.error(err instanceof Error ? err.message : '启动更新任务失败')
  }
}

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="kt-surface kt-border space-y-4 rounded-xl border p-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <p class="text-sm font-semibold">
          KotoDeck
          <span class="font-mono text-[var(--accent)]">v{{ app.appVersion }}</span>
        </p>
        <p class="kt-text-muted mt-0.5 text-xs">
          运行模式：{{ versionInfo.is_frozen ? '打包独立版（支持静默原地升级）' : '源码开发版' }}
        </p>
      </div>
      <button
        type="button"
        :disabled="checking || updating"
        class="kt-elevated kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs disabled:opacity-50"
        @click="handleCheck"
      >
        <Loader2 v-if="checking" class="h-3.5 w-3.5 animate-spin" />
        <Download v-else class="h-3.5 w-3.5" />
        <span>检查更新</span>
      </button>
    </div>

    <div class="kt-border border-t pt-4">
      <label class="block max-w-xs space-y-1 text-xs">
        <span class="kt-text-muted">更新通道</span>
        <select
          v-model="form.update_channel"
          class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
        >
          <option value="stable">正式版 (Stable)</option>
          <option value="beta">测试版 (Beta / Alpha 抢先体验)</option>
        </select>
      </label>
    </div>

    <label class="kt-text-sec flex cursor-pointer items-center gap-2 text-xs">
      <input v-model="form.auto_check_update" type="checkbox" class="h-4 w-4 accent-[var(--accent)]" />
      <span>启动软件时自动静默检查新版本</span>
    </label>

    <div
      v-if="checking"
      class="kt-elevated kt-border kt-text-muted flex items-center gap-2 rounded-lg border px-3 py-2 text-xs"
    >
      <Loader2 class="h-3.5 w-3.5 animate-spin text-[var(--accent)]" />
      <span>正在连接更新服务器检查新版本…</span>
    </div>
    <div
      v-else-if="result?.error"
      class="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-300"
    >
      {{ result.error }}
    </div>
    <div
      v-else-if="result && !result.has_update"
      class="rounded-lg border border-emerald-500/25 bg-emerald-500/8 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300"
    >
      当前已是最新版本（v{{ result.latest_version || app.appVersion }}）
    </div>

    <!-- 发现新版本提示卡片 -->
    <div
      v-if="result?.has_update"
      class="space-y-3 rounded-lg border border-emerald-500/30 bg-emerald-500/8 p-3.5"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-xs font-medium text-emerald-700 dark:text-emerald-300">
          <Sparkles class="h-4 w-4 shrink-0" />
          <span>发现新版本 v{{ result.latest_version }}</span>
          <span v-if="result.asset_name" class="font-mono text-[11px] opacity-75">
            ({{ result.asset_name }})
          </span>
        </div>

        <button
          type="button"
          :disabled="updating || !result.download_url"
          class="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          @click="handleApplyUpdate"
        >
          <Loader2 v-if="updating" class="h-3.5 w-3.5 animate-spin" />
          <ArrowDownToLine v-else class="h-3.5 w-3.5" />
          <span>{{ updating ? '正在下载升级...' : '一键下载并静默升级' }}</span>
        </button>
      </div>

      <pre
        v-if="result.release_notes"
        class="kt-elevated kt-text-sec max-h-28 overflow-y-auto whitespace-pre-wrap rounded p-2 font-sans text-[11px] leading-relaxed"
      >{{ result.release_notes }}</pre>

      <div v-if="updating && updateTask" class="space-y-1">
        <div class="flex items-center justify-between font-mono text-[11px] text-emerald-700 dark:text-emerald-300">
          <span>{{ getTaskPercent(updateTask) >= 100 ? '准备执行静默安装...' : '正在下载安装包...' }}</span>
          <span>{{ getTaskPercent(updateTask) }}%</span>
        </div>
        <div class="h-1.5 w-full overflow-hidden rounded-full bg-emerald-500/20">
          <div
            class="h-full rounded-full bg-emerald-500 transition-all"
            :style="{ width: `${getTaskPercent(updateTask)}%` }"
          />
        </div>
      </div>
    </div>
  </div>
</template>
