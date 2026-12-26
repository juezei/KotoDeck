import { defineStore } from 'pinia'
import { ref, watch, type InjectionKey } from 'vue'
import type { ProjectSummary } from '@/api/client'

const preferenceKey = 'kotodeck_first_guide_v1'
const progressKey = 'kotodeck_first_guide_progress_v1'

type GuideExport = { label: string; path: string }

function nonempty(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function readProgress() {
  try {
    const saved = JSON.parse(localStorage.getItem(progressKey) || '{}')
    return {
      viewed: new Set<string>(Array.isArray(saved?.viewed) ? saved.viewed.filter(nonempty) : []),
      mounted: new Set<string>(Array.isArray(saved?.mounted) ? saved.mounted.filter(nonempty) : []),
      exports: readExports(saved?.exports),
    }
  } catch {
    // 进度损坏或本地存储不可用时，仍单独读取向导开关。
    return { viewed: new Set<string>(), mounted: new Set<string>(), exports: new Map<string, GuideExport>() }
  }
}

function readExports(entries: unknown) {
  const exports = new Map<string, GuideExport>()
  if (!Array.isArray(entries)) return exports
  for (const entry of entries) {
    if (!Array.isArray(entry)) continue
    const [key, result] = entry
    if (nonempty(key) && nonempty(result?.label) && nonempty(result?.path)) {
      exports.set(key, { label: result.label, path: result.path })
    }
  }
  return exports
}

export function guideProjectKey(project: ProjectSummary) {
  return JSON.stringify([project.id, project.active_installation_id || project.game_dir, project.engine])
}

export const onDictionaryShown: InjectionKey<() => void> = Symbol('onDictionaryShown')

// 同一安装重新提取后，旧的查看与导出记录不再代表新原文。
export function guideExtractionKey(project: ProjectSummary) {
  return JSON.stringify([guideProjectKey(project), project.last_extract_at, project.fingerprint])
}

export const useFirstGuide = defineStore('firstGuide', () => {
  const active = ref(false)
  const progress = readProgress()
  const viewed = ref(progress.viewed)
  const exportsByExtraction = ref(progress.exports)
  const mountedByExtraction = ref(progress.mounted)
  let initialized = false

  // 查看、导出和挂载分别由工作台的不同入口写入，操作后立即刷新也要能恢复。
  watch([viewed, mountedByExtraction, exportsByExtraction], () => {
    try {
      localStorage.setItem(progressKey, JSON.stringify({
        viewed: [...viewed.value],
        mounted: [...mountedByExtraction.value],
        exports: [...exportsByExtraction.value],
      }))
    } catch {
      // 本地存储禁用或已满时保留本次会话进度。
    }
  }, { deep: true, flush: 'sync' })

  function setActive(value: boolean) {
    initialized = true
    active.value = value
    try {
      localStorage.setItem(preferenceKey, value ? 'active' : 'closed')
    } catch {
      // 禁用本地存储时仅在当前会话生效。
    }
  }

  function initialize(empty: boolean) {
    if (initialized) return
    initialized = true
    try {
      const saved = localStorage.getItem(preferenceKey)
      if (saved) {
        active.value = saved === 'active'
        return
      }
    } catch {
      // 读取失败时按本次实际游戏库状态决定。
    }
    if (empty) setActive(true)
  }

  return { active, viewed, exportsByExtraction, mountedByExtraction, initialize, setActive }
})
