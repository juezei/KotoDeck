// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import MemoryHistoryPanel from '@/views/workbench/MemoryHistoryPanel.vue'
import type { ProjectSummary } from '@/api/client'

const mocks = vi.hoisted(() => ({
  syncProjectToTm: vi.fn(),
  previewTmReuse: vi.fn(),
  applyTmReuse: vi.fn(),
  fetchEntryHistory: vi.fn(),
  fetchEntryDiff: vi.fn(),
  fetchHistoryBatches: vi.fn(),
  undoEntryRevision: vi.fn(),
  undoHistoryBatch: vi.fn(),
}))

vi.mock('@/api/memoryHistory', async (original) => ({
  ...(await original<typeof import('@/api/memoryHistory')>()),
  syncProjectToTm: mocks.syncProjectToTm,
  previewTmReuse: mocks.previewTmReuse,
  applyTmReuse: mocks.applyTmReuse,
  fetchEntryHistory: mocks.fetchEntryHistory,
  fetchEntryDiff: mocks.fetchEntryDiff,
  fetchHistoryBatches: mocks.fetchHistoryBatches,
  undoEntryRevision: mocks.undoEntryRevision,
  undoHistoryBatch: mocks.undoHistoryBatch,
}))

const sampleProject: ProjectSummary = {
  id: 'p_b4',
  name: 'Moon 2',
  engine: 'renpy',
  game_dir: 'D:/Games/Moon2',
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchHistoryBatches.mockResolvedValue({
    batches: [
      {
        batch_id: 'rev_batch_1',
        action: 'tm_reuse',
        label: '翻译记忆分层复用',
        source: 'tm',
        created_at: 1734300000,
        entry_count: 3,
        undone: false,
        undone_at: 0,
      },
    ],
  })
})

test('MemoryHistoryPanel 支持分层记忆预览、短句多义词场景确认、版本对比、单句撤销与整批撤销', async () => {
  mocks.previewTmReuse.mockResolvedValue({
    preview: {
      series_key: 'luna:moon',
      missing_total: 2,
      counts: { matched: 2, auto_reusable: 1, needs_confirm: 1, by_scope: { project: 0, series: 1, global: 1 } },
      auto_reusable: [
        {
          src: 'システム設定を初期化しますか？',
          scene_id: 's1',
          speaker: '',
          best: { scope: 'global', scope_key: '*', dst: '是否初始化系统设置？', source: 'llm', source_project_id: 'other', source_project_name: 'Other', scene_id: '', speaker: '', scene_match: false, speaker_match: false, hit_count: 1, updated_at: 1 },
          candidates: [],
          is_short: false,
          is_polysemous: false,
          needs_confirm: false,
          confirm_reason: '',
        },
      ],
      needs_confirm: [
        {
          src: 'はい。',
          scene_id: 's1',
          speaker: '美咲',
          best: { scope: 'series', scope_key: 'luna:moon', dst: '是的。', source: 'manual', source_project_id: 'moon_1', source_project_name: 'Moon', scene_id: 's1', speaker: '美咲', scene_match: true, speaker_match: true, hit_count: 2, updated_at: 2 },
          candidates: [
            { scope: 'series', scope_key: 'luna:moon', dst: '是的。', source: 'manual', source_project_id: 'moon_1', source_project_name: 'Moon', scene_id: 's1', speaker: '美咲', scene_match: true, speaker_match: true, hit_count: 2, updated_at: 2 },
            { scope: 'series', scope_key: 'luna:moon', dst: '给你。', source: 'manual', source_project_id: 'moon_1', source_project_name: 'Moon', scene_id: 's2', speaker: '美咲', scene_match: false, speaker_match: true, hit_count: 1, updated_at: 1 },
          ],
          is_short: true,
          is_polysemous: true,
          needs_confirm: true,
          confirm_reason: '多义词/多译法，请结合场景确认',
        },
      ],
    },
  })
  mocks.applyTmReuse.mockResolvedValue({
    result: { ok: true, applied: 1, skipped: 0, batch_id: 'rev_new' },
    project: sampleProject,
  })
  mocks.fetchEntryHistory.mockResolvedValue({
    src: 'はい。',
    current: { dst: '是的。', source: 'manual', status: 'locked', updated_at: 1734300010 },
    revisions: [
      { rev_id: 2, batch_id: 'b2', old_dst: '好的。', new_dst: '是的。', old_source: 'llm', new_source: 'manual', old_status: 'auto', new_status: 'locked', created_at: 1734300010, action: 'manual_edit', batch_label: '人工校对单句', batch_undone: false },
    ],
  })
  mocks.fetchEntryDiff.mockResolvedValue({
    diff: {
      src: 'はい。',
      from: { rev_id: null, source: 'llm', created_at: 0 },
      to: { rev_id: 2, source: 'manual', created_at: 1734300010 },
      from_dst: '好的。',
      to_dst: '是的。',
      changed: true,
      ops: [{ op: 'replace', old: '好', new: '是' }, { op: 'equal', old: '的。', new: '的。' }],
    },
  })
  mocks.undoEntryRevision.mockResolvedValue({
    result: { ok: true, src: 'はい。', restored_dst: '好的。', removed: false },
    project: sampleProject,
  })
  mocks.undoHistoryBatch.mockResolvedValue({
    result: { ok: true, batch_id: 'rev_batch_1', restored: 3, removed: 0 },
    project: sampleProject,
  })

  const w = mount(MemoryHistoryPanel, { props: { project: sampleProject, initialSrc: 'はい。' } })
  await flushPromises()

  // 1) 扫描记忆库并点选短句候选后应用
  await w.findAll('button').find((b) => b.text().includes('扫描可复用记忆'))!.trigger('click')
  await flushPromises()
  expect(w.text()).toContain('短句 / 多义词待结合场景确认 (1)')
  await w.findAll('button').find((b) => b.text().includes('是的。'))!.trigger('click')
  await w.findAll('button').find((b) => b.text().includes('应用已确认 (1)'))!.trigger('click')
  await flushPromises()
  expect(mocks.applyTmReuse).toHaveBeenCalledWith(
    'p_b4',
    [{ src: 'はい。', dst: '是的。', scope: 'series' }],
    '短句/多义词场景确认复用'
  )

  // 2) 单句对比与单句撤销
  await w.findAll('button').find((b) => b.text().includes('对比最新改动'))!.trigger('click')
  await flushPromises()
  expect(w.text()).toContain('- 旧版：好的。')
  expect(w.text()).toContain('+ 新版：是的。')

  await w.findAll('button').find((b) => b.text().includes('撤销单句修改'))!.trigger('click')
  await flushPromises()
  expect(mocks.undoEntryRevision).toHaveBeenCalledWith('p_b4', 'はい。', undefined)

  // 3) 整批撤销
  await w.findAll('button').find((b) => b.text().includes('撤销整批'))!.trigger('click')
  await flushPromises()
  expect(mocks.undoHistoryBatch).toHaveBeenCalledWith('p_b4', 'rev_batch_1')
  w.unmount()
})
