import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { waitForBackendReady, type ProjectSummary } from '@/api/client'
import {
  fetchProjects,
  fetchRunningGames,
  fetchTasks,
  type RunningGameItem,
  type TaskItem,
} from '@/api/projects'

export type NavKey = 'library' | 'tasks' | 'saves' | 'settings'

export const useAppStore = defineStore('app', () => {
  const activeNav = ref<NavKey>('library')
  const selectedProjectId = ref<string | null>(null)
  const isDark = ref(true)
  const sidebarCollapsed = ref(false)

  const backendReady = ref(false)
  const backendVersion = ref('')
  const backendError = ref('')
  const loadingProjects = ref(false)

  const projects = ref<ProjectSummary[]>([])
  const runningGames = ref<RunningGameItem[]>([])
  const tasks = ref<TaskItem[]>([])
  const coverRev = ref(0)

  function bumpCoverRev() {
    coverRev.value += 1
  }

  let pollTimer: number | null = null
  let statusFailCount = 0

  const selectedProject = computed(() =>
    projects.value.find((p) => p.id === selectedProjectId.value) || null
  )

  const runningTask = computed(() => tasks.value.find((t) => t.status === 'running') || null)

  function applyTheme(dark: boolean) {
    isDark.value = dark
    document.documentElement.classList.toggle('dark', dark)
    try {
      localStorage.setItem('kotodeck_theme', dark ? 'dark' : 'light')
    } catch {
      // ignore storage errors
    }
  }

  function initTheme() {
    try {
      const saved = localStorage.getItem('kotodeck_theme')
      applyTheme(saved ? saved === 'dark' : true)
    } catch {
      applyTheme(true)
    }
  }

  function toggleTheme() {
    applyTheme(!isDark.value)
  }

  function navigate(nav: NavKey) {
    activeNav.value = nav
    if (nav !== 'library') {
      selectedProjectId.value = null
    }
  }

  function openWorkbench(projectId: string) {
    activeNav.value = 'library'
    selectedProjectId.value = projectId
  }

  function backToLibrary() {
    selectedProjectId.value = null
  }

  async function refreshProjects() {
    loadingProjects.value = true
    try {
      const res = await fetchProjects()
      projects.value = res.projects || []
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

  async function connect() {
    backendError.value = ''
    loadingProjects.value = true
    try {
      const hs = await waitForBackendReady(6000)
      backendReady.value = true
      backendVersion.value = hs.version
      await Promise.all([refreshProjects(), refreshStatus()])
      startPolling()
    } catch (err) {
      backendReady.value = false
      backendError.value = err instanceof Error ? err.message : '连接后端失败'
    } finally {
      loadingProjects.value = false
    }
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
  }

  function upsertProject(proj: ProjectSummary) {
    const idx = projects.value.findIndex((p) => p.id === proj.id)
    if (idx >= 0) {
      projects.value[idx] = proj
    } else {
      projects.value.unshift(proj)
    }
  }

  return {
    activeNav,
    selectedProjectId,
    selectedProject,
    isDark,
    sidebarCollapsed,
    backendReady,
    backendVersion,
    backendError,
    loadingProjects,
    projects,
    runningGames,
    tasks,
    runningTask,
    coverRev,
    bumpCoverRev,
    initTheme,
    toggleTheme,
    navigate,
    openWorkbench,
    backToLibrary,
    connect,
    refreshProjects,
    refreshStatus,
    stopPolling,
    upsertProject,
  }
})
