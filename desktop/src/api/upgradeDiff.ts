import { apiRequest } from './client'

export type UpgradeDiffCategory = 'reusable' | 'added' | 'changed' | 'obsolete' | 'conflicts'

export interface UpgradeDiffCounts {
  old_unique: number
  new_unique: number
  reusable: number
  added: number
  changed: number
  obsolete: number
  conflicts: number
  need_translate: number
}

export interface UpgradeDiffPreview {
  old_game_dir: string
  new_game_dir: string
  old_engine: string
  new_engine: string
  old_version_preserved: boolean
  counts: UpgradeDiffCounts
  reuse_rate: number | null
  samples: {
    reusable: Array<{ src: string; dst: string; source: string; locked: boolean }>
    added: Array<{ src: string }>
    changed: Array<{ old_src: string; new_src: string; old_dst: string; similarity: number; locked: boolean }>
    obsolete: Array<{ src: string; dst: string; locked: boolean }>
    conflicts: Array<{ src: string; old_src?: string; dst: string; kind: string; reason: string }>
  }
}

export function previewProjectUpgrade(projectId: string, newGameDir: string, sampleLimit = 80) {
  return apiRequest<{ preview: UpgradeDiffPreview }>(
    `/api/projects/${encodeURIComponent(projectId)}/upgrade-preview`,
    {
      method: 'POST',
      body: JSON.stringify({ new_game_dir: newGameDir, sample_limit: sampleLimit }),
    }
  )
}
