import { apiRequest, type ChineseLocalization, type InstallationItem, type ProjectSummary } from './client'

export function chineseLocalizationLabel(value?: ChineseLocalization | null) {
  if (value?.has_chinese === false) return '未检出中文'
  if (!value?.has_chinese) return '中文待核验'
  if (value.verified && value.source === 'official') return '已核验官中'
  if (value.verified && value.source === 'community') return '社区汉化'
  if (value.source === 'machine') return '内置机翻'
  return '含中文·来源未知'
}

export function verifiedOfficial(value?: ChineseLocalization | null) {
  return value?.has_chinese === true && value.verified && value.source === 'official'
}

export function upgradeInstallation(project: ProjectSummary, directory: string): InstallationItem | undefined {
  const normalize = (path: string) => path.trim().replaceAll('\\', '/').replace(/\/+$/, '').toLowerCase()
  return project.installations?.find(item => normalize(item.game_dir) === normalize(directory))
}

interface LocalizationPreview {
  rows: { src: string; dst: string; cached: string; file: string; line?: number; machine?: boolean }[]
  has_more: boolean
  reason: string
  offset: number
  limit: number
}

function requestLocalization<T>(projectId: string, body: object) {
  return apiRequest<T>(
    '/api/projects/' + encodeURIComponent(projectId) + '/chinese-localization',
    { method: 'POST', body: JSON.stringify(body) },
  )
}

export function previewChineseTranslations(projectId: string, installationId: string, offset: number) {
  return requestLocalization<LocalizationPreview>(projectId, { installation_id: installationId, offset })
}

export function reviewChineseLocalization(
  projectId: string,
  installationId: string,
  data: Pick<ChineseLocalization, 'has_chinese' | 'source'> & { evidence: string; expected_game_dir: string },
) {
  return requestLocalization<{ project: ProjectSummary }>(projectId, {
    action: 'review', installation_id: installationId, ...data,
  })
}
