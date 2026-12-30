import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { waitForBackendReady, type ProjectSummary } from '@/api/client'
import { openLogsDirectory, type LaunchFailureNotice } from '@/api/launchHelper'
import { fetchProjects, fetchRunningGames, fetchTasks, type RunningGameItem, type TaskItem } from '@/api/projects'
import { checkUpdate, fetchSettings, type UpdateCheckResult } from '@/api/system'
import { registerGlobalOcrHotkey, syncMinimizeToTray, syncNativeBridgeToBackend } from '@/api/overlay'
import { autoFillLibraryCovers } from '@/api/libraryOrg'
import { currentTitleDisplayMode, setTitleDisplayMode } from '@/constants/titleDisplay'
import { setUiLanguagePref } from '@/i18n'
import { useToastStore } from '@/stores/toast'
import {
  PRIVACY_MODE_KEY,
  THEME_PRESET_KEY,
  applyPrivacyDom,
  applyThemeDom,
  createAutoTitleResolver,
  isTauriDesktop,
  loadProjectsSnapshot,
  mergeProjectTitle,
  mergeProjectsInPlace,
  saveProjectsSnapshot,
} from '@/stores/appAutoMetadata'
export type NavKey = 'library' | 'tasks' | 'saves' | 'settings'
export type SettingsTabKey = 'llm' | 'ui' | 'general'
export type WorkbenchSectionKey = 'detail' | 'translate'
export type WorkbenchTabKey = 'overview' | 'pipeline' | 'proofread' | 'ocr' | 'export'
export type ThemePresetKey = 'obsidian' | 'warm-ink' | 'paper'

