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
    const path = parsed.pathname.replace(/\/+$/, '')
    if (!path || (site === 'bgm.tv' && /^\/subject\/\d+(?:\/(reviews|board|comments))?$/.test(path)) ||
      (site === 'vndb.org' && /^\/v\d+$/.test(path)) || (site === 'ymgal.games' && /^\/ga\d+$/.test(path)) ||
      (site === 'store.steampowered.com' && path.startsWith('/app/')) || (site === 'dlsite.com' && path.includes('/work/'))) return ''
    return site + path + parsed.search
  } catch {
    return ''
  }
}

function citation(item: TitleCandidate, evidence: TitleUsageEvidence) {
  const url = articleKey(evidence.url || '')
  const origin = evidence.origin_url ? articleKey(evidence.origin_url) : url
  const quote = comparisonKey(evidence.excerpt || '')
  const repost = !!(evidence.origin_url || evidence.repost || /转载|轉載|搬运|搬運|转自|轉自|原文[链連]接|原文出[处處]|原文連結/.test(evidence.excerpt || ''))
  const context = quote.replaceAll(comparisonKey(item.text), '')
  const triples = new Set<string>()
  if (context.length >= 12) {
    for (let i = 0; i <= context.length - 3; i++) triples.add(context.slice(i, i + 3))
  }
  return { item, evidence, url, origin, quote, triples, repost, site: origin.split(/[/?]/)[0] }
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
      if (!entry.url || !entry.origin || !entry.quote.includes(comparisonKey(item.text))) continue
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
    // Prefer a cited original over an unmarked copy, regardless of URL order.
    const originals = new Set(cluster.filter(entry => entry.evidence.origin_url).map(entry => entry.origin))
    cluster.sort((a, b) => Number(a.repost) - Number(b.repost) ||
      Number(!!a.evidence.collected) - Number(!!b.evidence.collected) ||
      Number(originals.has(b.url)) - Number(originals.has(a.url)) || a.url.localeCompare(b.url))
    const [first, ...copies] = cluster
    for (const copy of copies) duplicates.add(copy.evidence)
    if (first.repost || first.quote === comparisonKey(first.item.text)) continue
    if (originals.size && !cluster.some(entry => !entry.repost && originals.has(entry.url))) continue
    origins.add(first.site)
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
  const independent = origins.size
  const description = independent >= 2 ? '社区惯用名候选' : '社区候选'
  const labels = [description, '独立原发 ' + independent, '资料站 ' + catalog.size]
  if (titleRegions[preference] && origins.size) labels.push(titleRegions[preference] + '用法 ' + regional.size)
  return { label: labels.join(' · '), items: group, duplicates, independent }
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
