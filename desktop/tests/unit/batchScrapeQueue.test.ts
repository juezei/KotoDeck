// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import BatchScrapeModal from '@/components/BatchScrapeModal.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const mocks = vi.hoisted(() => ({
  fetchBatchScrapeHistory: vi.fn(),
  previewBatchScrape: vi.fn(),
  applyBatchScrape: vi.fn(),
  undoBatchScrape: vi.fn(),
  translateLibraryTitles: vi.fn(),
  startBatchScrape: vi.fn(),
}))

vi.mock('@/api/batchScrape', async (original) => ({
  ...(await original<typeof import('@/api/batchScrape')>()),
  fetchBatchScrapeHistory: mocks.fetchBatchScrapeHistory,
  previewBatchScrape: mocks.previewBatchScrape,
  applyBatchScrape: mocks.applyBatchScrape,
  undoBatchScrape: mocks.undoBatchScrape,
}))

vi.mock('@/api/libraryOrg', async (original) => ({
  ...(await original<typeof import('@/api/libraryOrg')>()),
  translateLibraryTitles: mocks.translateLibraryTitles,
}))

vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  startBatchScrape: mocks.startBatchScrape,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchBatchScrapeHistory.mockResolvedValue({ history: [] })
})

test('预览显示每款耗时分位数和实际请求数', async () => {
  useAppStore().setProjects([{ id: '2358720', name: 'Black Myth: Wukong', engine: 'generic', game_dir: 'game' }])
  mocks.previewBatchScrape.mockResolvedValueOnce({ preview: {
    total: 1, ready: 0, needs_confirm: 0, skipped: 1, failed: 0,
    timing: { count: 1, total_ms: 15, p50_ms: 12, p95_ms: 12 },
    items: [{ project_id: '2358720', name: 'Black Myth: Wukong', status: 'skipped',
      elapsed_ms: 12, requests_by_host: { 'store.steampowered.com': 4 }, candidates: [] }],
  } })
  const modal = mount(BatchScrapeModal)
  await flushPromises()
  await modal.findAll('button').find(b => b.text().includes('预览匹配'))!.trigger('click')
  await flushPromises()
  expect(modal.text()).toContain('P95 12 ms')
  expect(modal.text()).toContain('store.steampowered.com × 4')
  modal.unmount()
})

test('批量撤销未完成时显示原因并可重试同一批次', async () => {
  vi.spyOn(useAppStore(), 'refreshProjects').mockResolvedValue()
  const history = [{ batch_id: 'retry', count: 2, undone: false }]
  mocks.fetchBatchScrapeHistory.mockResolvedValue({ history })
  mocks.undoBatchScrape
    .mockResolvedValueOnce({ result: { ok: false, restored: 1, reason: '原封面不可用，请补回原文件后重试' } })
    .mockResolvedValueOnce({ result: { ok: true, restored: 1 } })
  const modal = mount(BatchScrapeModal)
  await flushPromises()
  const undo = () => modal.findAll('button').find((button) => button.text().includes('撤销上次批量刮削'))
  await undo()!.trigger('click')
  await flushPromises()
  const toast = useToastStore()
  expect(toast.items.at(-1)).toMatchObject({ type: 'error', message: expect.stringContaining('补回原文件') })
  mocks.fetchBatchScrapeHistory.mockResolvedValue({ history: [] })
  await undo()!.trigger('click')
  await flushPromises()
  expect(mocks.undoBatchScrape.mock.calls).toEqual([['retry'], ['retry']])
  expect(toast.items.at(-1)?.type).toBe('success')
  expect(undo()).toBeUndefined()
  modal.unmount()
})

test('BatchScrapeModal 将低置信刮削结果送入待确认队列并支持批量采用或跳过（问题 61）', async () => {
  const app = useAppStore()
  app.setProjects([
    { id: 'p_bt', name: 'ButterflySoup', engine: 'renpy', game_dir: 'D:\\KotoDeck测试\\ButterflySoup' },
  ])
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()

  const cand = {
    source: 'bangumi',
    external_id: '999',
    title_zh: '蝴蝶物语',
    original_title: 'Butterfly Story',
    developer: 'OtherStudio',
    rj_code: '',
    cover_url: '',
    aliases: [],
    relation: 'uncertain' as const,
    score: 65,
    reasons: ['标题相似度偏低（65%），需人工确认是否同一作品'],
  }

  mocks.translateLibraryTitles.mockResolvedValue({
    result: {
      total: 1,
      updated: 0,
      skipped: 0,
      failed: 0,
      needs_confirm: 1,
      needs_confirm_items: [
        {
          project_id: 'p_bt',
          name: 'ButterflySoup',
          status: 'needs_confirm',
          reason: '标题相似度偏低（65%），需人工确认是否同一作品',
          proposed: {},
          cover_url: '',
          candidates: [cand],
          conflicts: [cand],
        },
      ],
      items: [],
    },
    projects: app.projects,
  })
  mocks.applyBatchScrape.mockResolvedValue({
    result: { batch_id: 'b1', total: 1, updated: 1, skipped: 0, failed: 0, details: [] },
  })

  const w = mount(BatchScrapeModal)
  await flushPromises()

  await w.findAll('button').find((b) => b.text().includes('一键补全中文名'))!.trigger('click')
  await flushPromises()

  expect(w.text()).toContain('待确认队列 (1)')
  expect(w.text()).toContain('蝴蝶物语')
  expect(w.text()).toContain('保留原名留空（推荐）')
  // 默认留空跳过，确认应用按钮此时禁用
  const applyBtn = w.findAll('button').find((b) => b.text().includes('确认应用'))!
  expect(applyBtn.attributes('disabled')).toBeDefined()

  // 一键批量采用待确认首项并提交应用
  await w.findAll('button').find((b) => b.text().includes('待确认全采首项'))!.trigger('click')
  await flushPromises()
  await w.findAll('button').find((b) => b.text().includes('确认应用'))!.trigger('click')
  await flushPromises()

  expect(mocks.applyBatchScrape).toHaveBeenCalledWith({
    items: [{ project_id: 'p_bt', candidate: cand }],
    apply_cover: true,
  })
  w.unmount()
})
