import { apiRequest, type ProjectSummary, type TitleCandidate, type TitleProvenance } from './client'
import type { CoverAsset } from './projectCovers'
import type { ReleaseLink, StoreIdentity } from './identityReview'
import { coverSearchBody } from './coverLayout'

export interface MetadataCandidate extends TitleProvenance, Partial<CoverAsset>, StoreIdentity {
  source: 'local' | 'dlsite' | 'bangumi' | 'vndb' | string
  external_id: string
  rj_code?: string
  steam_app_id?: string
  external_ids?: Record<string, string>
  title_zh?: string
  original_title?: string
  canonical_title?: string
  developer?: string
  aliases?: string[]
  sample_covers?: string[]
  release_id?: string
  matched_query?: string
  cover_assets?: CoverAsset[]
  cover_only?: boolean
  cover_lookup_token?: string
  relation?: 'same' | 'uncertain' | 'conflict' | string
  match_score?: number
  reasons?: string[]
}

export function searchProjectMetadata(
  projectId: string,
  payload: { query?: string; rj_code?: string; sources?: string[]; include_cover_channels?: boolean }
) {
  return apiRequest<{
    results: MetadataCandidate[]
    title_candidates?: TitleCandidate[]
    errors: Record<string, string>
    query: string
    rj_code: string
    cover_assets?: CoverAsset[]
    cover_source_errors?: Record<string, string>
    title_source_errors?: Record<string, string>
    community_source_errors?: Record<string, string>
    cover_lookup_token?: string
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-search`, {
    method: 'POST',
    body: coverSearchBody(payload),
  })
}

export function applyProjectMetadata(
  projectId: string,
  payload: MetadataCandidate & { apply_cover?: boolean; apply_title?: boolean }
) {
  return apiRequest<{
    result: { ok: boolean; cover?: string; cover_error?: string }
    project: ProjectSummary
  }>(`/api/projects/${encodeURIComponent(projectId)}/metadata-apply`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function adoptProjectTitle(projectId: string, candidateId: string, titleRevision: string, confirmIdentity: boolean) {
  return apiRequest<{ project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/adopt-title`,
    { method: 'POST', body: JSON.stringify({ candidate_id: candidateId, title_revision: titleRevision, confirm_identity: confirmIdentity }) },
  )
}

export interface LibraryAnalytics {
  year: number
  available_years: number[]
  overview: {
    total_games: number
    total_play_seconds: number
    total_launches: number
    translated_games: number
    chinese_games?: number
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
    body: coverSearchBody(payload),
  })
}

