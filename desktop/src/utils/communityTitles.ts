import type { TitleCandidate, TitleUsageEvidence } from '@/api/client'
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
  const wanted = preference.toLowerCase().replace('_', '-')
  if (actual === wanted) return 2
  return script(actual) && script(actual) === script(wanted) ? 1 : 0
}

function comparisonKey(value: string) {
  return foldZhVariants(value).replaceAll('湯', '汤').replaceAll('綁', '绑')
    .toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')
}

const catalogHosts: Record<string, string> = { bangumi: 'bgm.tv', vndb: 'vndb.org', ymgal: 'ymgal.games' }

function articleKey(url: string) {
  try {
    const parsed = new URL(url)
    if (!['https:', 'http:'].includes(parsed.protocol) || parsed.username) return ''
    const host = parsed.hostname.replace(/^(www|m)\./, '').replace(/\.$/, '')
    const site = ['chii.in', 'bangumi.tv'].includes(host) ? 'bgm.tv' : host
    for (const field of Array.from(parsed.searchParams.keys())) {
      if (/^(utm_|(?:spm|ref|from|fbclid)$)/i.test(field)) parsed.searchParams.delete(field)
    }
    parsed.searchParams.sort()
    return site + parsed.pathname.replace(/\/+$/, '') + parsed.search
  } catch {
    return ''
  }
}

function citation(item: TitleCandidate, evidence: TitleUsageEvidence) {
  const url = articleKey(evidence.url || '')
  const origin = evidence.origin_url ? articleKey(evidence.origin_url) : url
  const quote = comparisonKey(evidence.excerpt || '')
  const context = quote.replaceAll(comparisonKey(item.text), '')
  const triples = new Set<string>()
  if (context.length >= 12) {
    for (let i = 0; i <= context.length - 3; i++) triples.add(context.slice(i, i + 3))
  }
  return { item, evidence, url, origin, quote, triples, site: origin.split(/[/?]/)[0] }
}

type Citation = ReturnType<typeof citation>
type RegionScore = { best: number; count: number; language: number }

function sameArticle(a: Citation, b: Citation) {
  if (a.origin === b.origin || a.url === b.url || a.url === b.origin || b.url === a.origin || a.quote === b.quote) return true
  const size = Math.min(a.triples.size, b.triples.size)
  if (size < 8) return false
  let common = 0
  for (const triple of a.triples) if (b.triples.has(triple)) common++
  return common >= 8 && common >= 0.7 * size
}

function summarize(group: TitleCandidate[], preference: string, scores: Map<string, RegionScore>) {
  const catalog = new Set<string>()
  const duplicates = new Set<TitleUsageEvidence>()
  const clusters = new Set<Citation[]>()
  for (const item of group) {
    const site = catalogHosts[item.source]
    if (site && item.external_id && !item.external_id.startsWith('work_')) catalog.add(site)
    for (const evidence of item.usage_evidence || []) {
      const entry = citation(item, evidence)
      if (!entry.url || !entry.origin || !entry.quote) continue
      // A later mirror may connect two earlier excerpts. Merge the entire chain.
      const linked = [entry]
      for (const cluster of clusters) {
        if (cluster.some(peer => sameArticle(peer, entry))) {
          linked.push(...cluster)
          clusters.delete(cluster)
        }
      }
      clusters.add(linked)
    }
  }
  const origins = new Set<string>()
  const regional = new Set<string>()
  const support = new Map<string, Map<string, number>>()
  for (const cluster of clusters) {
    // When the original is unknown, avoid claiming an additional independent publisher.
    cluster.sort((a, b) => Number(!!a.evidence.origin_url) - Number(!!b.evidence.origin_url) ||
      Number(catalog.has(b.site)) - Number(catalog.has(a.site)) ||
      Number(!!a.evidence.collected) - Number(!!b.evidence.collected) || a.url.localeCompare(b.url))
    const [first, ...copies] = cluster
    for (const copy of copies) duplicates.add(copy.evidence)
    origins.add(first.site)
    if (first.evidence.origin_url) continue
    const score = regionScore(first.evidence.locale || '', preference)
    if (!score) continue
    const sites = support.get(first.item.text) || new Map<string, number>()
    sites.set(first.site, Math.max(score, sites.get(first.site) || 0))
    support.set(first.item.text, sites)
    if (score === 2 || ['zh-Hans', 'zh-Hant'].includes(preference)) regional.add(first.site)
  }
  for (const item of group) {
    const usage = Array.from(support.get(item.text)?.values() || [])
    const best = Math.max(0, ...usage)
    const count = usage.filter(score => score === best).length
    scores.set(item.id, { best, count, language: regionScore(item.language, preference) })
  }
  const independent = new Set([...catalog, ...origins]).size
  const description = origins.size && independent >= 2 ? '社区惯用名候选' : '社区候选'
  const labels = [description, '独立出处 ' + independent, '实际用法 ' + origins.size]
  if (titleRegions[preference] && origins.size) labels.push(titleRegions[preference] + '用法 ' + regional.size)
  return { label: labels.join(' · '), items: group, duplicates }
}

export function rankCommunityTitles(items: TitleCandidate[], preference: string) {
  const groups = new Map<string, TitleCandidate[]>()
  const community = items.filter(item => item.kind === 'community' && item.relation !== 'conflict')
  const scores = new Map<string, RegionScore>()
  for (const item of community) {
    // Only combine editions for which the matcher or the user established identity.
    const verified = item.relation === 'same' || item.confirmed || item.usage_evidence?.some(row => !row.collected)
    const key = verified && (item.edition || item.release_id) ? JSON.stringify([item.searched_release_id || '', item.release_id,
      comparisonKey(item.edition), comparisonKey(item.text)]) : item.id
    const group = groups.get(key) || []
    group.push(item)
    groups.set(key, group)
  }
  const summaries = new Map<string, ReturnType<typeof summarize>>()
  for (const group of groups.values()) {
    const summary = summarize(group, preference, scores)
    for (const item of group) summaries.set(item.id, summary)
  }
  // Preserve the positions of official, machine and conflicting rows.
  community.sort((a, b) => {
    const left = scores.get(a.id)!
    const right = scores.get(b.id)!
    return Number(a.relation !== 'same') - Number(b.relation !== 'same') ||
      right.best - left.best || right.count - left.count || right.language - left.language
  })
  let index = 0
  return { rows: items.map(item => summaries.has(item.id) ? community[index++] : item), summaries }
}
