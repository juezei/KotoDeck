// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import LiveOcrOverlayPanel from '@/components/LiveOcrOverlayPanel.vue'
import OverlayApp from '@/OverlayApp.vue'
import * as clientApi from '@/api/client'
import * as projectsApi from '@/api/projects'

const mocks = vi.hoisted(() => ({
  fetchOcrRegions: vi.fn(),
  pickAndSaveOcrRegion: vi.fn(),
  activateOcrRegion: vi.fn(),
  deleteOcrRegion: vi.fn(),
  runLiveOcrTick: vi.fn(),
  searchOcrHistory: vi.fn(),
  correctOcrEntry: vi.fn(),
  hideOverlayWindow: vi.fn(),
  showOverlayWindow: vi.fn(),
  listenOcrTrigger: vi.fn(),
  notifyOverlayReady: vi.fn(),
  runScreenOcr: vi.fn(),
}))

vi.mock('@/api/liveOcr', async (original) => ({
  ...(await original<typeof import('@/api/liveOcr')>()),
  fetchOcrRegions: mocks.fetchOcrRegions,
  pickAndSaveOcrRegion: mocks.pickAndSaveOcrRegion,
  activateOcrRegion: mocks.activateOcrRegion,
  deleteOcrRegion: mocks.deleteOcrRegion,
  runLiveOcrTick: mocks.runLiveOcrTick,
  searchOcrHistory: mocks.searchOcrHistory,
  correctOcrEntry: mocks.correctOcrEntry,
}))
vi.mock('@/api/overlay', async (original) => ({
  ...(await original<typeof import('@/api/overlay')>()),
  hideOverlayWindow: mocks.hideOverlayWindow,
  showOverlayWindow: mocks.showOverlayWindow,
  listenOcrTrigger: mocks.listenOcrTrigger,
  notifyOverlayReady: mocks.notifyOverlayReady,
  runScreenOcr: mocks.runScreenOcr,
}))

beforeEach(() => {
  vi.clearAllMocks()
  mocks.fetchOcrRegions.mockResolvedValue({
    active_region_id: 'reg_1',
    regions: [{ id: 'reg_1', name: '对话框', box: { x1: 100, y1: 500, x2: 1100, y2: 700 } }],
  })
  mocks.runLiveOcrTick.mockResolvedValue({
    ok: true,
    status: 'translated',
    region_id: 'reg_1',
    region_name: '对话框',
    src: 'おはよう、美咲。',
    dst: '早安，美咲。',
    cache_hit: true,
    source: 'ocr',
  })
  mocks.searchOcrHistory.mockResolvedValue({
    total: 1,
    items: [
      {
        id: 'h1',
        ts: 1734300000,
        region_id: 'reg_1',
        region_name: '对话框',
        src: 'おはよう、美咲。',
        dst: '早安，美咲。',
        cache_hit: true,
        source: 'ocr',
        corrected: false,
      },
    ],
  })
  mocks.correctOcrEntry.mockResolvedValue({
    ok: true,
    src: 'おはよう、美咲。',
    dst: '早上好，美崎！',
    locked: true,
    history_updated: 1,
  })
})

test('LiveOcrOverlayPanel 支持区域记忆、连续识别双语展示、历史搜索与局内校对回写', async () => {
  const w = mount(LiveOcrOverlayPanel, { props: { projectId: 'p_d2' } })
  await flushPromises()

  expect(w.text()).toContain('对话框 (1000×200)')

  // 启动连续识别 -> 立即触发首轮 tick 并展示双语与缓存命中提示
  await w.findAll('button').find((b) => b.text().includes('开始连续识别'))!.trigger('click')
  await flushPromises()
  expect(mocks.runLiveOcrTick).toHaveBeenCalledWith('p_d2', {
    region_id: 'reg_1',
    require_focus: true,
    stable_frames: 2,
    reset: true,
  })
  expect(w.text()).toContain('おはよう、美咲。')
  expect(w.text()).toContain('早安，美咲。')
  expect(w.text()).toContain('缓存零费用命中')

  // 暂停连续识别
  await w.findAll('button').find((b) => b.text().includes('暂停连续识别'))!.trigger('click')

  // 点击译文进入局内校对并回写锁定
  await w.get('button[title="校对并锁定回写词库"]').trigger('click')
  await w.get('textarea[aria-label="校对译文"]').setValue('早上好，美崎！')
  await w.findAll('button').find((b) => b.text().includes('回写锁定'))!.trigger('click')
  await flushPromises()
  expect(mocks.correctOcrEntry).toHaveBeenCalledWith('p_d2', 'おはよう、美咲。', '早上好，美崎！', 'reg_1')
  expect(w.text()).toContain('早上好，美崎！')

  // 打开历史搜索
  await w.findAll('button').find((b) => b.text().includes('历史搜索'))!.trigger('click')
  await flushPromises()
  expect(mocks.searchOcrHistory).toHaveBeenCalled()
  expect(w.text()).toContain('おはよう、美咲。')
  w.unmount()
})

