import { defineStore } from 'pinia'
import { ref, type InjectionKey } from 'vue'
import type { ProjectSummary } from '@/api/client'

const preferenceKey = 'kotodeck_first_guide_v1'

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
  const viewed = ref(new Set<string>())
  const exportsByExtraction = ref(new Map<string, { label: string; path: string }>())
  const mountedByExtraction = ref(new Set<string>())
  let initialized = false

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
