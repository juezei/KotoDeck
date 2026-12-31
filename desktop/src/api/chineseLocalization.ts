import { apiRequest, type ChineseLocalization, type ChineseLocalizationSource, type ProjectSummary } from './client'

const manualLabels = { official: '官中', community: '精翻', machine: '机翻', unknown: '未知' }
const comparisonLabels = { present: '有中文', absent: '无中文', pending: '待对照', unknown: '中文未知' }

export function chineseLocalizationLabel(value?: ChineseLocalization | null) {
  const state = value?.comparison_state ?? (value?.has_chinese == null ? 'pending' : value.has_chinese ? 'present' : 'absent')
  const tag = value?.manual_source
  return comparisonLabels[state] + (tag ? ' · 手动标记 ' + manualLabels[tag] : '')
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
  data: { manual_source: ChineseLocalizationSource | null; manual_evidence?: string; expected_game_dir: string },
) {
  return requestLocalization<{ localization: ChineseLocalization; project: ProjectSummary }>(projectId, {
    action: 'review', installation_id: installationId, ...data,
  })
}
