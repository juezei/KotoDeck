// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import BatchScrapeModal from '@/components/BatchScrapeModal.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import * as workbenchApi from '@/api/workbench'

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

test('直接批次完成后显示实际采用、封面留空与各渠道错误', async () => {
  const app = useAppStore()
  app.setProjects([{ id: '2358720', name: 'Black Myth: Wukong', engine: 'generic', game_dir: 'game' }])
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()
  mocks.startBatchScrape.mockResolvedValueOnce({ task_id: 'batch' })
  const title = { project_id: '2358720', name: 'Black Myth: Wukong', status: 'matched', reason: '本次补齐中文译名' }
  const subscribe = vi.spyOn(workbenchApi, 'subscribeTaskStream').mockImplementation((_id, _onUpdate, onDone) => {
    void onDone?.({ status: 'done', result: {
      updated: 1, skipped: 0, failed: 0,
      details: [{ ...title, adopted_title: { text: '黑神话：悟空', source: 'steam' }, cover_status: 'download_failed',
        cover_reason: '封面下载失败', cover_source_errors: { 'steam #1': 'HTTP 503' },
        community_source_errors: { bangumi_reviews: 'timeout' }, elapsed_ms: 16 }],
      title_report: { matched: 1, blank: 0, needs_confirm: 0, items: [title] },
      timing: { count: 1, total_ms: 18, p50_ms: 16, p95_ms: 16, requests: { count: 5, p50_ms: 2, p95_ms: 6 } },
    } } as Parameters<NonNullable<typeof onDone>>[0])
    return () => {}
  })
  const modal = mount(BatchScrapeModal)
  await modal.findAll('button').find(button => button.text().includes('直接批量刮削'))!.trigger('click')
  await flushPromises()
  expect(modal.text()).toContain('实际采用 · 黑神话：悟空 · steam')
  expect(modal.text()).toContain('社区用法 · bangumi_reviews timeout')
  expect(modal.text()).toContain('封面渠道 · steam #1 HTTP 503')
  expect(modal.text()).toContain('请求 5 次 · P50 2 ms · P95 6 ms')
  modal.unmount()
  subscribe.mockRestore()
})

test('确认预览把原查询的译名、封面、社区异常分别交给应用报告', async () => {
  const project = { id: 'dec23-42', name: '時姦勇者', engine: 'generic', game_dir: 'sample' }
  const app = useAppStore()
  app.setProjects([project])
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()
  const errors = { title_source_errors: { 'dlsite:zh_TW': 'timeout' }, cover_source_errors: { vndb_release: '429' },
    community_source_errors: { bangumi_reviews: 'offline' } }
  const selected = { source: 'dlsite', external_id: 'RJ01442791', original_title: project.name }
  const item = { project_id: project.id, name: project.name, status: 'ready', proposed: { original_title: project.name },
    cover_url: '', candidates: [], selected, ...errors }
  mocks.previewBatchScrape.mockResolvedValueOnce({ preview: { total: 1, ready: 1, needs_confirm: 0, skipped: 0, items: [item] } })
  mocks.applyBatchScrape.mockResolvedValueOnce({ result: { updated: 1, failed: 0, details: [] } })
  const modal = mount(BatchScrapeModal)
  await flushPromises()
  for (const label of ['预览匹配', '确认应用']) {
    await modal.findAll('button').find(button => button.text().includes(label))!.trigger('click')
    await flushPromises()
  }
  expect(mocks.applyBatchScrape.mock.calls[0][0].items).toEqual([{ project_id: project.id, candidate: selected, ...errors }])
  modal.unmount()
})

test('迟到的补全结果可补译名，不能把手动清空的封面放回卡面', () => {
  const app = useAppStore()
  const project = { id: '2358720', name: 'Black Myth: Wukong', engine: 'generic', game_dir: 'sample', updated_at: 123 }
  app.setProjects([{ ...project, cover: '', has_cover: false, cover_manually_cleared: true }])
  const previous = { ...project, cover: 'cover.jpg', has_cover: true, cover_source: 'steam', title_zh: '黑神话：悟空' }
  app.mergeProjects([previous])
  expect(app.projects[0]).toMatchObject({ cover: '', has_cover: false, cover_manually_cleared: true, title_zh: previous.title_zh })
  app.upsertProject({ ...previous, cover_manually_cleared: false, cover_source: 'manual' })
  expect(app.projects[0]).toMatchObject({ cover: 'cover.jpg', cover_manually_cleared: false })
})