const MOUNTABLE_ENGINES = new Set(['renpy', 'rpgmaker', 'tyrano', 'unity'])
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
  if (MOUNTABLE_ENGINES.has(key)) {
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
  const notice = getMountUnsupportedReason(key)
  const generic = key === 'generic'
  const kirikiri = key === 'kirikiri'
  if (kirikiri || generic || key === 'wolf' || key === 'godot' || key === 'rpgmaker_rgss') {
    return {
      engine: key,
      canStaticExtract: true,
      canMount: false,
      canExportPatch: false,
      canExportMtool: true,
      tier: 'extract_only',
      tierLabel: kirikiri ? '离线提取（实验性）' : generic ? '明文扫描 / OCR' : '离线提取',
      tierTitle: notice,
      pipelineStep4Text: generic
        ? '暂不支持运行期挂载（可尝试通用明文扫描或使用局内 OCR）'
        : '暂不支持运行期挂载（支持离线提取词库或局内 OCR）',
      drawerNotice: notice,
    }
  }
  // 未识别的旧项目与仅 OCR 引擎一样，需先确认引擎才能使用静态能力。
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

const extractionLabels = {
  partial: '已提取部分内容',
  script: '已提取脚本',
  dictionary: '仅提取到词典',
  ocr: '本次仅 OCR',
}

export function getProjectCapabilities(project?: ProjectSummary | null) {
  const caps = getEngineCapabilities(project?.engine)
  const comparisonUnknown = project?.chinese_localization?.comparison_state === 'unknown'
  if (comparisonUnknown && !caps.canMount) {
    caps.drawerNotice = caps.pipelineStep4Text = caps.tierTitle = '当前引擎暂不支持运行期挂载'
  }
  const reason = project?.mount_block_reason
  if (reason) {
    caps.canMount = false
    caps.canExportPatch = false
    caps.tier = 'extract_only'
    caps.tierLabel = '离线提取'
    caps.tierTitle = reason
    caps.drawerNotice = reason
    caps.pipelineStep4Text = reason
  }
  // 旧版的时间、句数和原因可能来自另一安装，只有当前安装的摘要能说明脚本覆盖范围。
  const kirikiri = caps.engine === 'kirikiri'
  const summary = kirikiri ? project?.extraction_summary : undefined
  const wolf = caps.engine === 'wolf' ? project?.wolf_summary : undefined
  return {
    ...caps,
    comparisonUnknown,
    extractionLabel: comparisonUnknown && !project?.total_unique ? '中文未知' : summary ? extractionLabels[summary.state] : kirikiri ? '可尝试提取' : '',
    extractionReason: comparisonUnknown ? '无法确认包内中文情况' : kirikiri ? summary?.reason || '' : wolf?.reason ?? project?.last_extract_reason ?? '',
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
  steamgriddb: 'SteamGridDB',
  bangumi: 'Bangumi',
  vndb: 'VNDB',
  vndb_release: 'VNDB 发行版',
  ymgal: '月幕',
  booth: 'Booth',
  itchio: 'itch.io',
  local: '本地标题图',
  icon: 'EXE 图标',
  bing_cdn: 'Bing 兜底',
  bing_img: 'Bing 兜底',
  remote: '在线封面',
}

export function coverChannelLabel(source: string) {
  if (source === 'local') return '本地'
  if (source === 'bing_img') return 'Bing 搜图'
  return COVER_SOURCE_LABELS[source] || source
}

export function getCoverSourceLabel(
  project?: Pick<ProjectSummary, 'cover' | 'has_cover' | 'cover_source' | 'cover_is_icon' | 'cover_evidence'> | null
): string {
  if (!project || !(project.cover || project.has_cover)) return '无封面'
  const src = String(project.cover_source || '').trim().toLowerCase()
  const evidenceSource = project.cover_evidence?.source?.trim().toLowerCase()
  const channel = src === 'manual' ? evidenceSource : src || evidenceSource
  const artwork = channel === 'vndb' && project.cover_evidence?.release_id ? 'vndb_release' : channel
  if (artwork === 'steamgriddb' || artwork === 'vndb_release') {
    const label = COVER_SOURCE_LABELS[artwork]
    return src === 'manual' ? `手动锁定 · ${label}` : label
  }
  if (src && COVER_SOURCE_LABELS[src]) return COVER_SOURCE_LABELS[src]
  return project.cover_is_icon ? 'EXE 图标' : '本地封面'
}

export function getEngineDisplayName(engine?: string): string {
  const key = (engine || '').trim().toLowerCase()
  const hit = ENGINE_OPTIONS.find((x) => x.key === key)
  return hit ? hit.label : engine?.trim() || '未知引擎'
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
  return getEngineCapabilities(engine).canMount
}

export function getMountUnsupportedReason(engine?: string): string {
  const key = (engine || '').trim().toLowerCase()
  if (key === 'wolf') return 'Wolf RPG 当前仅支持未加密散文件离线提取与词库管理，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'godot') return 'Godot 当前仅支持明文资源离线提取，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'rpgmaker_rgss') return 'RPG Maker XP/VX/VX Ace 当前仅支持离线提取，暂不支持运行期挂载（可使用局内 OCR）'
  if (key === 'kirikiri') return '吉里吉里可尝试离线提取标准 XP3 或散文件中的 KAG 脚本（实验性），支持词典导入、校对、导出与局内 OCR，暂不支持运行期挂载。'
  if (key === 'nscripter') return 'NScripter 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）'
  if (key === 'generic') return '通用本地游戏暂不支持运行期挂载（可尝试明文扫描、切换真实引擎或直接使用局内 OCR）'
  if (!MOUNTABLE_ENGINES.has(key)) return '未识别游戏引擎，无法静态提取或挂载。请重新识别引擎或使用局内 OCR。'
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

export interface ReleaseChoice {
  release_links?: ReleaseLink[]
  release_id: string
  languages: string[]
  site: string
  external_id: string
  title: string
  reason: string
}
export type LocalArt = NonNullable<ProjectSummary['cover_evidence']> & { preview: string }

export function fetchReleases(id: string, choice?: ReleaseChoice) {
  return apiRequest<{ items: ReleaseChoice[]; project?: ProjectSummary }>(
    '/api/projects/' + encodeURIComponent(id) + '/edition-options',
    { method: 'POST', body: JSON.stringify({ choice }) },
  )
}

export function fetchArt(id: string, digest?: string) {
  return apiRequest<{ items: LocalArt[]; project?: ProjectSummary }>(
    '/api/projects/' + encodeURIComponent(id) + '/local-art',
    { method: 'POST', body: JSON.stringify({ digest }) },
  )
}
