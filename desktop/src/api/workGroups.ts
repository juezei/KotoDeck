import { apiRequest, type ProjectSummary } from './client'

export interface WorkCard extends ProjectSummary {
  work_group_warning?: string
  work_group_owner_id?: string
}

export function visibleWorkCards(matching: WorkCard[], projects: WorkCard[]) {
  const matches = new Set(matching.map(project => project.id))
  const primaries = new Set(projects
    .filter(project => project.work_group_id === project.id && !project.work_group_warning && matches.has(project.id))
    .map(project => project.id))
  // A member-only search must open that installation's own workbench.
  return matching.filter(project => !project.work_group_id || project.work_group_id === project.id ||
    project.work_group_warning || !primaries.has(project.work_group_id))
}

export interface WorkGroupProject {
  id: string
  name: string
  installations: Array<{ path: string; version: string }>
  ids: Record<string, string[]>
}

export interface WorkGroupPreview {
  primary: WorkGroupProject
  members: WorkGroupProject[]
  candidates: Array<WorkGroupProject & { evidence: string; conflicts: string[] }>
  conflicts: string[]
  token: string
}

function request<T>(body: object) {
  return apiRequest<T>('/api/library/work-groups', { method: 'POST', body: JSON.stringify(body) })
}

export const previewWorkGroup = (primary_id: string, source_ids: string[] = []) =>
  request<WorkGroupPreview>({ action: 'preview', primary_id, source_ids })

export const applyWorkGroup = (primary_id: string, source_ids: string[], token: string) =>
  request<{ linked: boolean }>({ action: 'apply', primary_id, source_ids, token })

export const unlinkWorkGroup = (primary_id: string) =>
  request<{ linked: boolean }>({ action: 'unlink', primary_id })
