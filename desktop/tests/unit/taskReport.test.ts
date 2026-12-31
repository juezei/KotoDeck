// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import type { TaskItem } from '@/api/projects'
import { buildTaskCompletionReport } from '@/api/taskReport'
import TasksView from '@/views/TasksView.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  startAutoPipeline: vi.fn(),
  startTranslate: vi.fn(),
  startRetranslate: vi.fn(),
  subscribeTaskStream: vi.fn(),
  mountProject: vi.fn(),
  unmountProject: vi.fn(),
  cancelTask: vi.fn(),
  extractProject: vi.fn(),
}))

vi.mock('@/api/workbench', async (original) => ({
  ...(await original<typeof import('@/api/workbench')>()),
  startAutoPipeline: mocks.startAutoPipeline,
  startTranslate: mocks.startTranslate,
  startRetranslate: mocks.startRetranslate,
  subscribeTaskStream: mocks.subscribeTaskStream,
  extractProject: mocks.extractProject,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  mountProject: mocks.mountProject,
  unmountProject: mocks.unmountProject,
  cancelTask: mocks.cancelTask,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('buildTaskCompletionReport 覆盖独立翻译与全自动流水线的 5 种终态及嵌套/旧版响应', () => {
  const cases: Array<{ name: string; task: TaskItem; outcome: string; mount: string; retry: boolean; contMount: boolean }> = [
    {
      name: '全自动全部成功',
      task: {
        id: 't1', type: 'translate', project_id: 'p1', status: 'done',
        result: { partial_failure: false, mount_status: 'mounted', stages: { translate: { reused: 4, translated: 6, failed: 0, skipped: 0 }, mount: { installed: true } } },
      },
      outcome: 'success', mount: 'mounted', retry: false, contMount: false,
    },
    {
      name: '全自动部分失败暂停挂载',
      task: {
        id: 't2', type: 'translate', project_id: 'p1', status: 'done',
        result: { partial_failure: true, mount_status: 'skipped_on_failure', stages: { translate: { reused: 2, translated: 5, failed: 3, skipped: 1 }, mount_skipped: 'partial_failure_policy' } },
      },
      outcome: 'partial', mount: 'skipped_on_failure', retry: true, contMount: true,
    },
    {
      name: '独立翻译全部失败',
      task: {
        id: 't3', type: 'translate', project_id: 'p1', status: 'done',
        result: { reused: 0, translated: 0, failed: 4, skipped: 0, partial_failure: true, all_failed: true },
      },
      outcome: 'failed', mount: 'n/a', retry: true, contMount: false,
    },
    {
      name: '全自动挂载失败',
      task: {
        id: 't4', type: 'translate', project_id: 'p1', status: 'done',
        result: { partial_failure: true, mount_status: 'failed', stages: { translate: { reused: 1, translated: 9, failed: 0, skipped: 0 }, mount_error: 'read only' } },
      },
      outcome: 'partial', mount: 'failed', retry: false, contMount: true,
    },
    {
      name: '取消任务',
      task: {
        id: 't5', type: 'translate', project_id: 'p1', status: 'cancelled',
        result: { cancelled: true, mount_status: 'cancelled', stages: { translate: { reused: 1, translated: 2, failed: 0, skipped: 7 } } },
      },
      outcome: 'cancelled', mount: 'cancelled', retry: false, contMount: false,
    },
    {
      name: '跨版本升级嵌套响应',
      task: {
        id: 't6', type: 'upgrade', project_id: 'p1', status: 'done',
        result: { partial_failure: true, pipeline: { stages: { translate: { translated: 4, failed: 1 }, mount_error: 'locked' } } },
      },
      outcome: 'partial', mount: 'failed', retry: true, contMount: true,
    },
  ]

  for (const c of cases) {
    const rep = buildTaskCompletionReport(c.task)
    expect(rep.hasReport, c.name).toBe(true)
    expect(rep.outcome, c.name).toBe(c.outcome)
    expect(rep.mountStatus, c.name).toBe(c.mount)
    expect(rep.canRetryFailed, c.name).toBe(c.retry)
    expect(rep.canContinueMount, c.name).toBe(c.contMount)
  }
})

test('TabPipeline 与 TasksView 一致展示复用/新增/失败/跳过/挂载状态，并支持仅重试失败项与继续挂载', async () => {
  const project: ProjectSummary = {
    id: 'p1',
    name: 'DemoVN',
    engine: 'renpy',
    game_dir: 'D:/DemoVN',
    total_lines: 10,
    translated_lines: 7,
    hook_installed: false,
  }
  const partialTask: TaskItem = {
    id: 'task_partial_1',
    type: 'translate',
    title: '一键全自动流水线 · DemoVN',
    project_id: 'p1',
    status: 'done',
    progress: { phase: 'done', percent: 100 },
    result: {
      partial_failure: true,
      mount_status: 'skipped_on_failure',
      stages: {
        translate: { reused: 3, translated: 4, failed: 2, skipped: 1, partial_failure: true },
        mount_skipped: 'partial_failure_policy',
      },
    },
  }

  const app = useAppStore()
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  app.tasks = [partialTask]

  mocks.startAutoPipeline.mockResolvedValue({ task_id: 'task_partial_1' })
  mocks.startRetranslate.mockResolvedValue({ task_id: 'task_retry_2' })
  mocks.mountProject.mockResolvedValue({ result: { installed: true }, project: { ...project, hook_installed: true } })
  mocks.subscribeTaskStream.mockImplementation((_tid, _onUpd, onDone) => {
    onDone?.(partialTask)
    return () => {}
  })

  // 1) TabPipeline：默认 mount_on_partial_failure=false，完成后展示四项统计、挂载状态与重试/继续挂载按钮
  const wPipe = mount(TabPipeline, { props: { project } })
  await wPipe.findAll('button').find((b) => b.text().includes('一键全自动流水线'))!.trigger('click')
  await flushPromises()
  expect(mocks.startAutoPipeline).toHaveBeenCalledWith('p1', { mount_on_partial_failure: false, translation_scope: 'missing' })

  for (const expected of ['部分失败', '复用 3', '新增 4', '失败 2', '跳过 1', '因失败暂停挂载']) {
    expect(wPipe.text()).toContain(expected)
  }

  await wPipe.findAll('button').find((b) => b.text().includes('仅重试失败项'))!.trigger('click')
  await flushPromises()
  expect(mocks.startRetranslate).toHaveBeenCalledWith('p1', 'failed')

  await wPipe.findAll('button').find((b) => b.text().includes('继续挂载'))!.trigger('click')
  await flushPromises()
  expect(mocks.mountProject).toHaveBeenCalledWith('p1')
  wPipe.unmount()

  // 2) TasksView：同一任务展示完全一致的指标与操作按钮
  const wTasks = mount(TasksView)
  await flushPromises()
  for (const expected of ['部分失败', '复用 3', '新增 4', '失败 2', '跳过 1', '因失败暂停挂载']) {
    expect(wTasks.text()).toContain(expected)
  }
  await wTasks.findAll('button').find((b) => b.text().includes('仅重试失败项'))!.trigger('click')
  await flushPromises()
  expect(mocks.startRetranslate).toHaveBeenCalledTimes(2)
  expect(wTasks.text()).toContain('继续挂载')
  app.upsertProject({ ...project, engine: 'kirikiri' })
  await flushPromises()
  expect(wTasks.text()).not.toContain('继续挂载')
  wTasks.unmount()
})

test('getTaskPercent 在预算暂停或 149/58870 未完成时按条目数计算，不错误显示 100%', async () => {
  const { getTaskPercent, getTaskStatusLabel } = await import('@/api/projects')
  const pausedTask: TaskItem = {
    id: 't_budget_55',
    type: 'translate',
    project_id: 'p1',
    status: 'done',
    progress: { phase: 'paused_budget', percent: 0, total_jobs: 500, done_jobs: 500, total_items: 58870, translated: 149, failed: 0 },
    result: { translated: 149, total_items: 58870, paused_by_budget: true },
  }
  expect(getTaskPercent(pausedTask)).toBe(0)
  expect(getTaskStatusLabel(pausedTask)).toBe('预算暂停')

  const nestedPausedTask: TaskItem = {
    id: 't_budget_nested',
    type: 'upgrade',
    project_id: 'p1',
    status: 'done',
    progress: { phase: 'paused_budget', percent: 2 },
    result: { pipeline: { paused_by_budget: true, stages: { translate: { translated: 20, total_items: 1000, paused_by_budget: true } } } },
  }
  expect(getTaskPercent(nestedPausedTask)).toBe(2)
  expect(getTaskStatusLabel(nestedPausedTask)).toBe('预算暂停')

  const cancelledTask: TaskItem = {
    id: 't_cancel_55',
    type: 'translate',
    project_id: 'p1',
    status: 'cancelled',
    progress: { phase: 'cancelled', percent: 100, total_jobs: 500, done_jobs: 500, total_items: 58870, translated: 149, failed: 0 },
  }
  expect(getTaskPercent(cancelledTask)).toBe(0)
})

test('不支持挂载的引擎（wolf/godot/rpgmaker_rgss/kirikiri/nscripter/generic）禁用挂载按钮并透传 skipped reason', async () => {
  const { describeMountResponse, getMountUnsupportedReason, isEngineMountSupported } = await import('@/api/projects')
  for (const eng of ['wolf', 'godot', 'rpgmaker_rgss', 'kirikiri', 'nscripter', 'generic']) {
    expect(isEngineMountSupported(eng)).toBe(false)
  }
  expect(getMountUnsupportedReason('kirikiri')).toContain('吉里吉里')
  expect(getMountUnsupportedReason('nscripter')).toContain('NScripter')
  for (const eng of ['renpy', 'rpgmaker', 'tyrano', 'unity']) {
    expect(isEngineMountSupported(eng)).toBe(true)
  }

  const fb = describeMountResponse(
    {
      result: { skipped: true, reason: 'Wolf RPG 适配器当前专注离线提取与词库桥接' },
      project: { id: 'p_wolf', name: 'WolfGame', engine: 'wolf', game_dir: 'D:/W', hook_installed: false },
    },
    false,
    'wolf'
  )
  expect(fb.kind).toBe('info')
  expect(fb.message).toContain('Wolf RPG')
  expect(fb.message).not.toContain('卸载')

  const wolfProj: ProjectSummary = {
    id: 'p_wolf',
    name: 'WolfGame',
    engine: 'wolf',
    game_dir: 'D:/W',
    total_lines: 20,
    translated_lines: 0,
    hook_installed: false,
  }
  const wPipe = mount(TabPipeline, { props: { project: wolfProj } })
  const mountBtn = wPipe.findAll('button').find((b) => b.text().includes('暂不支持挂载'))
  expect(mountBtn).toBeTruthy()
  expect(mountBtn!.attributes('disabled')).toBeDefined()
  wPipe.unmount()

  const compatFb = describeMountResponse(
    {
      result: { compat_warning: '检测到极早期 Ren\'Py 6.18，部分钩子接口可能受限' },
      project: { id: 'p_rp6', name: 'OldVN', engine: 'renpy', game_dir: 'D:/R6', hook_installed: true },
    },
    false,
    'renpy'
  )
  expect(compatFb.kind).toBe('info')
  expect(compatFb.message).toContain('Ren\'Py 6.18')
})


