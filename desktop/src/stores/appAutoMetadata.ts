import type { Ref } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { hasRealChineseTitle, translateLibraryTitles, type TranslateTitlesResult } from '@/api/libraryOrg'
import type { ThemePresetKey } from '@/stores/app'

const PROJECTS_SNAPSHOT_KEY = 'kotodeck_projects_snapshot_v1'
export const THEME_PRESET_KEY = 'kotodeck_theme_preset_v2'
export const PRIVACY_MODE_KEY = 'kotodeck_privacy_mode_v1'

export function isTauriDesktop(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export function loadProjectsSnapshot(): ProjectSummary[] {
  try {
    const raw = localStorage.getItem(PROJECTS_SNAPSHOT_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export function saveProjectsSnapshot(list: ProjectSummary[]) {
  try {
    localStorage.setItem(PROJECTS_SNAPSHOT_KEY, JSON.stringify(list))
  } catch {
    // ignore storage quota errors
  }
}

export function applyThemeDom(preset: ThemePresetKey): boolean {
  const dark = preset !== 'paper'
  document.documentElement.setAttribute('data-theme', preset)
  document.documentElement.classList.toggle('dark', dark)
  try {
    localStorage.setItem(THEME_PRESET_KEY, preset)
    localStorage.setItem('kotodeck_theme', dark ? 'dark' : 'light')
  } catch {
    // ignore storage errors
  }
  return dark
}

export function applyPrivacyDom(on: boolean) {
  if (typeof document !== 'undefined') {
    document.body.classList.toggle('kt-privacy', on)
  }
  try {
    localStorage.setItem(PRIVACY_MODE_KEY, on ? '1' : '0')
  } catch {
    // ignore storage errors
  }
}

export function mergeProjectsInPlace(
  current: ProjectSummary[],
  incoming: ProjectSummary[],
  opts?: { dropMissing?: boolean },
): ProjectSummary[] {
  if (current.length === 0) return incoming
  const incomingById = new Map(incoming.map((p) => [p.id, p]))
  const merged: ProjectSummary[] = []
  const existingIds = new Set<string>()
  for (const cur of current) {
    const next = incomingById.get(cur.id)
    if (next) {
      merged.push(next)
      existingIds.add(cur.id)
    } else if (!opts?.dropMissing) {
      merged.push(cur)
      existingIds.add(cur.id)
    }
  }
  for (const p of incoming) {
    if (!existingIds.has(p.id)) merged.push(p)
  }
  return merged
}

type Pending = NonNullable<TranslateTitlesResult['needs_confirm_items']>[number]
const pendingById = new Map<string, Pending>()

export function pendingMetadata(projects: ProjectSummary[]) {
  const current = new Set(projects.map(row => row.id))
  return Array.from(pendingById.values()).filter(row => current.has(row.project_id))
}

export function clearPendingMetadata(ids: string[]) {
  for (const id of ids) pendingById.delete(id)
}

export function createAutoTitleResolver(deps: {
  projects: Ref<ProjectSummary[]>
  batchImporting: Ref<boolean>
  setProjects: (list: ProjectSummary[]) => void
  bumpCoverRev: () => void
  refreshProjects: (opts?: { preserveOrder?: boolean }) => Promise<void>
}) {
  let autoTranslating = false
  let bgUpgradeTimer: ReturnType<typeof setTimeout> | null = null
  const autoTranslatedIds = new Set<string>()
  const pendingBingFallbackIds = new Set<string>()
  const disabledBingIds = new Set<string>()

  function rememberBingIds(ids?: string[], disableIds?: string[]) {
    if (Array.isArray(ids)) {
      for (const id of ids) {
        if (!id) continue
        pendingBingFallbackIds.add(id)
        disabledBingIds.delete(id)
      }
    }
    if (Array.isArray(disableIds)) {
      for (const id of disableIds) {
        if (!id) continue
        disabledBingIds.add(id)
        pendingBingFallbackIds.delete(id)
      }
    }
  }

  async function autoResolveMissingTitles(opts?: {
    bingFallbackIds?: string[]
    disableBingIds?: string[]
    forceRetryTitles?: boolean
  }) {
    rememberBingIds(opts?.bingFallbackIds, opts?.disableBingIds)
    if (opts?.forceRetryTitles) {
      for (const p of deps.projects.value) {
        if (!hasRealChineseTitle(p.title_zh)) autoTranslatedIds.delete(p.id)
      }
    }
    if (autoTranslating || deps.batchImporting.value) return
    const nowSec = Date.now() / 1000
    const AUTH_COVER_COOLDOWN_SEC = 7 * 86400
    const missingIds = deps.projects.value
      .filter((p) => {
        if (autoTranslatedIds.has(p.id)) return false
        const covSrc = String(p.cover_source || '').trim().toLowerCase()
        const checkedAt = Number(p.auth_cover_checked_at || 0)
        const needLocalUpgrade =
          covSrc === 'local' && (!checkedAt || nowSec - checkedAt >= AUTH_COVER_COOLDOWN_SEC)
        return (
          !(p.cover || p.has_cover) ||
          Boolean(p.cover_is_icon) ||
          needLocalUpgrade ||
          !hasRealChineseTitle(p.title_zh)
        )
      })
      .map((p) => p.id)
    if (missingIds.length === 0) return

    autoTranslating = true
    for (const id of missingIds) autoTranslatedIds.add(id)
    try {
      const CHUNK = 4
      const retryWithBing: string[] = []
      const retryNoBing: string[] = []
      const runGroup = async (ids: string[], useBing: boolean, collectRetry: boolean) => {
        const retryBucket = useBing ? retryWithBing : retryNoBing
        for (let i = 0; i < ids.length; i += CHUNK) {
          const batch = ids.slice(i, i + CHUNK)
          try {
            const r = await translateLibraryTitles({
              project_ids: batch,
              force: false,
              use_online_db: true,
              bing_cover_fallback: useBing,
            })
            clearPendingMetadata(batch)
            for (const row of r?.result?.needs_confirm_items || []) pendingById.set(row.project_id, row)
            if (Array.isArray(r?.projects)) {
              deps.setProjects(mergeProjectsInPlace(deps.projects.value, r.projects.filter(p => batch.includes(p.id))))
              if ((r.result?.covers_updated || 0) > 0) deps.bumpCoverRev()
            }
            if (r?.result?.dlsite_bg_upgrade_scheduled) {
              if (bgUpgradeTimer !== null) clearTimeout(bgUpgradeTimer)
              bgUpgradeTimer = setTimeout(() => {
                bgUpgradeTimer = null
                void deps.refreshProjects({ preserveOrder: true }).then(() => deps.bumpCoverRev()).catch(() => {})
              }, 8000)
            }
            const retrySet = new Set(collectRetry && Array.isArray(r?.result?.retryable_ids) ? r.result.retryable_ids : [])
            for (const id of batch) {
              if (retrySet.has(id) && !retryBucket.includes(id)) retryBucket.push(id)
              else if (!retrySet.has(id)) {
                pendingBingFallbackIds.delete(id)
                disabledBingIds.delete(id)
              }
            }
          } catch {
            for (const id of batch) {
              autoTranslatedIds.delete(id)
              pendingBingFallbackIds.delete(id)
              disabledBingIds.delete(id)
            }
          }
        }
      }
      const withBingIds = missingIds.filter((id) => !disabledBingIds.has(id))
      const noBingIds = missingIds.filter((id) => disabledBingIds.has(id))
      if (withBingIds.length > 0) await runGroup(withBingIds, true, true)
      if (noBingIds.length > 0) await runGroup(noBingIds, false, true)
      if (retryWithBing.length > 0 || retryNoBing.length > 0) {
        await new Promise((resolve) => setTimeout(resolve, 1500))
        if (retryWithBing.length > 0) await runGroup(retryWithBing, true, false)
        if (retryNoBing.length > 0) await runGroup(retryNoBing, false, false)
      }
    } finally {
      autoTranslating = false
    }
  }

  return { rememberBingIds, autoResolveMissingTitles }
}
