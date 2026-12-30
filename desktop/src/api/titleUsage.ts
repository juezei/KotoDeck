import { apiRequest, type ProjectSummary, type TitleUsageEvidence } from './client'

export function updateTitleUsage(
  project: ProjectSummary, candidateId: string,
  change: { evidence: TitleUsageEvidence } | { remove_url: string },
) {
  return apiRequest<{ project: ProjectSummary }>(
    '/api/projects/' + encodeURIComponent(project.id) + '/title-usage',
    { method: 'POST', body: JSON.stringify({
      candidate_id: candidateId, title_revision: project.title_zh_revision || '', confirm_identity: true, ...change,
    }) },
  )
}