test('OverlayApp 挂载时先注册热键监听，就绪后通过 notifyOverlayReady 原子消费首次懒创建积压的截屏请求', async () => {
  vi.spyOn(clientApi, 'waitForBackendReady').mockResolvedValue({
    service: 'KotoDeck API',
    version: '0.10.0',
    ok: true,
    token: 'tok',
  })
  vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({
    projects: [{ id: 'g1', name: 'TestGame', engine: 'renpy', game_dir: 'D:\\G1' }],
  })
  vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValue({
    running: [{ project_id: 'g1', name: 'TestGame', pid: 1001, elapsed_sec: 12 }],
  })
  mocks.listenOcrTrigger.mockResolvedValue(() => {})
  mocks.notifyOverlayReady.mockResolvedValue(true)
  mocks.runScreenOcr.mockResolvedValue({
    ok: true,
    lines: [{ src: 'ただいま', dst: '我回来了' }],
  })

  const w = mount(OverlayApp)
  await flushPromises()
  expect(mocks.listenOcrTrigger).toHaveBeenCalledTimes(1)
  expect(mocks.notifyOverlayReady).toHaveBeenCalledTimes(1)
  expect(mocks.hideOverlayWindow).toHaveBeenCalledTimes(1)

  await new Promise((r) => setTimeout(r, 140))
  await flushPromises()
  expect(mocks.runScreenOcr).toHaveBeenCalledWith('g1', 'auto', 'erase')
  expect(w.text()).toContain('我回来了')
  w.unmount()
})

test('OverlayApp 兼容后端 text 字段并在翻译失败/无译文时展示中文提示而非静默留白', async () => {
  vi.spyOn(clientApi, 'waitForBackendReady').mockResolvedValue({
    service: 'KotoDeck API',
    version: '0.20.2',
    ok: true,
    token: 'tok',
  })
  vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({
    projects: [{ id: 'g1', name: 'TestGame', engine: 'renpy', game_dir: 'D:\\G1' }],
  })
  vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValue({ running: [] })
  mocks.listenOcrTrigger.mockResolvedValue(() => {})
  mocks.notifyOverlayReady.mockResolvedValue(true)
  mocks.runScreenOcr.mockResolvedValue({
    ok: true,
    engine: 'winocr',
    lines: [{ text: 'おはよう', dst: '' }],
    warning: '已识别原文，但翻译失败：模型请求超时',
  })

  const w = mount(OverlayApp)
  await flushPromises()
  await new Promise((r) => setTimeout(r, 140))
  await flushPromises()
  expect(w.text()).toContain('おはよう')
  expect(w.text()).toContain('已识别原文，但翻译失败：模型请求超时')
  expect(w.text()).toContain('暂无译文')
  w.unmount()
})

test('首次 Alt+Q 遇到后端尚未就绪时重试并保留日志入口', async () => {
  const ready = vi.spyOn(clientApi, 'waitForBackendReady').mockRejectedValue(new Error('连接失败'))
  mocks.listenOcrTrigger.mockResolvedValue(() => {})
  mocks.notifyOverlayReady.mockResolvedValue(true)

  const w = mount(OverlayApp)
  await flushPromises()
  expect(ready).toHaveBeenCalledWith(2500)
  expect(w.text()).toContain('本地后端未连接，无法发起截屏 OCR')
  expect(w.text()).toContain('打开日志')
  expect(mocks.runScreenOcr).not.toHaveBeenCalled()
  w.unmount()
  ready.mockRestore()
})

test('OverlayApp 在框选区域过小或取消时保留中文提示条，避免结果区静默空白', async () => {
  vi.spyOn(clientApi, 'waitForBackendReady').mockResolvedValue({
    service: 'KotoDeck API',
    version: '0.20.3',
    ok: true,
    token: 'tok',
  })
  vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({
    projects: [{ id: 'g1', name: 'TestGame', engine: 'renpy', game_dir: 'D:\\G1' }],
  })
  vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValue({ running: [] })
  mocks.listenOcrTrigger.mockResolvedValue(() => {})
  mocks.notifyOverlayReady.mockResolvedValue(true)
  mocks.runScreenOcr.mockResolvedValue({
    ok: true,
    cancelled: true,
    reason_code: 'box_too_small',
    warning: '框选区域过小（需至少 10×10 像素），请按住鼠标左键拖出一个矩形区域',
  })

  const w = mount(OverlayApp)
  await flushPromises()
  await new Promise((r) => setTimeout(r, 140))
  await flushPromises()
  expect(w.text()).toContain('框选区域过小')
  expect(w.text()).not.toContain('识别与译文将显示在这里')
  w.unmount()
})

