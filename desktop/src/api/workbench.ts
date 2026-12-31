import { API_BASE, apiRequest, getApiToken, type ProjectSummary } from './client'
import { isTerminalTaskStatus, type TaskItem } from './projects'
import type { ProjectEstimateResponse } from './budgetQueue'
import type { WolfLanguage } from './wolf'

export type UpdateStatus = 'added' | 'changed'
export type TranslationScope = 'missing' | 'full' | UpdateStatus
export interface TranslationOptions extends Record<string, unknown> {
  translation_scope?: TranslationScope
}

export interface DictEntry {
  update_status?: UpdateStatus | ''
  previous_src?: string
  previous_dst?: string
  src: string
  dialogue_text?: string
  dst: string
  locked?: boolean
  source?: string
  speaker?: string
  kind?: string
  scene_label?: string
  origin?: string
  ocr_region?: string
  file?: string
  scene_index?: number
  entry_index?: number
  position_id?: string
  scene_id?: string
  qa_issues?: string[]
  [key: string]: unknown
}

export interface EntriesPage {
  items: DictEntry[]
  total: number
  page: number
  size: number
  roles?: string[]
  speakers?: SpeakerOption[]
  files?: string[]
  [key: string]: unknown
}

export interface SpeakerOption { id: string; label: string; count: number }

export type CharacterField = 'name' | 'zh' | 'style' | 'relations' | 'note' | 'aliases' | 'manual_aliases'

export interface GlossaryItem {
  card_id?: string
  manual_fields?: string[]
  field_conflicts?: Partial<Record<CharacterField, string | string[]>>
  var?: string
  speaker_id?: string
  aliases?: string[]
  manual_aliases?: string[]
  manual_name?: boolean
  previous_edits?: Partial<GlossaryItem>[]
  name: string
  zh: string
  style?: string
  relations?: string
  note?: string
}

export interface ImageOcrLine {
  src: string
  dst: string
  bbox?: number[]
  [key: string]: unknown
}

export interface ImageOcrItem {
  id: string
  rel_path: string
  status?: string
  applied?: boolean
  lines?: ImageOcrLine[]
  [key: string]: unknown
}

export type ExtractionEncoding = 'auto' | 'utf-8' | 'cp932' | 'utf-16-le' | 'utf-16-be'

export type ExtractionOption = ExtractionEncoding | { source_language: WolfLanguage; confirm_empty?: string }

function extractionParams(option?: ExtractionOption) {
  return typeof option === 'string' ? { encoding: option } : option
}

export function extractProject(projectId: string, option?: ExtractionOption) {
  return apiRequest<{ result: Record<string, unknown>; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/extract`,
    { method: 'POST', body: JSON.stringify(extractionParams(option) ?? {}) }
  )
}

export function startTranslate(projectId: string, body: TranslationOptions = {}, signal?: AbortSignal) {
  return apiRequest<{ task_id: string; queue_id?: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/translate`,
    { method: 'POST', signal, body: JSON.stringify(body) }
  )
}

export function undoExtraction(projectId: string, token: string) {
  return apiRequest<{ project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/extract`,
    { method: 'POST', body: JSON.stringify({ undo_token: token }) }
  )
}

export function startProjectExtraction(projectId: string, option?: ExtractionOption, review?: string) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/extract`,
    { method: 'POST', body: JSON.stringify({ background: true, review, ...extractionParams(option) }) }
  )
}

export interface RetryPreview {
  scope: 'task' | 'project'
  installation: string
  preview_token: string
  texts: string[]
  reasons?: Record<string, string>
  estimated: ProjectEstimateResponse['estimated']
}

export function startRetranslate(
  projectId: string,
  source: 'failed',
  extra: { confirmed: true; preview_token: string } & Record<string, unknown>,
): Promise<{ task_id: string }>
export function startRetranslate(projectId: string, source?: 'failed', extra?: Record<string, unknown>): Promise<RetryPreview>
export function startRetranslate(projectId: string, source: 'qa' | 'google', extra?: Record<string, unknown>): Promise<{ task_id: string }>
export function startRetranslate(
  projectId: string,
  source: 'failed' | 'qa' | 'google' = 'failed',
  extra: Record<string, unknown> = {}
) {
  const preview = source === 'failed' && extra.confirmed !== true
  return apiRequest<RetryPreview | { task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/retranslate`,
    { method: 'POST', body: JSON.stringify({ ...extra, source, preview: preview || undefined }) }
  )
}

export function startAutoPipeline(projectId: string, body: TranslationOptions = {}) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/auto-pipeline`,
    { method: 'POST', body: JSON.stringify(body) }
  )
}

export interface QaSummary {
  score: number
  grade: string
  total_unique: number
  total_checked: number
  missing: number
  total_issues: number
  coverage_pct: number
  manual_locked_count: number
  manual_locked_pct: number
  validate_error_pct: number
  residual_foreign_pct: number
  consistency_issue_pct: number
  anomaly_pct: number
}

