// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import TasksView from '@/views/TasksView.vue'
import BudgetEstimateCard from '@/views/workbench/BudgetEstimateCard.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  fetchProjectEstimate: vi.fn(),
  fetchTaskQueue: vi.fn(),
  resumeQueueTask: vi.fn(),
  removeQueueTask: vi.fn(),
}))

vi.mock('@/api/budgetQueue', async (original) => ({
  ...(await original<typeof import('@/api/budgetQueue')>()),
  fetchProjectEstimate: mocks.fetchProjectEstimate,
  fetchTaskQueue: mocks.fetchTaskQueue,
  resumeQueueTask: mocks.resumeQueueTask,
  removeQueueTask: mocks.removeQueueTask,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('BudgetEstimateCard 区分展示预估用量费用与实际累计用量费用，并支持设置预算上限', async () => {
  mocks.fetchProjectEstimate.mockResolvedValue({
    missing_lines: 120,
    total_chars: 2400,
    est_input_tokens: 1500,
    est_output_tokens: 800,
    est_total_tokens: 2300,
    est_batches: 4,
    est_cost_cny: 0.012,
    price_label: '自定义单价（deepseek-chat）',
    pricing: {
      input_cny_per_m: 2,
      output_cny_per_m: 8,
      cached_cny_per_m: 0.5,
      label: '自定义单价（deepseek-chat）',
      pricing_source: 'custom',
      model: 'deepseek-chat',
    },
    model: 'deepseek-chat',
    engine: 'llm',
    protocol: 'openai',
    estimated: {
      missing_lines: 120,
      total_chars: 2400,
      input_tokens: 1500,
      output_tokens: 800,
      total_tokens: 2300,
      batches: 4,
      cost_cny: 0.0123,
    },
    actual: {
      total_prompt_tokens: 5000,
      total_completion_tokens: 2000,
      total_cached_tokens: 1000,
      total_tokens: 7000,
      total_cost_cny: 0.0456,
      runs_count: 2,
      recent_runs: [],
    },
  })

  const w = mount(BudgetEstimateCard, {
    props: { projectId: 'p1', modelValue: 0 },
  })
  await flushPromises()

  expect(w.text()).toContain('预估 ¥0.0123')
  expect(w.text()).toContain('实际 ¥0.0456')
  expect(w.text()).toContain('自定义单价（deepseek-chat）')

  await w.get('input[aria-label="预算上限"]').setValue('5')
  expect(w.emitted('update:modelValue')?.[0]).toEqual([5])
  w.unmount()
})

test('TasksView 展示预算暂停与重启中断的持久化队列，并支持续传与移除', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  mocks.fetchTaskQueue.mockResolvedValue({
    items: [
      {
        id: 'q_budget_1',
        project_id: 'p1',
        action: 'translate',
        title: '智能翻译 · BudgetVN',
        status: 'paused_budget',
        task_id: 't1',
        budget_limit_cny: 1.5,
        actual_cost_cny: 1.52,
        actual_usage: { prompt_tokens: 1000, completion_tokens: 500 },
        pause_reason: '已达到预算上限，任务已暂停',
        error: '',
        created_at: 1734300000,
        updated_at: 1734300100,
      },
      {
        id: 'q_restart_2',
        project_id: 'p2',
        action: 'auto-pipeline',
        title: '全自动流水线 · Demo2',
        status: 'interrupted',
        task_id: 't2',
        budget_limit_cny: 0,
        actual_cost_cny: 0.2,
        actual_usage: {},
        pause_reason: '服务重启导致任务中断',
        error: '',
        created_at: 1734300000,
        updated_at: 1734300200,
      },
    ],
  })
  mocks.resumeQueueTask.mockResolvedValue({ task_id: 't_new', queue_id: 'q_budget_1' })
  mocks.removeQueueTask.mockResolvedValue({ ok: true, queue_id: 'q_restart_2' })

  const w = mount(TasksView)
  await flushPromises()

  expect(w.text()).toContain('可续传队列 (2)')
  expect(w.text()).toContain('预算暂停')
  expect(w.text()).toContain('重启中断')

  await w.findAll('button').find((b) => b.text().includes('放开预算续传'))!.trigger('click')
  await flushPromises()
  expect(mocks.resumeQueueTask).toHaveBeenCalledWith('q_budget_1', 0)

  app.upsertProject({ id: 'p1', name: 'BudgetVN', game_dir: 'D:/BudgetVN', engine: 'wolf', wolf_summary: { retained: true } })
  await flushPromises()
  expect(w.text()).toContain('请重新选择源语言并重新提取后再翻译')
  const resume = w.findAll('button').find(b => b.text().includes('放开预算续传'))!
  expect(resume.element.disabled).toBe(true)
  await resume.trigger('click')
  expect(mocks.resumeQueueTask).toHaveBeenCalledTimes(1)

  await w.findAll('button[title="移除队列记录"]')[1].trigger('click')
  await flushPromises()
  expect(mocks.removeQueueTask).toHaveBeenCalledWith('q_restart_2')
  w.unmount()
})
