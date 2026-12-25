import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getProjectTotalLines, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import {
  getTaskFailureSummary,
  getTaskPercent,
  getTaskProgressDetail,
  isTaskPartialFailure,
  type TaskItem,
} from '@/api/projects'
import { buildTaskCompletionReport } from '@/api/taskReport'
import { subscribeTaskStream } from '@/api/workbench'

interface PipelineTaskHost {
  refreshProjects: () => Promise<unknown>
  refreshStatus: () => Promise<unknown>
}

interface PipelineToastHost {
  success: (msg: string) => void
  info: (msg: string) => void
  error: (msg: string) => void
}

/** 流水线 SSE 任务订阅、实时译句增量计算与滚动日志缓冲（从 TabPipeline.vue 解耦）。 */
export function usePipelineTask(
  getProject: () => ProjectSummary,
  app: PipelineTaskHost,
  toast: PipelineToastHost,
) {
  const activeTask = ref<TaskItem | null>(null)
  const taskBaseTranslated = ref(0)
  const logs = ref<string[]>([])
  let unsub: (() => void) | null = null

  const activeReport = computed(() => buildTaskCompletionReport(activeTask.value))
  const totalLines = computed(() => getProjectTotalLines(getProject()))

  const translatedLines = computed(() => {
    const proj = getProject()
    const base = getProjectTranslatedLines(proj)
    const t = activeTask.value
    if (
      t?.status === 'running' &&
      (!t.project_id || t.project_id === proj.id) &&
      t.progress &&
      typeof t.progress === 'object'
    ) {
      const inc = typeof t.progress.translated === 'number' ? t.progress.translated : 0
      if (inc > 0) {
        const live = Math.max(base, taskBaseTranslated.value + inc)
        return totalLines.value > 0 ? Math.min(totalLines.value, live) : live
      }
    }
    return base
  })

  const progressPct = computed(() => {
    if (!totalLines.value) return 0
    if (translatedLines.value >= totalLines.value) return 100
    return Math.min(99, Math.round((translatedLines.value / totalLines.value) * 100))
  })

  watch(
    () => getProject().id,
    () => {
      unsub?.()
      unsub = null
      activeTask.value = null
      taskBaseTranslated.value = getProjectTranslatedLines(getProject())
    },
  )

  function appendLog(msg: string) {
    const ts = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    logs.value.push(`[${ts}] ${msg}`)
    if (logs.value.length > 200) logs.value.shift()
  }

  function watchTask(taskId: string, label: string, onSuccess?: (task: TaskItem) => void) {
    unsub?.()
    taskBaseTranslated.value = getProjectTranslatedLines(getProject())
    appendLog(`启动任务：${label} (${taskId.slice(0, 8)})`)
    unsub = subscribeTaskStream(
      taskId,
      (task) => {
        activeTask.value = task
        const detail = getTaskProgressDetail(task)
        const pct = getTaskPercent(task)
        const line = detail ? `${detail} (${pct}%)` : task.message || ''
        if (line) {
          const last = logs.value[logs.value.length - 1] || ''
          if (!last.endsWith(line)) {
            appendLog(line)
          }
        }
      },
      async (finalTask) => {
        activeTask.value = finalTask
        if (finalTask.status === 'done') {
          if (onSuccess) {
            onSuccess(finalTask)
          } else if (isTaskPartialFailure(finalTask)) {
            const detail = getTaskFailureSummary(finalTask) || '存在少量失败句，请查看质检/词典'
            appendLog(`${label} 部分完成（${detail}）`)
            toast.info(`${label} 部分完成（${detail}）`)
          } else {
            appendLog(`${label} 完成`)
            toast.success(`${label} 已完成`)
          }
        } else if (finalTask.status === 'cancelled' || finalTask.status === 'stopped') {
          appendLog(`${label} 已取消`)
          toast.info(`${label} 已取消`)
        } else {
          appendLog(`失败：${finalTask.error || '未知错误'}`)
          toast.error(finalTask.error || `${label} 失败`)
        }
        await Promise.allSettled([app.refreshProjects(), app.refreshStatus()])
      },
    )
  }

  onBeforeUnmount(() => {
    unsub?.()
  })

  return {
    activeTask,
    activeReport,
    logs,
    totalLines,
    translatedLines,
    progressPct,
    appendLog,
    watchTask,
  }
}
