import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary, TitleCandidate, TitleUsageEvidence } from '@/api/client'
import { useAppStore } from '@/stores/app'
import { rankCommunityTitles } from '@/utils/communityTitles'
import TitleCandidates from '@/views/detail/TitleCandidates.vue'

// 2026-12-28 增强方案 §5 记录的本篇条目，以及 2026-12-26 报告 #72 的原句。
const bangumi: TitleCandidate = {
  id: 'main', text: '蝴蝶汤', original_text: '蝴蝶汤', edition: 'Butterfly Soup', source: 'bangumi',
  external_id: '242738', release_id: '', language: 'zh-CN', kind: 'community', relation: 'same',
  confirmed: false, reason: '',
}
const vndb = { ...bangumi, id: 'traditional', text: '蝴蝶湯', original_text: '蝴蝶湯', source: 'vndb',
  external_id: 'v21875', language: 'zh-Hant' }
const project: ProjectSummary = { id: 'butterfly', name: bangumi.edition, game_dir: '', engine: 'renpy', title_zh_revision: '9' }
const evidence: TitleUsageEvidence = {
  excerpt: '切换主窗选 Butterfly 后再开伴随窗，绑定变为「蝴蝶汤」。', category: 'discussion', locale: 'zh',
  url: 'https://github.com/juezei/KotoDeck/blob/ad67896/测试/KotoDeck-v0.20.12-全面测试报告-2026-12-26.md#L36',
}

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})

test('两个资料站保留实际写法，地区偏好只调整社区顺序且可回读', async () => {
  const props = { project, candidates: [bangumi, vndb] }
  const view = mount(TitleCandidates, { props })
  expect(view.get('summary').text()).toBe('社区候选 · 独立出处 2 · 实际用法 0')
  expect(view.get('li p').text()).toBe('蝴蝶汤')
  await view.get('select[aria-label="社区用法偏好"]').setValue('zh-TW')
  expect(view.get('li p').text()).toBe('蝴蝶湯')
  expect(view.emitted('adopted')).toBeUndefined()
  view.unmount()
  const reopened = mount(TitleCandidates, { props })
  expect(reopened.get('li p').text()).toBe('蝴蝶湯')
  reopened.unmount()
})

test('不同写法的同源转载和重复摘录只计一次，未核验、增强版和冲突行隔离', () => {
  const mirror = { ...evidence, excerpt: '「蝴蝶湯」', url: 'https://other.example/mirror', origin_url: evidence.url }
  const copy = { ...evidence, url: 'https://notes.example/post' }
  const { summaries } = rankCommunityTitles([
    { ...bangumi, usage_evidence: [evidence, copy] }, { ...vndb, usage_evidence: [mirror] },
    { ...vndb, id: 'unverified', relation: 'uncertain' }, { ...vndb, id: 'wrong', relation: 'conflict' },
    { ...vndb, id: 'other-release', release_id: 'other' }, { ...vndb, id: 'sequel', edition: 'Butterfly Soup 2' },
  ], '')
  expect(summaries.get('main')?.label).toBe('社区惯用名候选 · 独立出处 3 · 实际用法 1')
  expect(summaries.has('wrong')).toBe(false)
  for (const id of ['other-release', 'sequel', 'unverified']) {
    expect(summaries.get(id)?.label).toBe('社区候选 · 独立出处 1 · 实际用法 0')
  }
})

test('指定地区的用法优先于资料站语言，保留官译、机翻和冲突行位置', () => {
  const official = { ...bangumi, id: 'official', kind: 'official' }
  const machine = { ...bangumi, id: 'machine', kind: 'machine' }
  const conflict = { ...bangumi, id: 'conflict', relation: 'conflict' as const }
  const usage = { ...bangumi, usage_evidence: [{ ...evidence, locale: 'zh-HK' }] }
  const { rows, summaries } = rankCommunityTitles([official, vndb, machine, usage, conflict], 'zh-HK')
  expect(rows).toEqual([official, usage, machine, vndb, conflict])
  expect(summaries.size).toBe(2)
})

test('未注明转载的简繁改写与原发链合计一次，镜像地区不参与排序', () => {
  const original = { ...evidence, locale: 'zh-CN' }
  const copy = { ...evidence, locale: 'zh-TW', collected: true, url: 'https://notes.example/entry',
    excerpt: '切換主窗口選 Butterfly 後再開伴隨窗，綁定變為「蝴蝶湯」。' }
  const mirror = { ...copy, url: 'https://elsewhere.example/repost', origin_url: copy.url,
    excerpt: '《蝴蝶湯》伴隨窗記錄' }
  const main = { ...bangumi, usage_evidence: [original] }
  const other = { ...vndb, usage_evidence: [mirror, copy] }
  for (const items of [[main, other], [other, main]]) {
    const { summaries, rows } = rankCommunityTitles(items, 'zh-TW')
    expect(summaries.get(main.id)?.label).toBe('社区惯用名候选 · 独立出处 3 · 实际用法 1 · 台湾用法 0')
    expect(summaries.get(main.id)?.duplicates.size).toBe(2)
    expect(rows[0]).toBe(other)
  }
})

