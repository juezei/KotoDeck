import { apiRequest, type ProjectSummary } from './client'

export interface MetadataCandidate {
  source: 'local' | 'dlsite' | 'bangumi' | 'vndb' | string
  external_id: string
  rj_code?: string
  steam_app_id?: string
  title_zh?: string
  original_title?: string
  canonical_title?: string
  developer?: string
  aliases?: string[]
  cover_url?: string
  sample_covers?: string[]
  relation?: 'same' | 'uncertain' | 'conflict' | string
  match_score?: number
}

export function searchProjectMetadata(
  projectId: string,
  payload: { query?: string; rj_code?: string; sources?: string[] }
) {
  return apiRequest<{
    results: MetadataCandidate[]
    errors: Record<string, string>
    query: string
    rj_code: string
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-search`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function applyProjectMetadata(
  projectId: string,
  payload: MetadataCandidate & { apply_cover?: boolean }
) {
  return apiRequest<{
    result: { ok: boolean; cover?: string; cover_error?: string }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-apply`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface LibraryAnalytics {
  year: number
  available_years: number[]
  overview: {
    total_games: number
    total_play_seconds: number
    total_launches: number
    translated_games: number
    official_zh_games?: number
    mounted_games?: number
    dict_translated_games?: number
    covered_games: number
    missing_meta_games: number
    active_days: number
    longest_streak: number
    peak_day: string
    peak_day_seconds: number
  }
  status_counts: Record<string, number>
  engine_counts: Record<string, number>
  top_played: Array<{
    id: string
    title: string
    original_title: string
    engine: string
    play_seconds: number
    launch_count: number
    play_status: string
    last_played_at: number
    has_cover: boolean
    cover_url: string
  }>
  heatmap: Array<{
    date: string
    seconds: number
    level: number
  }>
}

export function fetchLibraryAnalytics(year?: number) {
  const qs = year ? `?year=${encodeURIComponent(String(year))}` : ''
  return apiRequest<LibraryAnalytics>(`/api/library/analytics${qs}`)
}

export function startBatchScrape(payload: {
  only_missing?: boolean
  apply_cover?: boolean
  sources?: string[]
  project_ids?: string[]
} = {}) {
  return apiRequest<{ task_id: string }>('/api/library/batch-scrape', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

const NON_MOUNTABLE_ENGINES = new Set([
  'generic', 'wolf', 'godot', 'rpgmaker_rgss', 'kirikiri', 'nscripter',
])
export type EngineSupportTier = 'full' | 'extract_only' | 'ocr_only'

export interface EngineCapabilities {
  engine: string
  canStaticExtract: boolean
  canMount: boolean
  canExportPatch: boolean
  canExportMtool: boolean
  tier: EngineSupportTier
  tierLabel: string
  tierTitle: string
  pipelineStep4Text: string
  drawerNotice: string
}

export function getEngineCapabilities(engine?: string): EngineCapabilities {
  const key = (engine || '').trim().toLowerCase()
  const canMount = Boolean(key) && !NON_MOUNTABLE_ENGINES.has(key)
  if (canMount) {
    return {
      engine: key,
      canStaticExtract: true,
      canMount: true,
      canExportPatch: true,
      canExportMtool: true,
      tier: 'full',
      tierLabel: '可挂载',
      tierTitle: '支持静态提取、离线翻译与非侵入式运行期挂载',
      pipelineStep4Text: '尚未挂载',
      drawerNotice: '',
    }
  }
  if (key === 'kirikiri') {
    const notice = '吉里吉里 (Kirikiri/KAG) 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）'
    return {
      engine: key,
      canStaticExtract: false,
      canMount: false,
      canExportPatch: false,
      canExportMtool: false,
      tier: 'ocr_only',
      tierLabel: '仅 OCR',
      tierTitle: notice,
      pipelineStep4Text: '暂不支持静态提取与运行期挂载（建议使用局内 OCR）',
      drawerNotice: notice,
    }
  }
  if (key === 'nscripter') {
    const notice = 'NScripter 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）'
    return {
      engine: key,
      canStaticExtract: false,
      canMount: false,
      canExportPatch: false,
      canExportMtool: false,
      tier: 'ocr_only',
      tierLabel: '仅 OCR',
      tierTitle: notice,
      pipelineStep4Text: '暂不支持静态提取与运行期挂载（建议使用局内 OCR）',
      drawerNotice: notice,
    }
  }
  if (key === 'wolf' || key === 'godot' || key === 'rpgmaker_rgss') {
    const notice = getMountUnsupportedReason(key)
    return {
      engine: key,
      canStaticExtract: true,
      canMount: false,
      canExportPatch: false,
      canExportMtool: false,
      tier: 'extract_only',
      tierLabel: '离线提取',
      tierTitle: notice,
      pipelineStep4Text: '暂不支持运行期挂载（支持离线提取词库或局内 OCR）',
      drawerNotice: notice,
    }
  }
  const genericNotice = '通用本地游戏暂不支持运行期挂载（可尝试明文扫描、手动切换真实引擎或直接使用局内 OCR）'
  return {
    engine: key || 'generic',
    canStaticExtract: true,
    canMount: false,
    canExportPatch: false,
    canExportMtool: true,
    tier: 'ocr_only',
    tierLabel: '仅 OCR',
    tierTitle: genericNotice,
    pipelineStep4Text: '暂不支持运行期挂载（可尝试通用明文扫描或使用局内 OCR）',
    drawerNotice: genericNotice,
  }
}

export function isEngineStaticExtractSupported(engine?: string): boolean {
  return getEngineCapabilities(engine).canStaticExtract
}

export function isEngineMtoolExportSupported(engine?: string): boolean {
  return getEngineCapabilities(engine).canExportMtool
}

export const ENGINE_OPTIONS = [
  { key: 'renpy', label: "Ren'Py" },
  { key: 'rpgmaker', label: 'RPG Maker MV/MZ' },
  { key: 'rpgmaker_rgss', label: 'RPG Maker XP/VX/Ace (RGSS)' },
  { key: 'tyrano', label: 'TyranoScript' },
  { key: 'unity', label: 'Unity (BepInEx/XUnity)' },
  { key: 'godot', label: 'Godot' },
  { key: 'wolf', label: 'Wolf RPG Editor' },
  { key: 'kirikiri', label: '吉里吉里 (Kirikiri/KAG)' },
  { key: 'nscripter', label: 'NScripter / ONScripter' },
  { key: 'generic', label: '通用本地游戏 (Generic)' },
] as const

const COVER_SOURCE_LABELS: Record<string, string> = {
  manual: '手动锁定',
  dlsite: 'DLsite',
  steam: 'Steam',
  bangumi: 'Bangumi',
  vndb: 'VNDB',
  ymgal: '月幕',
  booth: 'Booth',
  itchio: 'itch.io',
  local: '本地标题图',
  icon: 'EXE 图标',
  bing_cdn: 'Bing 兜底',
  bing_img: 'Bing 兜底',
  remote: '在线封面',
}

export function getCoverSourceLabel(
  project?: Pick<ProjectSummary, 'cover' | 'has_cover' | 'cover_source' | 'cover_is_icon'> | null
): string {
  if (!project || !(project.cover || project.has_cover)) return '无封面'
  const src = String(project.cover_source || '').trim().toLowerCase()
  if (src && COVER_SOURCE_LABELS[src]) return COVER_SOURCE_LABELS[src]
  return project.cover_is_icon ? 'EXE 图标' : '本地封面'
}

export function getEngineDisplayName(engine?: string): string {
  const key = (engine || '').trim().toLowerCase()
  const hit = ENGINE_OPTIONS.find((x) => x.key === key)
  return hit ? hit.label : engine || 'unknown'
}

export function redetectProjectEngine(projectId: string) {
  return apiRequest<{
    result: {
      previous_engine: string
      detected_engine: string
      display_name: string
      changed: boolean
      game_dir: string
    }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/redetect-engine`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
}

export function isEngineMountSupported(engine?: string): boolean {
  const key = (engine || '').trim().toLowerCase()
  return Boolean(key) && !NON_MOUNTABLE_ENGINES.has(key)
}

export function getMountUnsupportedReason(engine?: string): string {
  const key = (engine || '').trim().toLowerCase()
  if (key === 'wolf') return 'Wolf RPG 当前仅支持未加密散文件离线提取与词库管理，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'godot') return 'Godot 当前仅支持明文资源离线提取，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'rpgmaker_rgss') return 'RPG Maker XP/VX/VX Ace 当前仅支持离线提取，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'kirikiri') return '吉里吉里 (Kirikiri/KAG) 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）'
  if (key === 'nscripter') return 'NScripter 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）'
  if (key === 'generic') return '通用本地游戏暂不支持运行期挂载（可尝试明文扫描、切换真实引擎或直接使用局内 OCR）'
  return '当前引擎暂不支持运行期自动挂载（可使用局内 OCR）'
}

export function describeMountResponse(
  res: { result?: unknown; project?: ProjectSummary },
  wasInstalled: boolean,
  engine?: string
): { kind: 'success' | 'info'; message: string } {
  const result = (res.result && typeof res.result === 'object' ? res.result : undefined) as
    | Record<string, unknown>
    | undefined
  if (result?.skipped) {
    const reason = String(result.reason || '').trim()
    return {
      kind: 'info',
      message: reason || (wasInstalled ? '当前引擎无需卸载挂载' : getMountUnsupportedReason(engine)),
    }
  }
  if (res.project?.hook_installed) {
    const warn = [result?.compat_warning, result?.bepinex_warning, result?.font_warning]
      .map((x) => String(x || '').trim())
      .filter(Boolean)
      .join('；')
    return warn
      ? { kind: 'info', message: `已挂载非侵入式汉化补丁（${warn}）` }
      : { kind: 'success', message: '已挂载非侵入式汉化补丁' }
  }
  if (wasInstalled) {
    return { kind: 'success', message: '已零残留卸载还原' }
  }
  const fallback = String(result?.reason || '').trim()
  return { kind: 'info', message: fallback || '未完成挂载，请检查游戏目录或引擎环境' }
}
