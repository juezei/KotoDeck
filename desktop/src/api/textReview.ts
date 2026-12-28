import { apiRequest, type ProjectSummary } from './client'

export interface Observation {
  text: string
  action: string
  source: string
  region: string
  count: number
  similar: string
  review: boolean
}

export function readObservations(id: string, offset: number, installation?: string, row?: Observation) {
  return apiRequest<{ items: Observation[]; total: number; installation: string; project?: ProjectSummary }>(
    '/api/projects/' + encodeURIComponent(id) + '/runtime-observations',
    { method: 'POST', body: JSON.stringify({ offset, installation, confirm: row?.text, region: row?.region }) },
  )
}

export function readRenpyScripts(id: string) {
  return apiRequest<{ files: { file: string; lines: number; sample: string }[]; total: number; characters: number }>(
    '/api/projects/' + encodeURIComponent(id) + '/preview-script', { method: 'POST', body: '{}' },
  )
}

export interface ScriptPreview {
  segments?: unknown[]
  rows: {sequence: number; label: string; line: number; role: string; text: string; boundary: string}[]
  actors: Record<string, number>
  labels: number
  associated_labels?: number
  unassociated_labels?: number
  unique: number
  archives: string[]
  failed_lines: number[]
  command_lines: number[]
}

export function previewScript(id: string) {
  return apiRequest<ScriptPreview>('/api/projects/' + encodeURIComponent(id) + '/preview-script', { method: 'POST', body: '{}' })
}
