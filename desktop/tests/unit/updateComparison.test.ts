// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import * as workbench from '@/api/workbench'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import TabDict from '@/views/workbench/TabDict.vue'

// 03 汇总的 MY PLACE 计数，更新差异为同构夹具。
const game: ProjectSummary = {
  id: 'my-place', name: 'MY PLACE IS CURSED', engine: 'renpy', game_dir: 'fixture/my-place',
  active_installation_id: 'one', existing_chinese: 7848, missing: 7, total_unique: 7855,
  update_added: 3, update_changed: 1, update_removed: 2, has_mtool: true,
  chinese_localization: { comparison_state: 'present', has_chinese: true, source: 'unknown',
    verified: false, manual_source: 'official', reason: '', evidence: [] },
}

function quote(count: number) {
  return Response.json({
    price_label: '单价', estimated: { missing_lines: count, batches: count, cost_cny: count / 10 },
    actual: { runs_count: 0, total_cost_cny: 0 },
  })
}

function pipeline(project = game) {
  return mount(TabPipeline, { props: { project }, global: { stubs: { QualityControlsCard: true } } })
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.spyOn(workbench, 'subscribeTaskStream').mockReturnValue(() => {})
})
afterEach(() => vi.restoreAllMocks())
enableAutoUnmount(afterEach)

test.each([
  ['missing', 7, '开始翻译'],
  ['full', 7854, '推倒重来 · 全量重译'],
  ['added', 2, '仅补新增未译'],
  ['changed', 1, '仅重译改句'],
] as const)('估价和两种启动入口共用 %s 范围', async (scope, count, action) => {
  const estimates: string[] = []
  const posts: [string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options) => {
    const { pathname, searchParams } = new URL(String(url))
    if (pathname.endsWith('/handshake')) return Response.json({ token: 'fixture' })
    if (pathname.endsWith('/estimate')) {
      estimates.push(searchParams.get('translation_scope') ?? '')
      return quote(estimates.at(-1) === scope ? count : 7)
    }
    posts.push([pathname, JSON.parse(String(options?.body))])
    return Response.json({ task_id: 'fixture', queue_id: 'queue' })
  })
  const wrapper = pipeline()
  await flushPromises()
  expect(wrapper.text()).toContain('已有中文 7848 条 · 更新新增 3 条 · 待补 7 条')
  expect(wrapper.text()).toContain('改句 1 条 · 已移除 2 条')
  const select = wrapper.get<HTMLSelectElement>('select[aria-label="翻译范围"]')
  expect(select.element.value).toBe('missing')
  expect(Array.from(select.element.options, o => o.value)).toEqual(['missing', 'full', 'added', 'changed'])
  await select.setValue(scope)
  await flushPromises()
  expect(estimates.at(-1)).toBe(scope)
  expect(wrapper.get('summary').element.closest('details')).toBeTruthy()
  expect(wrapper.text()).toContain('本次 ' + count + ' 条 · 预估 ¥' + (count / 10).toFixed(4))
  await wrapper.get('input[aria-label="预算上限"]').setValue(12)
  for (const label of [action, '一键全自动流水线']) {
    await wrapper.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
  }
  expect(posts).toEqual([
    ['/api/projects/my-place/translate', { translation_scope: scope, budget_limit_cny: 12 }],
    ['/api/projects/my-place/auto-pipeline', { translation_scope: scope, budget_limit_cny: 12, mount_on_partial_failure: false }],
  ])
})

test('零待补可恢复合并或重译，迟到的全量报价不覆盖改句报价，切换安装恢复默认范围', async () => {
  let finish!: (response: Response) => void
  vi.spyOn(globalThis, 'fetch').mockImplementation(async url => {
    if (String(url).endsWith('/handshake')) return Response.json({ token: 'fixture' })
    const scope = new URL(String(url)).searchParams.get('translation_scope')
    if (scope === 'full') return new Promise(resolve => { finish = resolve })
    return quote(scope === 'changed' ? 1 : 0)
  })
  const translate = vi.spyOn(workbench, 'startTranslate').mockResolvedValue({ task_id: 'restore' })
  const wrapper = pipeline({ ...game, missing: 0, mtool_excluded: true })
  await flushPromises()
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  await button('重新合并并补译').trigger('click')
  await flushPromises()
  expect(translate).toHaveBeenCalledWith(game.id, { translation_scope: 'missing' })
  await wrapper.setProps({ project: { ...game, missing: 0, mtool_excluded: false } })
  expect(button('开始翻译').element.disabled).toBe(true)
  const select = wrapper.get<HTMLSelectElement>('select[aria-label="翻译范围"]')
  await select.setValue('full')
  expect(button('推倒重来 · 全量重译').element.disabled).toBe(false)
  await select.setValue('changed')
  await flushPromises()
  finish(quote(7855))
  await flushPromises()
  expect(wrapper.text()).toContain('本次 1 条 · 预估 ¥0.1000')
  expect(wrapper.text()).not.toContain('¥785.5000')
  expect(button('仅重译改句').element.disabled).toBe(false)
  await wrapper.setProps({ project: { ...game, active_installation_id: 'two' } })
  expect(select.element.value).toBe('missing')
})

test('Fallen 对照短句显示上一版和本版，更新筛选可查看已填译文和逐句编辑', async () => {
  const queries: URLSearchParams[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async url => {
    const { pathname, searchParams } = new URL(String(url))
    if (pathname.endsWith('/handshake')) return Response.json({ token: 'fixture' })
    if (!pathname.endsWith('/entries')) return Response.json({})
    queries.push(searchParams)
    const status = searchParams.get('update_status')
    const entry = status === 'changed'
      ? { src: 'Watch the Prologue', dst: '观看序章', previous_src: 'Prologue', previous_dst: '序章', update_status: status }
      : { src: 'Next', dst: '', update_status: status ?? '', file: 'fixture.csv', line: 2 }
    return Response.json({ total: 1, page: 1, items: [entry] })
  })
  const wrapper = mount(TabDict, { props: { project: game } })
  await flushPromises()
  expect(queries[0].get('filter')).toBe('untranslated')
  expect(wrapper.text()).toContain('fixture.csv · 2')
  for (const [label, value] of [['更新新增', 'added'], ['更新改句', 'changed']]) {
    await wrapper.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
    expect(queries.at(-1)?.get('filter')).toBe('all')
    expect(queries.at(-1)?.get('update_status')).toBe(value)
  }
  const row = wrapper.get('[data-test="dict-virtual-row"]')
  expect(row.text()).toContain('旧原文 · Prologue')
  expect(row.text()).toContain('旧译文 · 序章')
  await row.get('[data-test="dict-translation"]').trigger('dblclick')
  expect(wrapper.get('textarea').element.value).toBe('观看序章')
})
