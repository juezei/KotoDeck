import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { waitForBackendReady, type ProjectSummary } from '@/api/client'
import { fetchProjects, fetchRunningGames, fetchTasks, type RunningGameItem, type TaskItem } from '@/api/projects'
import { checkUpdate, fetchSettings, type UpdateCheckResult } from '@/api/system'
import { registerGlobalOcrHotkey, syncMinimizeToTray } from '@/api/overlay'
import { autoFillLibraryCovers, hasRealChineseTitle, translateLibraryTitles } from '@/api/libraryOrg'
import { currentTitleDisplayMode, setTitleDisplayMode } from '@/constants/titleDisplay'

export type NavKey = 'library' | 'tasks' | 'saves' | 'settings'
export type SettingsTabKey = 'llm' | 'ui' | 'general'
export type WorkbenchSectionKey = 'detail' | 'translate'
export type WorkbenchTabKey = 'overview' | 'pipeline' | 'proofread' | 'ocr' | 'export'
export type ThemePresetKey = 'obsidian' | 'warm-ink' | 'paper'

const PROJECTS_SNAPSHOT_KEY = 'kotodeck_projects_snapshot_v1'
const THEME_PRESET_KEY = 'kotodeck_theme_preset_v2'
const PRIVACY_MODE_KEY = 'kotodeck_privacy_mode_v1'

function loadProjectsSnapshot(): ProjectSummary[] {
  try {
    const raw = localStorage.getItem(PROJECTS_SNAPSHOT_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function saveProjectsSnapshot(list: ProjectSummary[]) {
  try {
    localStorage.setItem(PROJECTS_SNAPSHOT_KEY, JSON.stringify(list))
  } catch {
    // ignore storage quota errors
  }
}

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
  let autoTranslating = false
  const autoTranslatedIds = new Set<string>()
  const pendingBingFallbackIds = new Set<string>()

  function setBatchImporting(val: boolean) {
    batchImporting.value = val
  }
  const projects = ref<ProjectSummary[]>(
    typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window ? loadProjectsSnapshot() : []
  )
  const runningGames = ref<RunningGameItem[]>([])
  const tasks = ref<TaskItem[]>([])
  const coverRev = ref(0)
  let didAutoFillCovers = false

  function bumpCoverRev() {
    coverRev.value += 1
  }

  let pollTimer: number | null = null
  let reconnectTimer: number | null = null
  let statusFailCount = 0
  let didAutoCheckUpdate = false

  function isTauriDesktop(): boolean {
    return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
  }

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
    const dark = preset !== 'paper'
    isDark.value = dark
    document.documentElement.setAttribute('data-theme', preset)
    document.documentElement.classList.toggle('dark', dark)
    try {
      localStorage.setItem(THEME_PRESET_KEY, preset)
      localStorage.setItem('kotodeck_theme', dark ? 'dark' : 'light')
    } catch {
      // ignore storage errors
    }
  }

  function setPrivacyMode(on: boolean) {
    privacyMode.value = on
    if (typeof document !== 'undefined') {
      document.body.classList.toggle('kt-privacy', on)
    }
    try {
      localStorage.setItem(PRIVACY_MODE_KEY, on ? '1' : '0')
    } catch {
      // ignore storage errors
    }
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

  function rememberBingIds(ids?: string[]) {
    if (!Array.isArray(ids)) return
    for (const id of ids) if (id) pendingBingFallbackIds.add(id)
  }

  async function autoResolveMissingTitles(opts?: { bingFallbackIds?: string[]; forceRetryTitles?: boolean }) {
    rememberBingIds(opts?.bingFallbackIds)
    if (opts?.forceRetryTitles) {
      for (const p of projects.value) {
        if (!hasRealChineseTitle(p.title_zh)) autoTranslatedIds.delete(p.id)
      }
    }
    if (autoTranslating || batchImporting.value) return
    const missingIds = projects.value
      .filter((p) => {
        if (autoTranslatedIds.has(p.id)) return false
        return !(p.cover || p.has_cover) || Boolean(p.cover_is_icon) || !hasRealChineseTitle(p.title_zh)
      })
      .map((p) => p.id)
    if (missingIds.length === 0) return
    autoTranslating = true
    for (const id of missingIds) autoTranslatedIds.add(id)
    try {
      const CHUNK = 4
      const retryQueue: string[] = []
      const runGroup = async (ids: string[], useBing: boolean, collectRetry: boolean) => {
        for (let i = 0; i < ids.length; i += CHUNK) {
          const batch = ids.slice(i, i + CHUNK)
          try {
            const r = await translateLibraryTitles({
              project_ids: batch,
              force: false,
              use_online_db: true,
              bing_cover_fallback: useBing,
            })
            if (Array.isArray(r?.projects)) {
              setProjects(r.projects)
              if ((r.result?.covers_updated || 0) > 0) bumpCoverRev()
            }
            if (r?.result?.dlsite_bg_upgrade_scheduled) {
              setTimeout(() => {
                void refreshProjects().then(() => bumpCoverRev()).catch(() => {})
              }, 8000)
            }
            const retrySet = new Set(collectRetry && Array.isArray(r?.result?.retryable_ids) ? r.result.retryable_ids : [])
            for (const id of batch) {
              if (retrySet.has(id) && !retryQueue.includes(id)) retryQueue.push(id)
              else if (!retrySet.has(id)) pendingBingFallbackIds.delete(id)
            }
          } catch {
            for (const id of batch) {
              autoTranslatedIds.delete(id)
              pendingBingFallbackIds.delete(id)
            }
          }
        }
      }
      const runSegmented = async (ids: string[], collectRetry: boolean) => {
        if (ids.length > 0) await runGroup(ids, true, collectRetry)
      }
      await runSegmented(missingIds, true)
      if (retryQueue.length > 0) {
        await new Promise((resolve) => setTimeout(resolve, 1500))
        await runSegmented(retryQueue, false)
      }
    } finally {
      autoTranslating = false
    }
  }

  async function refreshProjects(opts?: { bingFallbackIds?: string[] }) {
    rememberBingIds(opts?.bingFallbackIds)
    loadingProjects.value = true
    try {
      const res = await fetchProjects()
      projects.value = res.projects || []
      saveProjectsSnapshot(projects.value)
      if (!didAutoFillCovers && projects.value.length > 0) {
        didAutoFillCovers = true
        autoFillLibraryCovers()
          .then((r) => {
            const changed = (r.result?.filled || 0) + (r.result?.zh_detected || 0) + (r.result?.titles_fixed || 0)
            if (changed > 0 && Array.isArray(r.projects)) {
              setProjects(r.projects)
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
      runningGames.value = r.running || []
      tasks.value = t.tasks || []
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
      projects.value[idx] = proj
    } else {
      projects.value.unshift(proj)
    }
    saveProjectsSnapshot(projects.value)
  }

  function setProjects(list: ProjectSummary[]) {
    projects.value = list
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
    removeProject,
  }
})
