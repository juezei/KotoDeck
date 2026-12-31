import { apiRequest } from './client'
import type { SpeakerOption } from './workbench'

export interface SceneSummary {
  chapter?: string | null
  map_id?: number
  event_id?: number
  page?: number | null
  event_name?: string | null
  index: number
  id: string
  file: string
  label: string
  directory_label?: string | null
  total: number
  translated: number
  qa_count: number
}

export interface SceneEntry {
  literal?: boolean
  dialogue_text?: string | null
  speaker_id?: string | null
  actor_filter?: string
  display_group?: string | null
  scene?: SceneSummary
  origin?: string
  ocr_region?: string
  position?: number | string
  sequence?: number
  file?: string
  branch?: string
  kind?: string
  speaker_raw?: string
  index: number
  id: string
  speaker: string
  type: string
  src: string
  prev_src: string
  next_src: string
  dst: string
  global_dst: string
  context_dst: string
  context_hash: string
  has_context_override: boolean
  locked: boolean
  qa_detail: string
}

export interface SceneTarget {
  scene: number
  entry: number
  sceneId?: string
  positionId?: string
}

export interface SceneFilters {
  speaker_id: string
  kind: string
  origin: string
  status: string
}

export interface ScenePage {
  scene: SceneSummary | null
  items: SceneEntry[]
  total: number
  page: number
  pages: number
  located_index?: number | null
}

function sceneQuery(params: Record<string, string | number | boolean | undefined>) {
  const qs = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value || value === 0) qs.set(key, String(value))
  }
  return qs.toString()
}

export function fetchProjectScenes(projectId: string, params: Omit<Partial<SceneFilters>, 'status'> & {
  q?: string; page: number; size: number; installation_id?: string; locate_scene?: string; locate_index?: number; locate_position?: string
}) {
  return apiRequest<{ total: number; page: number; size: number; speakers?: SpeakerOption[]; scenes: SceneSummary[]; located_index?: number | null }>(
    '/api/projects/' + encodeURIComponent(projectId) + '/scenes?' + sceneQuery(params),
  )
}

export function fetchSceneEntries(projectId: string, sceneIndex: number, params: Partial<SceneFilters> & {
  q?: string; only_issues?: boolean; page: number; size: number; scene_id?: string; installation_id?: string
  position_id?: string; entry_index?: number; actor_scenes?: boolean; scene_search?: string; reading?: boolean
}) {
  return apiRequest<ScenePage>(
    '/api/projects/' + encodeURIComponent(projectId) + '/scene-entries?' + sceneQuery({ scene_index: sceneIndex, ...params }),
  )
}