test('LiveOcrOverlayPanel 在连续识别未识出文字或缺少 API Key 时展示明确中文提示', async () => {
  mocks.runLiveOcrTick.mockResolvedValueOnce({
    ok: true,
    status: 'translated',
    reason_code: 'no_api_key',
    region_id: 'reg_1',
    region_name: '对话框',
    src: 'Hello world',
    dst: '',
    warning: '已识别原文，但尚未配置大模型 API Key 且免费翻译不可用',
  })
  const w = mount(LiveOcrOverlayPanel, { props: { projectId: 'p_d2' } })
  await flushPromises()
  await w.findAll('button').find((b) => b.text().includes('开始连续识别'))!.trigger('click')
  await flushPromises()
  expect(w.text()).toContain('Hello world')
  expect(w.text()).toContain('尚未配置大模型 API Key')
  expect(w.text()).toContain('暂无译文')
  await w.findAll('button').find((b) => b.text().includes('暂停连续识别'))!.trigger('click')
  w.unmount()
})

// 2026-12-26 全面测试报告 #99，Butterfly 的真机锁定词条。
const butterfly = {
  ok: true, status: 'translated', src: 'Skip', dst: '跳过-人工锁定99',
  cache_hit: true, source: 'manual', cache_source: 'manual',
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

async function mountContinuous() {
  const w = mount(LiveOcrOverlayPanel, { props: { projectId: 'Butterfly' } })
  await flushPromises()
  const click = (label: string) => w.findAll('button').find((b) => b.text() === label)!.trigger('click')
  return { w, click }
}

test('跨项目切换时丢弃旧译文、警告及历史，下一项目立刻启动', async () => {
  const tick = deferred<object>()
  const history = deferred<object>()
  mocks.runLiveOcrTick.mockReturnValueOnce(tick.promise)
  mocks.searchOcrHistory.mockReturnValueOnce(history.promise).mockResolvedValue({ items: [] })
  const { w, click } = await mountContinuous()
  try {
    await click('历史搜索')
    await click('开始连续识别')
    await w.setProps({ projectId: 'Witch House' })
    await flushPromises()
    await click('开始连续识别')
    await flushPromises()
    tick.resolve({ ...butterfly, warning: '旧警告' })
    history.resolve({ items: [{ ...butterfly, id: 'old' }] })
    await flushPromises()
    expect(w.text()).not.toContain('人工锁定99')
    expect(w.text()).not.toContain('旧警告')
    expect(w.text()).toContain('早安，美咲。')
    expect(mocks.runLiveOcrTick).toHaveBeenLastCalledWith('Witch House', expect.objectContaining({ reset: true }))
    expect(mocks.searchOcrHistory).toHaveBeenCalledTimes(3)
  } finally {
    w.unmount()
  }
})

test('同项目暂停再启动，旧异常和 finally 不干扰新请求的 650ms 互斥', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const old = deferred<object>()
  const current = deferred<object>()
  mocks.runLiveOcrTick.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise)
  const { w, click } = await mountContinuous()
  try {
    await click('开始连续识别')
    await click('暂停连续识别')
    await click('开始连续识别')
    expect(mocks.runLiveOcrTick).toHaveBeenCalledTimes(2)
    old.reject(new Error('旧请求超时'))
    await flushPromises()
    expect(w.text()).not.toContain('旧请求超时')
    await vi.advanceTimersByTimeAsync(650)
    expect(mocks.runLiveOcrTick).toHaveBeenCalledTimes(2)
    current.resolve({ status: 'unchanged', last: butterfly })
    await flushPromises()
    expect(w.text()).toContain('跳过-人工锁定99')
    expect(w.text()).toContain('人工锁定')
  } finally {
    w.unmount()
    vi.useRealTimers()
  }
})

test('项目往返后旧区域列表无法替换当前项目的区域', async () => {
  const pending = deferred<object>()
  mocks.fetchOcrRegions.mockReturnValueOnce(pending.promise)
  const { w } = await mountContinuous()
  try {
    await w.setProps({ projectId: 'Witch House' })
    await w.setProps({ projectId: 'Butterfly' })
    await flushPromises()
    pending.resolve({ regions: [], active_region_id: '' })
    await flushPromises()
    expect(w.text()).toContain('对话框 (1000×200)')
  } finally {
    w.unmount()
  }
})
