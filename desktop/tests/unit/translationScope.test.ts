import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { useAppStore } from '@/stores/app'
import { submitRuntimeSelection } from '@/api/runtimeObservations'
import TasksView from '@/views/TasksView.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'

// Short original from the real script recorded in runtimeObservations.test.ts.
const original = 'Charlie always said no, and always ended up saying yes.'
const project = { id: 'charlie', name: 'The Charlie’s Trial', engine: 'renpy', game_dir: 'isolated' }
const estimate = { missing_lines: 1, cost_cny: 0.0142, context_lines: 2, context_tokens: 34 }
const queue = { id: 'q1', task_id: 't1', project_id: project.id, title: project.name,
  status: 'paused_budget', budget_limit_cny: 1, actual_cost_cny: 1.2 }
let items: Record<string, unknown>[]
let requests: Record<string, unknown>[]
let wrapper: VueWrapper

beforeEach(() => {
  setActivePinia(createPinia())
  const app = useAppStore()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  app.upsertProject(project)
  items = []
  requests = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = new URL(url).pathname
    if (path.endsWith('/auth/handshake')) return Response.json({ ok: true, token: 'mock' })
    if (path.endsWith('/queue')) return Response.json({ items })
    const body = JSON.parse(String(init.body || '{}'))
    if (path.endsWith('/retranslate') || path.endsWith('/resume') || path.endsWith('/translate')) {
      requests.push(body)
      if (body.preview) return Response.json({ preview_token: 'reviewed', texts: [original], reasons: { [original]: 'worker_error: second batch' },
        scope: body.retry_task_id ? 'task' : 'project', estimated: estimate, installation: 'inst_a' })
      return Response.json({ task_id: 'new' })
    }
    return Response.json({})
  }))
})

afterEach(() => {
  wrapper?.unmount()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function click(label: string) {
  await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
  await flushPromises()
}

test('task report previews only this attempt, confirms once and shows estimated and actual usage', async () => {
  useAppStore().tasks = [{ id: 't1', type: 'translate', status: 'done', project_id: project.id,
    result: { queue_id: 'q1', failed: 1, translated: 2, estimated: estimate, actual_cost_cny: 0.015,
      usage: { prompt_tokens: 500, completion_tokens: 72 } } }]
  wrapper = mount(TasksView)
  await flushPromises()
  expect(wrapper.text()).toContain('预估 ¥0.0142')
  expect(wrapper.text()).toContain('含上下文约 34 tokens')
  expect(wrapper.text()).toContain('本次实际 ¥0.0150')
  expect(wrapper.text()).toContain('572 tokens')
  await click('仅重试失败项')
  const binding = { source: 'failed', retry_queue_id: 'q1', retry_task_id: 't1' }
  expect(requests).toEqual([{ ...binding, preview: true }])
  expect(wrapper.text()).toContain(original)
  expect(wrapper.text()).toContain('worker_error: second batch')
  await click('确认重试本次任务失败项')
  expect(requests[1]).toEqual({ ...binding, confirmed: true, preview_token: 'reviewed' })
  expect(wrapper.find('dialog').exists()).toBe(false)
})

test('workbench explicitly previews project failures and closing dispatches nothing', async () => {
  wrapper = mount(TabPipeline, { props: { project }, global: { stubs: { BudgetEstimateCard: true } } })
  await flushPromises()
  await click('预览项目失败项')
  expect(wrapper.text()).toContain('确认重试项目失败项')
  await click('关闭')
  expect(requests).toEqual([{ source: 'failed', preview: true }])
})

test('restart restores the task binding and an entered limit is separate from unlimited resume', async () => {
  items = [queue, { ...queue, id: 'finished', task_id: 'old', status: 'done', failed_count: 1 }]
  wrapper = mount(TasksView)
  await flushPromises()
  await click('仅重试失败项')
  expect(requests[0]).toMatchObject({ preview: true, retry_queue_id: 'finished', retry_task_id: 'old' })
  await click('关闭')
  const input = wrapper.get('input[type=number]')
  await input.setValue('-5')
  await click('按新限额续传')
  expect(requests).toHaveLength(1)
  await input.setValue('2.25')
  await click('按新限额续传')
  expect(requests[1]).toEqual({ queue_id: 'q1', budget_limit_cny: 2.25 })
})

test('confirmed runtime request carries the quote token and its original target', async () => {
  await submitRuntimeSelection({ projectId: project.id, installation: 'inst_a' }, [original],
    new AbortController().signal, 'quoted')
  expect(requests).toEqual([{ runtime_selection: { installation: 'inst_a', texts: [original],
    confirmed: true, selection_token: 'quoted' } }])
})

test('restored pause shows this attempt and cumulative usage, never mounts or retries a zero-failure pause', async () => {
  items = [{ ...queue, failed_count: 0, actual_usage: { prompt_tokens: 2000 },
    report: { estimated: estimate, translated: 1, failed: 0, skipped: 1, actual_cost_cny: 0.6,
      budget_limit_cny: 0.5, usage: { prompt_tokens: 1000 } } }]
  wrapper = mount(TasksView)
  await flushPromises()
  expect(wrapper.text()).toContain('预估 ¥0.0142')
  expect(wrapper.text()).toContain('本次实际 ¥0.6000')
  expect(wrapper.text()).toContain('本次限额 ¥0.5000')
  expect(wrapper.text()).toContain('队列累计 ¥1.2000')
  expect(wrapper.text()).toContain('累计 2000 tokens')
  expect(wrapper.text()).not.toContain('仅重试失败项')
  expect(wrapper.text()).not.toContain('继续挂载')
  await click('放开预算续传')
  expect(requests).toEqual([{ queue_id: 'q1', budget_limit_cny: 0 }])
})

test('a running selection shows its progress and the new pause without leaving the task center', async () => {
  const app = useAppStore()
  app.tasks = [{ id: 't1', type: 'translate', project_id: project.id, status: 'running', progress: 25 }]
  wrapper = mount(TasksView)
  await flushPromises()
  expect(wrapper.text()).toContain('25%')
  items = [queue]
  app.tasks = [{ id: 't1', type: 'translate', project_id: project.id, status: 'done',
    result: { queue_id: 'q1', paused_by_budget: true, translated: 1, failed: 0 } }]
  await flushPromises()
  expect(wrapper.text()).toContain('按新限额续传')
  expect(requests).toHaveLength(0)
})

test('an errored task uses its queue binding even when the result is missing', async () => {
  useAppStore().tasks = [{ id: 't1', type: 'translate', project_id: project.id, status: 'error',
    error: 'worker error', result: null, queue_id: 'q1' }]
  wrapper = mount(TasksView)
  await flushPromises()
  await click('仅重试失败项')
  expect(requests).toEqual([{ source: 'failed', retry_task_id: 't1', retry_queue_id: 'q1', preview: true }])
  expect(wrapper.text()).toContain('确认重试本次任务失败项')
})