test('同站自动讨论不构成第二出处，独立评测与短攻略只共享题名时分别计数', () => {
  const post = { ...evidence, url: 'https://chii.in/subject/topic/45', collected: true, locale: 'zh-Hans' }
  const item = { ...bangumi, usage_evidence: [post] }
  const summary = rankCommunityTitles([item], 'zh-CN').summaries.get(item.id)
  expect(summary?.label).toBe('社区候选 · 独立出处 1 · 实际用法 1 · 中国大陆用法 0')
  item.usage_evidence.push({ ...post, url: 'https://notes.example/review', excerpt: '《蝴蝶汤》攻略', locale: 'zh-CN' })
  const result = rankCommunityTitles([item], 'zh-Hans')
  expect(result.summaries.get(item.id)?.label).toBe('社区惯用名候选 · 独立出处 2 · 实际用法 2 · 简体中文用法 2')
})

test('自动补证能覆盖旧项目摘要，移除后迟到搜索不能恢复用法', async () => {
  const old = { ...bangumi, usage_revision: '1700000000000000001', usage_evidence: [] }
  const fresh = { ...bangumi, usage_revision: '1700000000000000002', usage_evidence: [{ ...evidence, collected: true }] }
  const view = mount(TitleCandidates, { props: { project: { ...project, title_candidates: [old] }, candidates: [fresh] } })
  expect(view.text()).toContain('自动采集 · 待核对')
  expect(view.text()).toContain(evidence.excerpt)
  expect(view.emitted('adopted')).toBeUndefined()
  await view.setProps({ project: { ...project, title_candidates: [{ ...old, usage_revision: '1700000000000000003' }] } })
  expect(view.text()).not.toContain(evidence.excerpt)
  view.unmount()
})

test('移除后空记录覆盖旧搜索结果，当前候选仍可补充用法', () => {
  const view = mount(TitleCandidates, { props: {
    project: { ...project, title_candidates: [{ ...bangumi, usage_evidence: [] }] },
    candidates: [{ ...bangumi, usage_evidence: [evidence] }],
  } })
  expect(view.get('summary').text()).toContain('实际用法 0')
  expect(view.text()).not.toContain(evidence.excerpt)
  expect(view.get('details button').text()).toBe('补充用法')
  view.unmount()
})

test('从搜索候选提交出处，失败保留输入，回写后仍须另行采用译名', async () => {
  const app = useAppStore()
  const saved = { ...project, title_zh_revision: '10', title_candidates: [{ ...bangumi, usage_evidence: [evidence] }] }
  const requests: Array<{ url: string; body: unknown }> = []
  globalThis.fetch = vi.fn(async (input, init) => {
    if (String(input).endsWith('/handshake')) return Response.json({ token: 'mock' })
    requests.push({ url: String(input), body: JSON.parse(String(init?.body)) })
    if (requests.length === 1) return Response.json({ error: '请核对出处' }, { status: 409 })
    return Response.json({ project: saved })
  })
  const view = mount(TitleCandidates, { props: { project, candidates: [bangumi] } })
  await view.get('details button').trigger('click')
  await view.get('[aria-label="用法类别"]').setValue('discussion')
  await view.get('[aria-label="出处链接"]').setValue(evidence.url)
  await view.get('textarea').setValue(evidence.excerpt)
  const submit = view.get('details button.kt-accent-btn')
  await submit.trigger('click')
  await flushPromises()
  expect(view.get('textarea').element.value).toBe(evidence.excerpt)
  await submit.trigger('click')
  await flushPromises()
  expect(requests).toHaveLength(2)
  expect(requests[1].url).toMatch(/projects\/butterfly\/title-usage$/)
  expect(requests[1].body).toEqual({ candidate_id: 'main', title_revision: '9', confirm_identity: true, evidence })
  await view.setProps({ project: app.projects[0] })
  expect(view.get('summary').text()).toBe('社区惯用名候选 · 独立出处 2 · 实际用法 1')
  expect(view.text()).toContain(evidence.excerpt)
  expect(view.text()).toContain('只采用译名')
  expect(view.emitted('adopted')).toBeUndefined()
  expect(app.projects[0].title_zh).toBeUndefined()
  view.unmount()
})
