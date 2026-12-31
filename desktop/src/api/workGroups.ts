import { apiRequest, type ProjectSummary } from './client'

export function visibleWorkCards(matching: ProjectSummary[], projects: ProjectSummary[]) {
  const byId = new Map(projects.map(project => [project.id, project]))
  const visible = new Map<string, ProjectSummary>()
  for (const project of matching) {
    const card = byId.get(project.work_group_id || '') || project
    visible.set(card.id, card)
  }
  return Array.from(visible.values())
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
