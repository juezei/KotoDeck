import type { TitleCandidate } from '@/api/client'
import { foldZhVariants } from './zhSearchNormalize'

export const titleRegions: Record<string, string> = {
  'zh-Hans': '简体中文', 'zh-Hant': '繁體中文', 'zh-CN': '中国大陆', 'zh-TW': '台湾',
  'zh-HK': '香港', 'zh-MO': '澳门', 'zh-SG': '新加坡',
}

function script(locale: string) {
  if (['zh-cn', 'zh-sg', 'zh-hans'].includes(locale)) return 'zh-Hans'
  if (['zh-tw', 'zh-hk', 'zh-mo', 'zh-hant'].includes(locale)) return 'zh-Hant'
  return ''
}

function regionScore(locale: string, preference: string) {
  if (!preference) return 0
  const actual = locale.toLowerCase().replace('_', '-')
  const wanted = preference.toLowerCase()
  if (actual === wanted) return 2
  return script(actual) && script(actual) === script(wanted) ? 1 : 0
}

function comparisonKey(value: string) {
  return foldZhVariants(value).replaceAll('湯', '汤').toLowerCase().replace(/[\s\p{P}]/gu, '')
}

const catalogHosts: Record<string, string> = { bangumi: 'bgm.tv', vndb: 'vndb.org', ymgal: 'ymgal.games' }

function publisher(url: string) {
  try {
    const host = new URL(url).hostname.replace(/^(www|m)\./, '').replace(/\.$/, '')
    return ['chii.in', 'bangumi.tv'].includes(host) ? 'bgm.tv' : host
  } catch {
    return ''
  }
}

function summarize(group: TitleCandidate[]) {
  const catalog = new Set<string>()
  const origins = new Set<string>()
  const quotes = new Set<string>()
  for (const item of group) {
    const site = catalogHosts[item.source]
    if (site && item.external_id && !item.external_id.startsWith('work_')) catalog.add(site)
    for (const evidence of item.usage_evidence || []) {
      const origin = publisher(evidence.origin_url || evidence.url || '')
      const quote = comparisonKey(evidence.excerpt || '')
      if (!origin || !quote || quotes.has(quote)) continue
      quotes.add(quote)
      origins.add(origin)
    }
  }
  const independent = new Set([...catalog, ...origins]).size
  const description = origins.size && independent >= 2 ? '社区惯用名候选' : '社区候选'
  return [description, '独立出处 ' + independent, '实际用法 ' + origins.size].join(' · ')
}

export function rankCommunityTitles(items: TitleCandidate[], preference: string) {
  const groups = new Map<string, TitleCandidate[]>()
  const community = items.filter(item => item.kind === 'community' && item.relation !== 'conflict')
  const scores = new Map<string, number>()
  for (const item of community) {
    // Only combine editions for which the matcher or the user established identity.
    const verified = item.relation === 'same' || item.confirmed || item.usage_evidence?.length
    const key = verified && (item.edition || item.release_id) ? JSON.stringify([item.searched_release_id || '', item.release_id,
      comparisonKey(item.edition), comparisonKey(item.text)]) : item.id
    const group = groups.get(key) || []
    group.push(item)
    groups.set(key, group)
    const usage = (item.usage_evidence || []).map(row => regionScore(row.locale || '', preference))
    scores.set(item.id, Math.max(0, ...usage) * 3 + regionScore(item.language, preference))
  }
  const summaries = new Map<string, { label: string; items: TitleCandidate[] }>()
  for (const group of groups.values()) {
    const summary = summarize(group)
    for (const item of group) summaries.set(item.id, { label: summary, items: group })
  }
  // Preserve the positions of official, machine and conflicting rows.
  community.sort((a, b) => Number(a.relation !== 'same') - Number(b.relation !== 'same') ||
    (scores.get(b.id) || 0) - (scores.get(a.id) || 0))
  let index = 0
  return { rows: items.map(item => summaries.has(item.id) ? community[index++] : item), summaries }
}
