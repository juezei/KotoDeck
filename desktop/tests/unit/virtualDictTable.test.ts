// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import TabDict from '@/views/workbench/TabDict.vue'
import type { DictEntry } from '@/api/workbench'

const mocks = vi.hoisted(() => ({
  fetchEntries: vi.fn(),
  fetchQaReport: vi.fn(),
  saveOverrideEntry: vi.fn(),
  retranslateSingleLine: vi.fn(),
}))

vi.mock('@/api/workbench', async (original) => ({
  ...(await original<typeof import('@/api/workbench')>()),
  fetchEntries: mocks.fetchEntries,
  fetchQaReport: mocks.fetchQaReport,
  saveOverrideEntry: mocks.saveOverrideEntry,
  retranslateSingleLine: mocks.retranslateSingleLine,
}))

function makeBatch(startIdx: number, count: number): DictEntry[] {
  return Array.from({ length: count }, (_, k) => {
    const n = startIdx + k
    return {
      src: `Line_${n}: Hello \\N[1] and [mc]!`,
      dst: `第 ${n} 句：你好 \\N[1] 与 [mc]！`,
      tag: 'ok',
      note: '',
      locked: n === 0,
    }
  })
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchQaReport.mockResolvedValue({ summary: null, counts: {}, issues: [] })
})

test('TabDict 虚拟滚动仅挂载有界 DOM 行，支持触底流式续载、控制符高亮与双击保存锁定', async () => {
  mocks.fetchEntries
    .mockResolvedValueOnce({ total: 250, page: 1, size: 100, items: makeBatch(0, 100) })
    .mockResolvedValueOnce({ total: 250, page: 2, size: 100, items: makeBatch(100, 100) })
  mocks.saveOverrideEntry.mockResolvedValue({ dst: '人工校对第 0 句', locked: true })

  const w = mount(TabDict, {
    props: {
      project: { id: 'p_dict', name: 'Dict Game', engine: 'rpgmaker', game_dir: 'D:\\G' },
    },
    global: {
      stubs: {
        SceneProofreader: true,
        MemoryHistoryPanel: true,
      },
    },
  })
  await flushPromises()

  // 已缓冲 100 条数据，但虚拟列表真实挂载 DOM 行数严格有界（远小于 100）
  expect(w.text()).toContain('虚拟列表已缓冲 100 条 · 共 250 条')
  const rows1 = w.findAll('[data-test="dict-virtual-row"]')
  expect(rows1.length).toBeGreaterThan(0)
  expect(rows1.length).toBeLessThan(35)
  expect(rows1[0].text()).toContain('\\N[1]')
  expect(rows1[0].text()).toContain('[mc]')

  // 双击首行译文进入 textarea 编辑并按 Ctrl+Enter 保存锁定
  await rows1[0].findAll('div')[1].trigger('dblclick')
  const ta = w.get('textarea')
  await ta.setValue('人工校对第 0 句')
  await ta.trigger('keydown', { key: 'Enter', ctrlKey: true })
  await flushPromises()
  expect(mocks.saveOverrideEntry).toHaveBeenCalledWith('p_dict', 'Line_0: Hello \\N[1] and [mc]!', '人工校对第 0 句')
  expect(w.text()).toContain('人工校对第 0 句')

  // 模拟滚动接近底部 -> 自动流式续载第 2 批（缓冲升至 200 条），DOM 行数依然保持 < 35 行
  const scroller = w.get('[data-test="dict-virtual-scroller"]')
  const scrollerEl = scroller.element as HTMLElement
  Object.defineProperty(scrollerEl, 'clientHeight', { value: 500, configurable: true })
  Object.defineProperty(scrollerEl, 'scrollHeight', { value: 5200, configurable: true })
  scrollerEl.scrollTop = 4600
  await scroller.trigger('scroll')
  await flushPromises()

  expect(mocks.fetchEntries).toHaveBeenCalledTimes(2)
  expect(mocks.fetchEntries).toHaveBeenNthCalledWith(2, 'p_dict', {
    q: '',
    filter: 'all',
    page: 2,
    size: 100,
  })
  expect(w.text()).toContain('虚拟列表已缓冲 200 条 · 共 250 条')
  const rows2 = w.findAll('[data-test="dict-virtual-row"]')
  expect(rows2.length).toBeLessThan(35)
  expect(w.text()).toContain('Line_90')
  w.unmount()
})
