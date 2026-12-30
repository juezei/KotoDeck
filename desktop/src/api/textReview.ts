import { apiRequest } from './client'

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
