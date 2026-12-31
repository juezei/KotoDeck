import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { TitleCandidate, TitleUsageEvidence } from '@/api/client'
import type { BatchCoverReportItem } from '@/api/batchScrape'
import { rankCommunityTitles } from '@/utils/communityTitles'
import BatchCoverReport from '@/components/BatchCoverReport.vue'
import TitleBatchReport from '@/components/TitleBatchReport.vue'
import BatchScrapeTiming from '@/components/BatchScrapeTiming.vue'

// 《Butterfly Soup》条目和用法摘自 2026-12-26 测试报告 #72。镜像只用于离线归并测试。
const title: TitleCandidate = {
  id: 'main', text: '蝴蝶汤', original_text: '蝴蝶汤', edition: 'Butterfly Soup', source: 'bangumi',
  external_id: '242738', release_id: '', language: 'zh-CN', kind: 'community', relation: 'same',
  confirmed: false, reason: '',
}
const original: TitleUsageEvidence = {
  excerpt: '切换主窗选 Butterfly 后再开伴随窗，绑定变为「蝴蝶汤」。', category: 'discussion', locale: 'zh',
  url: 'https://github.com/juezei/KotoDeck/blob/ad67896/测试/KotoDeck-v0.20.12-全面测试报告-2026-12-26.md#L36',
}

test('资料站、转载、相同摘录和同站文章均不能凑够两个独立原发出处', () => {
  const mirror = { ...original, url: 'https://copy.example/1', origin_url: original.url }
  const copy = { ...original, url: 'https://copy.example/2' }
  const sameSite = { ...original, url: 'https://github.com/notes/2', excerpt: '《蝴蝶汤》攻略' }
  const review = { ...original, url: 'https://bgm.tv/blog/123', excerpt: '通关《蝴蝶汤》之后的感想' }
  const summary = (...usage_evidence: TitleUsageEvidence[]) => rankCommunityTitles([
    { ...title, usage_evidence }, { ...title, source: 'vndb', external_id: 'v21875', id: 'other' },
  ], '').summaries.get('main')!
  expect(summary(mirror).independent).toBe(0)
  expect(summary(original, { ...review, url: 'https://bangumi.tv/subject/242738' }).independent).toBe(1)
  expect(summary(original, { ...review, excerpt: '转载《蝴蝶汤》评测' }).independent).toBe(1)
  expect(summary(original, mirror, sameSite, copy).independent).toBe(1)
  expect(summary(original, mirror, sameSite, copy).label).not.toContain('惯用名')
  expect(summary(original, review).independent).toBe(2)
  expect(summary(original, review).label).toContain('社区惯用名候选')
})

test('批次报告显示候选、采用结果与留空原因，社区异常只出现在社区栏', () => {
  const row = { project_id: 'main', name: 'Butterfly Soup', status: 'needs_confirm' as const, reason: '候选译名需在详情确认' }
  const detail: BatchCoverReportItem = {
    ...row, cover_status: 'applied', cover_reason: '已采用封面', community_source_errors: { bangumi_reviews: 'timeout' },
    cover_source_errors: { steam: '429' }, title_source_errors: { 'steam:tchinese': '语言查询失败' },
    title_top3: [{ ...title, usage_evidence: [original] }],
    cover_top3: [{ cover_url: 'https://example.org/1.jpg', cover_source: 'steam' }],
    adopted_cover: { cover_url: 'https://example.org/2.jpg', cover_source: 'vndb' },
  }
  const covers = mount(BatchCoverReport, { props: { items: [detail] } }).text()
  expect(covers).toContain('1.jpg')
  expect(covers).toContain('2.jpg')
  expect(covers).toContain('429')
  expect(covers).not.toContain('timeout')
  const titles = mount(TitleBatchReport, { props: { details: [detail], report: { matched: 0, needs_confirm: 1, blank: 0, items: [row] } } })
  expect(titles.text()).toContain('蝴蝶汤')
  expect(titles.text()).toContain('社区用法')
  expect(titles.text()).toContain('bangumi_reviews')
  expect(titles.text()).toContain('语言查询失败')
  expect(titles.text()).toContain(row.reason)
  expect(titles.text()).not.toContain('429')
  expect(titles.text()).not.toContain('实际采用')
})

test('每款与每次请求分别统计，实际采用和预览分开', () => {
  const row = { project_id: '2358720', name: 'Black Myth: Wukong', status: 'matched' as const, reason: '本次补齐中文译名' }
  const detail = { ...row, adopted_title: { text: '黑神话：悟空', source: 'steam' }, elapsed_ms: 12,
    requests_by_host: { 'store.steampowered.com': 4 } }
  const timing = { count: 1, total_ms: 15, p50_ms: 12, p95_ms: 12, requests: { count: 4, p50_ms: 2, p95_ms: 5 } }
  const time = mount(BatchScrapeTiming, { props: { items: [detail], timing } }).text()
  expect(time).toContain('每款 P50 12 ms')
  expect(time).toContain('请求 4 次 · P50 2 ms · P95 5 ms')
  expect(time).toContain('store.steampowered.com × 4')
  const props = { details: [detail], report: { matched: 1, needs_confirm: 0, blank: 0, items: [row] } }
  expect(mount(TitleBatchReport, { props }).text()).toContain('实际采用 · 黑神话：悟空 · steam')
  expect(mount(TitleBatchReport, { props: { ...props, preview: true } }).text()).not.toContain('实际采用')
})
