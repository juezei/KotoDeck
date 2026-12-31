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

export function mergeProjectTitle(current: ProjectSummary, incoming: ProjectSummary): ProjectSummary {
  if (incoming.work_group_id === undefined && current.work_group_id) {
    incoming = { ...incoming, work_group_id: current.work_group_id }
  }
  const revision = current.title_zh_revision || ''
  const nextRevision = incoming.title_zh_revision || ''
  const isNewer = revision.length > nextRevision.length ||
    (revision.length === nextRevision.length && revision > nextRevision)
  if (!isNewer) return incoming

  const { title_zh, title_zh_kind, title_zh_source, title_zh_evidence, title_zh_locale,
    title_zh_confirmed, title_zh_revision, title_machine_review } = current
  const sameScope = (current.active_installation_id || current.game_dir) ===
    (incoming.active_installation_id || incoming.game_dir) && (current.release_id || '') === (incoming.release_id || '')
  return { ...incoming, title_zh, title_zh_kind, title_zh_source, title_zh_evidence, title_zh_locale,
    title_zh_confirmed, title_zh_revision, title_machine_review,
    ...(sameScope && current.title_candidates !== undefined ? { title_candidates: current.title_candidates } : {}) }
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
      const project = mergeProjectTitle(cur, next)
      // Partial metadata results can arrive after a manual change in the same second.
      // Explicit edits use upsertProject and a full refresh reads the authoritative state.
      if (!opts?.dropMissing && (cur.cover_manually_cleared || cur.cover_source === 'manual_cleared' ||
          (cur.cover_source === 'manual' && (cur.has_cover || cur.cover)))) {
        const { cover, has_cover, cover_source, cover_manually_cleared, cover_is_icon, cover_evidence } = cur
        merged.push({ ...project, cover, has_cover, cover_source, cover_manually_cleared, cover_is_icon, cover_evidence })
      } else {
        merged.push(project)
      }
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
  mergeProjects: (list: ProjectSummary[]) => void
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
    const isCoverCleared = (p: ProjectSummary) => p.cover_manually_cleared || p.cover_source === 'manual_cleared'
    const needsMetadata = (p: ProjectSummary) => {
      const covSrc = String(p.cover_source || '').trim().toLowerCase()
      const checkedAt = Number(p.auth_cover_checked_at || 0)
      const needLocalUpgrade = covSrc === 'local' && (!checkedAt || nowSec - checkedAt >= AUTH_COVER_COOLDOWN_SEC)
      const needsCover = !isCoverCleared(p) && (!(p.cover || p.has_cover) || p.cover_is_icon || needLocalUpgrade)
      const needsTitle = !p.title_zh_confirmed && !p.title_machine_review && !hasRealChineseTitle(p.title_zh)
      return needsCover || needsTitle
    }
    const missingIds = deps.projects.value.filter(p => !autoTranslatedIds.has(p.id) && needsMetadata(p)).map(p => p.id)
    if (missingIds.length === 0) return

    autoTranslating = true
    for (const id of missingIds) autoTranslatedIds.add(id)
    try {
      const CHUNK = 4
      const retryIds = new Set<string>()
      const runBatches = async (ids: string[], collectRetry: boolean) => {
        const waiting = new Set(ids)
        while (waiting.size > 0) {
          const ready = deps.projects.value.filter(p => waiting.has(p.id) && needsMetadata(p))
          if (ready.length === 0) break
          const canUseBing = (p: ProjectSummary) => !isCoverCleared(p) && !disabledBingIds.has(p.id)
          const useBing = ready.some(canUseBing)
          const batch = ready.filter(p => canUseBing(p) === useBing).slice(0, CHUNK).map(p => p.id)
          for (const id of batch) waiting.delete(id)
          try {
            const r = await translateLibraryTitles({
              project_ids: batch,
              only_requested_projects: true,
              force: false,
              use_online_db: true,
              bing_cover_fallback: useBing,
            })
            clearPendingMetadata(batch)
            for (const row of r?.result?.needs_confirm_items || []) pendingById.set(row.project_id, row)
            if (Array.isArray(r?.projects)) {
              const liveIds = new Set(deps.projects.value.map(p => p.id))
              deps.mergeProjects(r.projects.filter(p => batch.includes(p.id) && liveIds.has(p.id)))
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
              if (retrySet.has(id)) retryIds.add(id)
              else {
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
        for (const id of waiting) autoTranslatedIds.delete(id)
      }
      await runBatches(missingIds, true)
      if (retryIds.size > 0) {
        await new Promise((resolve) => setTimeout(resolve, 1500))
        await runBatches([...retryIds], false)
      }
    } finally {
      autoTranslating = false
    }
  }

  return { rememberBingIds, autoResolveMissingTitles }
}
