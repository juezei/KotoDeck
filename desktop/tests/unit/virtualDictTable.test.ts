// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import TabDict from '@/views/workbench/TabDict.vue'
import TextCoverage from '@/views/workbench/TextCoverage.vue'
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

test('Charlie 已收录的 OCR 独有句显示确认区域', async () => {
  mocks.fetchEntries.mockResolvedValueOnce({ total: 1, page: 1, size: 100, items: [{
    src: 'Charlie always said no, and always ended up saying yes.', dst: '', origin: 'ocr',
    position_id: 'inst:ocr:sample', ocr_region: '10,20,610,180',
  }] })
  const wrapper = mount(TabDict, { props: {
    project: { id: 'charlie', name: 'The Charlie’s Trial', engine: 'renpy', game_dir: 'game' },
  } })
  await flushPromises()
  expect(wrapper.text()).toContain('框选 10,20,610,180')
  wrapper.unmount()
})

test('NTRaholic 缺少结构的运行期词典同时显示来源和未判定位置数', () => {
  const wrapper = mount(TextCoverage, { props: { project: {
    id: 'unity', name: 'NTRaholic', engine: 'unity', game_dir: 'game',
    coverage_summary: {
      dialogue: 0, narration: 0, choices: 0, system: 0, continuation: 0, messages: 0, ui: 0,
      total_positions: 4836, actors: {}, source_counts: {}, missed: null, by_kind: { unknown: 4836 },
      unity_text: { unique: 4836, xunity: 4836, mtool: 0, text_asset: 0 },
    },
  } } })
  expect(wrapper.text()).toContain('未判定 4836')
  expect(wrapper.text()).toContain('XUnity 运行期词典 4836')
  expect(wrapper.text()).not.toContain('未提取到可翻译文本')
})

test.each([142, 0])('覆盖提示按可翻译位置判断（消息 %i 条）', (messages) => {
  const wrapper = mount(TextCoverage, {
    props: {
      project: {
        id: 'digital', name: 'Digital', engine: 'renpy', game_dir: 'game',
        coverage_summary: {
          dialogue: 0, narration: 0, choices: 0, system: 0, continuation: 0, messages, ui: 0,
          total_positions: messages, actors: {}, source_counts: {}, missed: 0,
        },
      },
    },
  })
  expect(wrapper.text()).toContain('消息 ' + messages)
  expect(wrapper.text().includes('未提取到可翻译文本')).toBe(messages === 0)
})

test('TabDict 虚拟滚动仅挂载有界 DOM 行，支持触底流式续载、控制符高亮与双击保存锁定', async () => {
  mocks.fetchEntries
    .mockResolvedValueOnce({ total: 0, page: 1, size: 100, items: [] })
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

  expect(mocks.fetchEntries).toHaveBeenNthCalledWith(1, 'p_dict', expect.objectContaining({ filter: 'untranslated' }))
  await w.findAll('button').find(b => b.text() === '查看全部')!.trigger('click')
  await flushPromises()
  // 已缓冲 100 条数据，但虚拟列表真实挂载 DOM 行数严格有界（远小于 100）
  expect(w.text()).toContain('虚拟列表已缓冲 100 条 · 共 250 条')
  const rows1 = w.findAll('[data-test="dict-virtual-row"]')
  expect(rows1.length).toBeGreaterThan(0)
  expect(rows1.length).toBeLessThan(35)
  expect(rows1[0].text()).toContain('\\N[1]')
  expect(rows1[0].text()).toContain('[mc]')

  // 双击首行译文进入 textarea 编辑并按 Ctrl+Enter 保存锁定
  await rows1[0].get('[data-test="dict-translation"]').trigger('dblclick')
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

  expect(mocks.fetchEntries).toHaveBeenCalledTimes(3)
  expect(mocks.fetchEntries).toHaveBeenNthCalledWith(3, 'p_dict', {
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
