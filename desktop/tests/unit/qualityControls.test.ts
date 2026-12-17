// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import QualityControlsCard from '@/views/workbench/QualityControlsCard.vue'

const mocks = vi.hoisted(() => ({
  fetchStylePresets: vi.fn(),
  fetchSceneSummaries: vi.fn(),
  generateSceneSummaries: vi.fn(),
  startProjectProofread: vi.fn(),
}))

vi.mock('@/api/quality', async (original) => ({
  ...(await original<typeof import('@/api/quality')>()),
  fetchStylePresets: mocks.fetchStylePresets,
  fetchSceneSummaries: mocks.fetchSceneSummaries,
  generateSceneSummaries: mocks.generateSceneSummaries,
  startProjectProofread: mocks.startProjectProofread,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchStylePresets.mockResolvedValue({
    presets: [
      { id: 'default', name: '标准自然口语', description: '通用风格' },
      { id: 'galgame_daily', name: '日常恋爱 / Galgame', description: '轻快细腻' },
    ],
  })
  mocks.fetchSceneSummaries.mockResolvedValue({
    summaries: { ch1: { summary: '第一章摘要', updated_at: 1, model: 'gpt-4o-mini' } },
  })
  mocks.generateSceneSummaries.mockResolvedValue({ task_id: 'tid_sum_1' })
  mocks.startProjectProofread.mockResolvedValue({ task_id: 'tid_pr_1' })
})

test('QualityControlsCard 支持切换风格预设、生成章节摘要与启动独立校对', async () => {
  const w = mount(QualityControlsCard, {
    props: { projectId: 'p1', modelValue: 'default', budgetLimitCny: 5 },
  })
  await flushPromises()

  expect(w.text()).toContain('已生成章节摘要 1 章')
  await w.get('select[aria-label="翻译风格预设"]').setValue('galgame_daily')
  expect(w.emitted('update:modelValue')?.[0]).toEqual(['galgame_daily'])

  await w.findAll('button').find((b) => b.text().includes('生成章节摘要'))!.trigger('click')
  await flushPromises()
  expect(mocks.generateSceneSummaries).toHaveBeenCalledWith('p1', false)
  expect(w.emitted('started')?.[0]).toEqual(['tid_sum_1', '生成章节摘要'])

  await w.findAll('button').find((b) => b.text().includes('独立校对'))!.trigger('click')
  await flushPromises()
  expect(mocks.startProjectProofread).toHaveBeenCalledWith('p1', {
    style_preset: 'default',
    only_issues: false,
    respect_locked: true,
    budget_limit_cny: 5,
  })
  expect(w.emitted('started')?.[1]).toEqual(['tid_pr_1', '独立审校润色'])
  w.unmount()
})
