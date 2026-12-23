// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import ToastHost from '@/components/ToastHost.vue'
import * as clientApi from '@/api/client'
import * as projectsApi from '@/api/projects'
import * as launchHelper from '@/api/launchHelper'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

test('reportLaunchFailure 展示启动失败中文报错、回刷项目状态并提供「打开日志」入口（问题 59）', async () => {
  const app = useAppStore()
  const toast = useToastStore()
  app.setProjects([
    { id: 'sky_above', name: 'The Sky Above', engine: 'tyrano', game_dir: 'D:\\Sky', play_status: 'unplayed' },
  ])
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  const apiSpy = vi.spyOn(clientApi, 'apiRequest').mockResolvedValue({
    ok: true,
    opened: 'D:\\KotoDeck\\logs\\launch_sky_above.log',
    logs_dir: 'D:\\KotoDeck\\logs',
  })

  const w = mount(ToastHost)
  const err = new clientApi.ApiError('游戏启动后异常退出（退出码 1）；可点击「打开日志」排查原因', 422, {
    launch_failed: true,
    exit_code: 1,
    log_path: 'D:\\KotoDeck\\logs\\launch_sky_above.log',
    project: { id: 'sky_above', name: 'The Sky Above', engine: 'tyrano', game_dir: 'D:\\Sky', play_status: 'unplayed' },
  })
  launchHelper.reportLaunchFailure(err, toast, app)
  await flushPromises()

  expect(w.text()).toContain('游戏启动后异常退出（退出码 1）')
  const logBtn = w.findAll('button').find((b) => b.text().includes('打开日志'))
  expect(logBtn).toBeTruthy()
  await logBtn!.trigger('click')
  await flushPromises()
  expect(apiSpy).toHaveBeenCalledWith('/api/diagnostics/open-logs', {
    method: 'POST',
    body: JSON.stringify({ log_path: 'D:\\KotoDeck\\logs\\launch_sky_above.log' }),
  })
  expect(app.projects[0].play_status).toBe('unplayed')
  w.unmount()
})

test('app.refreshStatus 消费异步早期崩溃 recent_failures 并提示打开日志（且不重复弹窗）', async () => {
  const app = useAppStore()
  const toast = useToastStore()
  app.backendReady = true
  vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValue({
    running: [],
    recent_failures: [
      {
        project_id: 'sky_above',
        name: 'The Sky Above',
        exit_code: 2,
        log_path: 'D:\\KotoDeck\\logs\\launch_sky_above.log',
        message: '游戏启动后异常退出（退出码 2）：Fatal GPU error',
        ts: 1734999999,
      },
    ],
  })
  vi.spyOn(projectsApi, 'fetchTasks').mockResolvedValue({ tasks: [] })
  const fetchProjSpy = vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({
    projects: [
      { id: 'sky_above', name: 'The Sky Above', engine: 'tyrano', game_dir: 'D:\\Sky', play_status: 'unplayed' },
    ],
  })

  await app.refreshStatus()
  await flushPromises()
  expect(toast.items.length).toBe(1)
  expect(toast.items[0].message).toContain('The Sky Above')
  expect(toast.items[0].message).toContain('退出码 2')
  expect(toast.items[0].action?.label).toBe('打开日志')
  expect(fetchProjSpy).toHaveBeenCalledTimes(1)

  // 同一时间戳的失败再次轮询不得重复弹窗
  await app.refreshStatus()
  await flushPromises()
  expect(toast.items.length).toBe(1)
  expect(app.lastLaunchError?.projectId).toBe('sky_above')
  expect(app.lastLaunchError?.message).toContain('退出码 2')

  // 持久错误条在右侧抽屉可见且可一键关闭；同时验证后端字典格式 running 被规范化为数组
  const drawer = mount(LibraryQuickDrawer, {
    props: {
      project: { id: 'sky_above', name: 'The Sky Above', engine: 'tyrano', game_dir: 'D:\\Sky', play_status: 'unplayed' },
    },
  })
  await flushPromises()
  expect(drawer.find('[role="alert"]').text()).toContain('退出码 2')
  drawer.unmount()

  vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValueOnce({
    running: {
      sky_above: { project_id: 'sky_above', pid: 4242, elapsed_sec: 5 },
    } as unknown as projectsApi.RunningGameItem[],
    recent_failures: [],
  })
  await app.refreshStatus()
  expect(Array.isArray(app.runningGames)).toBe(true)
  expect(app.runningGames.length).toBe(1)
  expect(app.runningGames[0].pid).toBe(4242)
})
