import type { ProjectSummary } from './client'

export type WolfLanguage = 'auto' | 'ja' | 'en' | 'ko' | 'zh' | 'unlocalized'
export type WolfSource = 'map' | 'common_event' | 'database' | 'mtool' | 'text' | 'localized'

interface FileCoverage {
  total: number
  scanned: number
  skipped_language?: number
  skipped_size?: number
  skipped_file_limit?: number
  skipped_item_limit?: number
  failed?: number
  truncated?: number
}

export interface WolfSummary {
  source_language?: WolfLanguage
  effective_language?: WolfLanguage
  languages?: Record<string, { total: number; scanned: number; ui_items: number }>
  source_counts?: Partial<Record<WolfSource, number>>
  coverage?: Partial<Record<Exclude<WolfSource, 'localized'>, FileCoverage>>
  unique_sources?: number
  existing_translations?: number
  imported_existing?: number
  skipped_localized?: number
  translation_total?: number
  translation_covered?: number
  untranslated?: number
  wolf_archives?: number
  dialogue_count?: number
  choice_count?: number
  duplicate_positions?: number
  truncated?: boolean
  needs_review?: number
  retained?: boolean
  empty_confirmation?: string
  reason?: string
}

export function wolfTranslationBlock(project?: ProjectSummary) {
  const summary = project?.engine === 'wolf' ? project.wolf_summary : undefined
  if (summary?.retained) return '已保留上次成功的原文快照。请重新选择源语言并重新提取后再翻译。'
  if (summary?.untranslated === 0) return '没有待译原文'
  return ''
}

export function wolfSourceWarning(summary?: WolfSummary) {
  const counts = summary?.source_counts
  if (counts?.mtool && !counts.map && !counts.common_event && !counts.database && !counts.text && !counts.localized) {
    return '仅提取到 MTool 词典，未读到游戏剧情。请先核对词典是否适用，避免重复付费。'
  }
  if (summary?.languages?.zh?.ui_items || summary?.skipped_localized ||
      (summary?.effective_language === 'zh' && counts?.localized)) {
    return '中文目录仅供核对，不送翻。请先检查游戏自带译文，再决定是否翻译其余原文。'
  }
  return ''
}

export function wolfModelActionBlock(project: ProjectSummary) {
  if (project.engine !== 'wolf') return ''
  if (project.wolf_summary?.retained) return wolfTranslationBlock(project)
  return wolfSourceWarning(project.wolf_summary)
}

export function wolfRetranslateBlock(summary?: WolfSummary) {
  const counts = summary?.source_counts
  if (summary?.translation_total === 0) return '没有可重译的原文'
  if (summary?.unique_sources && summary.unique_sources === summary.skipped_localized) return '没有可重译的原文'
  if (summary?.effective_language === 'zh' && counts?.localized &&
      !counts.map && !counts.common_event && !counts.database && !counts.mtool && !counts.text) {
    return '中文目录仅供核对，不送翻。'
  }
  return ''
}