export interface QaReport {
  counts: Record<string, number>
  total_checked: number
  summary?: QaSummary | null
  issues?: Array<{ category: string; src: string; dst: string; detail: string }>
}

export interface ReplaceRule {
  src: string
  dst: string
  regex?: boolean
  once?: boolean
}

export interface ProjectRules {
  pre_replace: ReplaceRule[]
  post_replace: ReplaceRule[]
  dnt: string[]
  conditional?: Array<Record<string, unknown>>
}

export function runProjectQa(projectId: string) {
  return apiRequest<QaReport>(
    `/api/projects/${encodeURIComponent(projectId)}/qa`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function fetchQaReport(projectId: string, limit = 50) {
  return apiRequest<QaReport>(
    `/api/projects/${encodeURIComponent(projectId)}/qa-issues?limit=${limit}`
  )
}

export function fetchRules(projectId: string) {
  return apiRequest<{ rules: ProjectRules }>(
    `/api/projects/${encodeURIComponent(projectId)}/rules`
  )
}

export function saveRules(projectId: string, rules: ProjectRules) {
  return apiRequest<{ rules: ProjectRules }>(
    `/api/projects/${encodeURIComponent(projectId)}/rules`,
    { method: 'POST', body: JSON.stringify({ rules }) }
  )
}

export function saveContextOverride(
  projectId: string,
  payload: {
    src: string
    dst: string
    speaker?: string
    scene_id?: string
    prev_src?: string
    next_src?: string
    context_hash?: string
    locked?: boolean
  }
) {
  return apiRequest<{ ok: boolean; written: number }>(
    `/api/projects/${encodeURIComponent(projectId)}/context-cache`,
    { method: 'POST', body: JSON.stringify({ op: 'upsert', ...payload, locked: payload.locked ?? true }) }
  )
}

export function deleteContextOverride(projectId: string, contextHash: string) {
  return apiRequest<{ ok: boolean; context_hash: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/context-cache`,
    { method: 'POST', body: JSON.stringify({ op: 'delete', context_hash: contextHash }) }
  )
}

export function fetchEntries(
  projectId: string,
  params: { q?: string; filter?: string; update_status?: UpdateStatus; file?: string; role?: string; speaker_id?: string; kind?: string; scene?: string; positions?: boolean; page?: number; size?: number }
) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.filter) qs.set('filter', params.filter)
  if (params.update_status) qs.set('update_status', params.update_status)
  if (params.file) qs.set('file', params.file)
  if (params.role) qs.set('role', params.role)
  if (params.speaker_id) qs.set('speaker_id', params.speaker_id)
  if (params.kind) qs.set('kind', params.kind)
  if (params.scene) qs.set('scene', params.scene)
  if (params.positions) qs.set('positions', '1')
  qs.set('page', String(params.page || 1))
  qs.set('size', String(params.size || 50))
  return apiRequest<EntriesPage>(
    `/api/projects/${encodeURIComponent(projectId)}/entries?${qs.toString()}`
  )
}

export function saveOverrideEntry(projectId: string, src: string, dst: string) {
  return apiRequest<{ ok: boolean; src: string; dst: string; locked: boolean; project?: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/live-override`,
    { method: 'POST', body: JSON.stringify({ src, dst }) }
  )
}

export interface BatchReplaceResult {
  ok: boolean
  dry_run: boolean
  matched: number
  replaced: number
  skipped_locked: number
  skipped_invalid: number
  samples: Array<{ src: string; before: string; after: string; locked: boolean }>
}

export function batchReplaceTranslations(
  projectId: string,
  payload: {
    find: string
    replace: string
    dry_run?: boolean
    include_locked?: boolean
    case_sensitive?: boolean
  }
) {
  return apiRequest<{ result: BatchReplaceResult; project?: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/batch-replace`,
    { method: 'POST', body: JSON.stringify(payload) }
  )
}

export function retranslateSingleLine(projectId: string, src: string, oldDst = '', kind?: 'proofread', installationId?: string) {
  return apiRequest<{ ok: boolean; src: string; dst: string; project?: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/live-retranslate`,
    { method: 'POST', body: JSON.stringify({ src, old_dst: oldDst, prompt_kind: kind, installation_id: installationId }) }
  )
}

export function exportReviewCsv(projectId: string) {
  return apiRequest<{ result: { csv: string; rows: number } }>(
    `/api/projects/${encodeURIComponent(projectId)}/export-csv`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function importReviewCsv(projectId: string, path: string) {
  return apiRequest<{ result: Record<string, unknown>; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-csv`,
    { method: 'POST', body: JSON.stringify({ path }) }
  )
}

export function fetchGlossary(projectId: string) {
  return apiRequest<{ glossary: GlossaryItem[]; revision?: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/glossary`
  )
}

export function saveGlossary(projectId: string, glossary: GlossaryItem[], revision?: string) {
  return apiRequest<{ result: { saved: number }; glossary?: GlossaryItem[]; revision?: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/glossary`,
    { method: 'POST', body: JSON.stringify({ glossary, revision }) }
  )
}

export function buildProjectProfiles(projectId: string, force = false) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/profiles`,
    { method: 'POST', body: JSON.stringify({ force }) }
  )
}

export function fetchTerms(projectId: string) {
  return apiRequest<{ terms: Record<string, string> }>(
    `/api/projects/${encodeURIComponent(projectId)}/terms`
  )
}

export function saveTerms(projectId: string, terms: Record<string, string>) {
  return apiRequest<{ result: { saved: number } }>(
    `/api/projects/${encodeURIComponent(projectId)}/terms`,
    { method: 'POST', body: JSON.stringify({ terms }) }
  )
}

export function extractProjectTerms(projectId: string) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/extract-terms`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function fetchProjectImages(projectId: string) {
  return apiRequest<{ items: ImageOcrItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/images`
  )
}

export function scanProjectImages(projectId: string, scope = 'ui') {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/images-scan`,
    { method: 'POST', body: JSON.stringify({ scope }) }
  )
}

export function translateProjectImages(projectId: string, ids?: string[]) {
  return apiRequest<{ task_id: string }>(
    `/api/projects/${encodeURIComponent(projectId)}/images-translate`,
    { method: 'POST', body: JSON.stringify(ids ? { ids } : {}) }
  )
}

export function updateSingleImage(projectId: string, id: string, lines: ImageOcrLine[]) {
  return apiRequest<{ item: ImageOcrItem }>(
    `/api/projects/${encodeURIComponent(projectId)}/image-update`,
    { method: 'POST', body: JSON.stringify({ id, lines }) }
  )
}

export function getImageFileUrl(projectId: string, imageId: string, kind: 'orig' | 'preview' = 'orig'): string {
  const qs = new URLSearchParams({ id: imageId, kind, token: getApiToken() })
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/image-file?${qs.toString()}`
}

export interface TranslationExportResult extends Record<string, unknown> {
  out?: string
  path?: string
  zip_path?: string
  entries_count?: number
  matched_extracted_count?: number
  extra_entries_count?: number
  untranslated_count?: number
  entries?: number
  count?: number
  total?: number
  translated?: number
}

export function exportStandalonePatch(projectId: string) {
  return apiRequest<{ result: TranslationExportResult }>(
    `/api/projects/${encodeURIComponent(projectId)}/export-patch`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function exportRenpyTl(projectId: string, lang = 'schinese') {
  return apiRequest<{ result: TranslationExportResult }>(
    `/api/projects/${encodeURIComponent(projectId)}/export-renpy-tl`,
    { method: 'POST', body: JSON.stringify({ lang }) }
  )
}

export function exportNtpack(projectId: string) {
  return apiRequest<{ result: TranslationExportResult }>(
    `/api/projects/${encodeURIComponent(projectId)}/export-ntpack`,
    { method: 'POST', body: JSON.stringify({}) }
  )
}

export function importNtpack(projectId: string, path: string, mode: 'merge' | 'overwrite' | 'restore' = 'merge', confirmRestore = false) {
  return apiRequest<{ result: Record<string, unknown>; project: ProjectSummary }>(
    `/api/projects/${encodeURIComponent(projectId)}/import-ntpack`,
    { method: 'POST', body: JSON.stringify({ path, mode, confirm_restore: confirmRestore }) }
  )
}

export function exportMtool(projectId: string, body: { include_empty?: boolean; out_path?: string; template_path?: string } = {}) {
  return apiRequest<{ result: TranslationExportResult }>(
    `/api/projects/${encodeURIComponent(projectId)}/export-mtool`,
    { method: 'POST', body: JSON.stringify(body) }
  )
}

export function openProjectDir(projectId: string, which: 'game' | 'project' | 'save' = 'game') {
  return apiRequest<{ result: { opened: string } }>(
    `/api/projects/${encodeURIComponent(projectId)}/open-dir`,
    { method: 'POST', body: JSON.stringify({ which }) }
  )
}

/** 订阅后台任务 SSE 流，自动在任务结束时关闭 */
export function subscribeTaskStream(
  taskId: string,
  onUpdate: (task: TaskItem) => void,
  onDone?: (task: TaskItem) => void
): () => void {
  const url = `${API_BASE}/api/tasks/${encodeURIComponent(taskId)}/stream?token=${encodeURIComponent(getApiToken())}`
  const es = new EventSource(url)
  es.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data) as TaskItem
      onUpdate(data)
      if (isTerminalTaskStatus(data.status)) {
        es.close()
        onDone?.(data)
      }
    } catch {
      // ignore malformed frames
    }
  }
  es.onerror = () => {
    es.close()
  }
  return () => es.close()
}