export const useAppStore = defineStore('app', () => {
  const activeNav = ref<NavKey>('library')
  const settingsInitialTab = ref<SettingsTabKey>('ui')
  const selectedProjectId = ref<string | null>(null)
  const drawerProjectId = ref<string | null>(null)
  const workbenchSection = ref<WorkbenchSectionKey>('detail')
  const workbenchTab = ref<WorkbenchTabKey>('overview')
  const themePreset = ref<ThemePresetKey>('obsidian')
  const isDark = ref(true)
  const privacyMode = ref(false)
  const showCommandPalette = ref(false)
  const showGlobalStatsModal = ref(false)
  const sidebarCollapsed = ref(false)

  const appVersion = typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : '0.10.0'
  const backendReady = ref(false)
  const canLoadCovers = computed(() => backendReady.value || !isTauriDesktop())
  const backendVersion = ref('')
  const backendError = ref('')
  const connecting = ref(false)
  const loadingProjects = ref(false)
  const updateInfo = ref<UpdateCheckResult | null>(null)
  const autoTranslateTitles = ref(false)
  const batchImporting = ref(false)
  function setBatchImporting(val: boolean) {
    batchImporting.value = val
  }
  const projects = ref<ProjectSummary[]>(isTauriDesktop() ? loadProjectsSnapshot() : [])
  const runningGames = ref<RunningGameItem[]>([])
  const tasks = ref<TaskItem[]>([])
  const lastLaunchError = ref<LaunchFailureNotice | null>(null)
  const coverRev = ref(0)
  let didAutoFillCovers = false

  function setLastLaunchError(notice: LaunchFailureNotice | null) {
    lastLaunchError.value = notice
  }

  function clearLastLaunchError(projectId?: string) {
    if (!projectId || lastLaunchError.value?.projectId === projectId) {
      lastLaunchError.value = null
    }
  }

  function bumpCoverRev() {
    coverRev.value += 1
  }

  let pollTimer: number | null = null
  let reconnectTimer: number | null = null
  let statusFailCount = 0
  let didAutoCheckUpdate = false
  const seenLaunchFailureKeys = new Set<string>()

  function stopAutoReconnect() {
    if (reconnectTimer !== null) {
      window.clearInterval(reconnectTimer)
      reconnectTimer = null
    }
  }

  function startAutoReconnect() {
    if (reconnectTimer !== null) return
    reconnectTimer = window.setInterval(async () => {
      if (backendReady.value || connecting.value) return
      try {
        const hs = await waitForBackendReady(1000)
        stopAutoReconnect()
        backendReady.value = true
        backendVersion.value = hs.version
        backendError.value = ''
        syncNativeBridgeToBackend().catch(() => {})
        bumpCoverRev()
        await Promise.all([refreshProjects(), refreshStatus()])
        startPolling()
        window.setTimeout(() => {
          checkUpdateSilent()
        }, 2500)
      } catch {
        // 静默等待下次自动重连
      }
    }, 3000)
  }

  function setUpdateInfo(info: UpdateCheckResult | null) {
    updateInfo.value = info
  }

  function openSettingsTab(tab: SettingsTabKey) {
    settingsInitialTab.value = tab
    activeNav.value = 'settings'
    selectedProjectId.value = null
  }

  async function checkUpdateSilent() {
    if (didAutoCheckUpdate) return
    didAutoCheckUpdate = true
    try {
      const { settings } = await fetchSettings()
      if (settings.title_display_mode) setTitleDisplayMode(settings.title_display_mode)
      if (settings.ui_language) setUiLanguagePref(settings.ui_language)
      if (settings.auto_translate_titles !== undefined) {
        autoTranslateTitles.value = Boolean(settings.auto_translate_titles)
      }
      if (settings.minimize_to_tray !== undefined) {
        syncMinimizeToTray(Boolean(settings.minimize_to_tray)).catch(() => {})
      }
      if (settings.hotkey_ocr) {
        registerGlobalOcrHotkey(settings.hotkey_ocr).catch(() => {})
      }
      if (settings.auto_check_update === false) return
      const res = await checkUpdate({
        current_version: appVersion,
        update_channel: settings.update_channel || 'beta',
        update_proxy_prefix: settings.update_proxy_prefix || '',
      })
      if (res && !res.error) {
        updateInfo.value = res
      }
    } catch {
      // ignore silent startup update errors
    }
  }

  const selectedProject = computed(() =>
    projects.value.find((p) => p.id === selectedProjectId.value) || null
  )

  const runningTask = computed(() => tasks.value.find((t) => t.status === 'running') || null)

  function setThemePreset(preset: ThemePresetKey) {
    themePreset.value = preset
    isDark.value = applyThemeDom(preset)
  }

  function setPrivacyMode(on: boolean) {
    privacyMode.value = on
    applyPrivacyDom(on)
  }

  function togglePrivacyMode() {
    setPrivacyMode(!privacyMode.value)
  }

  function initTheme() {
    try {
      const savedPreset = localStorage.getItem(THEME_PRESET_KEY) as ThemePresetKey | null
      if (savedPreset === 'obsidian' || savedPreset === 'warm-ink' || savedPreset === 'paper') {
        setThemePreset(savedPreset)
      } else {
        const legacy = localStorage.getItem('kotodeck_theme')
        setThemePreset(legacy === 'light' ? 'paper' : 'obsidian')
      }
      setPrivacyMode(localStorage.getItem(PRIVACY_MODE_KEY) === '1')
    } catch {
      setThemePreset('obsidian')
    }
  }

  function toggleTheme() {
    const order: ThemePresetKey[] = ['obsidian', 'warm-ink', 'paper']
    const next = order[(order.indexOf(themePreset.value) + 1) % order.length]
    setThemePreset(next)
  }

  function navigate(nav: NavKey) {
    activeNav.value = nav
    if (nav !== 'library') {
      selectedProjectId.value = null
    }
  }

  function openWorkbench(
    projectId: string,
    target: WorkbenchSectionKey | WorkbenchTabKey = 'overview'
  ) {
    activeNav.value = 'library'
    selectedProjectId.value = projectId
    drawerProjectId.value = projectId
    if (target === 'detail') {
      workbenchSection.value = 'detail'
      workbenchTab.value = 'overview'
    } else if (target === 'translate') {
      workbenchSection.value = 'translate'
      workbenchTab.value = 'pipeline'
    } else {
      workbenchTab.value = target
      workbenchSection.value = target === 'overview' ? 'detail' : 'translate'
    }
  }

  function backToLibrary() {
    selectedProjectId.value = null
  }

  const { rememberBingIds, autoResolveMissingTitles } = createAutoTitleResolver({
    projects,
    batchImporting,
    mergeProjects,
    bumpCoverRev,
    refreshProjects: (opts) => refreshProjects(opts),
  })

  async function refreshProjects(opts?: {
    bingFallbackIds?: string[]
    disableBingIds?: string[]
    preserveOrder?: boolean
  }) {
    rememberBingIds(opts?.bingFallbackIds, opts?.disableBingIds)
    loadingProjects.value = true
    try {
      const res = await fetchProjects()
      const incoming = res.projects || []
      if (opts?.preserveOrder) {
        mergeProjects(incoming, { dropMissing: true })
      } else {
        setProjects(incoming)
      }
      if (!didAutoFillCovers && projects.value.length > 0) {
        didAutoFillCovers = true
        autoFillLibraryCovers()
          .then((r) => {
            const changed = (r.result?.filled || 0) + (r.result?.zh_detected || 0) + (r.result?.titles_fixed || 0)
            if (changed > 0 && Array.isArray(r.projects)) {
              mergeProjects(r.projects)
              if ((r.result?.filled || 0) > 0) bumpCoverRev()
            }
          })
          .catch(() => {})
          .finally(() => {
            autoResolveMissingTitles()
          })
      } else {
        autoResolveMissingTitles()
      }
    } finally {
      loadingProjects.value = false
    }
  }

  async function refreshStatus() {
    if (!backendReady.value && statusFailCount === 0) return
    try {
      const [r, t] = await Promise.all([fetchRunningGames(), fetchTasks('', 30)])
      const rawRunning = r.running as unknown
      runningGames.value = Array.isArray(rawRunning)
        ? (rawRunning as RunningGameItem[])
        : rawRunning && typeof rawRunning === 'object'
          ? Object.values(rawRunning as Record<string, RunningGameItem>)
          : []
      tasks.value = t.tasks || []
      const failures = Array.isArray(r.recent_failures) ? r.recent_failures : []
      let hasNewFailure = false
      for (const f of failures) {
        const fkey = `${f.project_id}:${Math.round(f.ts)}`
        if (seenLaunchFailureKeys.has(fkey)) continue
        seenLaunchFailureKeys.add(fkey)
        hasNewFailure = true
        const toast = useToastStore()
        const prefix = f.name ? `「${f.name}」` : ''
        const fullMsg = `${prefix}${f.message}`
        setLastLaunchError({
          projectId: f.project_id,
          name: f.name,
          message: fullMsg,
          logPath: f.log_path || '',
          ts: f.ts,
        })
        toast.error(fullMsg, {
          durationMs: 9500,
          action: {
            label: '打开日志',
            onClick: () => {
              void openLogsDirectory(f.log_path || '').catch(() => {})
            },
          },
        })
      }
      if (hasNewFailure) {
        void refreshProjects({ preserveOrder: true })
      }
      statusFailCount = 0
      if (!backendReady.value) {
        backendReady.value = true
        backendError.value = ''
      }
    } catch {
      statusFailCount += 1
      if (statusFailCount >= 3) {
        backendReady.value = false
        backendError.value = '本地后端服务心跳超时（可能已退出）'
      }
    }
  }

  async function connect(timeoutMs?: number) {
    stopAutoReconnect()
    connecting.value = true
    backendError.value = ''
    loadingProjects.value = true
    const waitMs = timeoutMs ?? (isTauriDesktop() ? 25000 : 6000)
    try {
      const hs = await waitForBackendReady(waitMs)
      backendReady.value = true
      backendVersion.value = hs.version
      syncNativeBridgeToBackend().catch(() => {})
      bumpCoverRev()
      await Promise.all([
        fetchSettings()
          .then(({ settings }) => {
            if (settings?.title_display_mode) setTitleDisplayMode(settings.title_display_mode)
            if (settings?.auto_translate_titles !== undefined) {
              autoTranslateTitles.value = Boolean(settings.auto_translate_titles)
            }
            if (settings?.minimize_to_tray !== undefined) {
              syncMinimizeToTray(Boolean(settings.minimize_to_tray)).catch(() => {})
            }
          })
          .catch(() => {}),
        refreshProjects(),
        refreshStatus(),
      ])
      startPolling()
      window.setTimeout(() => {
        checkUpdateSilent()
      }, 2500)
    } catch (err) {
      backendReady.value = false
      backendError.value = err instanceof Error ? err.message : '连接后端失败'
      startAutoReconnect()
    } finally {
      connecting.value = false
      loadingProjects.value = false
    }
  }

  function removeProject(projectId: string) {
    projects.value = projects.value.filter((p) => p.id !== projectId)
    if (selectedProjectId.value === projectId) {
      selectedProjectId.value = null
    }
    saveProjectsSnapshot(projects.value)
  }

  function startPolling() {
    if (pollTimer !== null) return
    pollTimer = window.setInterval(() => {
      refreshStatus()
    }, 3000)
  }

  function stopPolling() {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer)
      pollTimer = null
    }
    stopAutoReconnect()
  }

  function upsertProject(proj: ProjectSummary) {
    const idx = projects.value.findIndex((p) => p.id === proj.id)
    if (idx >= 0) {
      projects.value[idx] = mergeProjectTitle(projects.value[idx], proj)
    } else {
      projects.value.unshift(proj)
    }
    saveProjectsSnapshot(projects.value)
    return projects.value[idx >= 0 ? idx : 0]
  }

  function setProjects(list: ProjectSummary[]) {
    const current = new Map(projects.value.map(p => [p.id, p]))
    projects.value = list.map(p => {
      const previous = current.get(p.id)
      return previous ? mergeProjectTitle(previous, p) : p
    })
    saveProjectsSnapshot(projects.value)
  }

  function mergeProjects(list: ProjectSummary[], opts?: { dropMissing?: boolean }) {
    projects.value = mergeProjectsInPlace(projects.value, list, opts)
    saveProjectsSnapshot(projects.value)
  }

  return {
    activeNav,
    settingsInitialTab,
    selectedProjectId,
    drawerProjectId,
    selectedProject,
    workbenchSection,
    workbenchTab,
    themePreset,
    isDark,
    privacyMode,
    showCommandPalette,
    showGlobalStatsModal,
    sidebarCollapsed,
    appVersion,
    backendReady,
    canLoadCovers,
    backendVersion,
    backendError,
    connecting,
    loadingProjects,
    updateInfo,
    projects,
    runningGames,
    tasks,
    runningTask,
    lastLaunchError,
    setLastLaunchError,
    clearLastLaunchError,
    titleDisplayMode: currentTitleDisplayMode,
    autoTranslateTitles,
    batchImporting,
    setBatchImporting,
    autoResolveMissingTitles,
    coverRev,
    bumpCoverRev,
    setUpdateInfo,
    openSettingsTab,
    checkUpdateSilent,
    initTheme,
    setThemePreset,
    toggleTheme,
    setPrivacyMode,
    togglePrivacyMode,
    navigate,
    openWorkbench,
    backToLibrary,
    connect,
    refreshProjects,
    refreshStatus,
    stopPolling,
    upsertProject,
    setProjects,
    mergeProjects,
    removeProject,
  }
})
