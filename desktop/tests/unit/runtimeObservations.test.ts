import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import RuntimeObservationsPanel from '@/components/RuntimeObservationsPanel.vue'
import OverlayApp from '@/OverlayApp.vue'
import type { ObservationPage, RuntimeObservation } from '@/api/runtimeObservations'

const native = vi.hoisted(() => ({ label: 'overlay', hide: vi.fn(), show: vi.fn(), isVisible: vi.fn(), listen: vi.fn() }))
vi.mock('@tauri-apps/api/window', () => ({ getCurrentWindow: () => native }))
vi.mock('@tauri-apps/api/event', () => ({ listen: native.listen }))
vi.mock('@/api/overlay', async (original) => ({
  ...await original<typeof import('@/api/overlay')>(),
  isTauriRuntime: () => true,
  syncNativeBridgeToBackend: () => Promise.resolve(true),
  notifyOverlayReady: () => Promise.resolve(false),
}))

const installation = 'inst_1'
const projectId = 'The Charlie’s Trial'
// Short samples from the real Ren'Py script used by the runtime backend regression.
const original = "Charlie's parents' house always smelled of reheated coffee and machine oil."
const observed = 'Charlie always said no, and always ended up saying yes.'
const row: RuntimeObservation = {
  installation, source: 'runtime_missed', region: '', text: original, first: 1798590000, last: 1798590100,
  count: 1, status: 'untranslated', action: '待译', similar: '', review: false,
}

type RequestBody = Record<string, unknown>
type Handler = (body: RequestBody, init: RequestInit) => Response | Promise<Response>
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const page = (items: RuntimeObservation[] = [], overrides: Partial<ObservationPage> = {}): ObservationPage => ({
  installation, items, total: items.length, paused: false, renpy_refresh_available: true, loopback_available: false,
  pending_count: 0, pending_characters: 0, project: null, ...overrides,
})

let wrapper: VueWrapper | undefined
let requests: Array<{ path: string; body: RequestBody }>

function mockApi(handlers: Record<string, Handler>) {
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = new URL(url).pathname
    if (path.endsWith('/auth/handshake')) return json({ ok: true, token: 'runtime-test' })
    const body = init.body ? JSON.parse(String(init.body)) as RequestBody : {}
    requests.push({ path, body })
    const op = path.endsWith('/runtime-observations') ? String(body.op) : path.split('/').at(-1)!
    const handler = handlers[op]
    return handler ? handler(body, init) : json({ error: 'Unexpected test operation ' + op }, 500)
  }))
}

async function mountPanel(installId: string | undefined = installation) {
  wrapper = mount(RuntimeObservationsPanel, { props: { projectId, installation: installId } })
  await flushPromises()
  return wrapper
}

async function click(label: string) {
  await wrapper!.findAll('button').find((button) => button.text() === label)!.trigger('click')
  await flushPromises()
}

async function mountCompanion(handlers: Record<string, Handler>) {
  mockApi({ projects: () => json({ projects: [{ id: projectId, engine: 'renpy' }] }), ...handlers })
  wrapper = mount(OverlayApp)
  await flushPromises()
  await click('运行期查漏')
  await vi.dynamicImportSettled()
  await flushPromises()
  return wrapper
}

function notifyCompanionHidden() {
  const [, handler, options] = native.listen.mock.calls.find(([event]) => event === 'kotodeck://overlay-hidden')!
  expect(options).toEqual({ target: 'overlay' })
  handler()
}

function calls(op: string) {
  return requests.filter(({ body }) => body.op === op).map(({ body }) => body)
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

beforeEach(() => {
  requests = []
  vi.clearAllMocks()
  native.hide.mockResolvedValue(undefined)
  native.show.mockResolvedValue(undefined)
  native.isVisible.mockResolvedValue(true)
  native.listen.mockResolvedValue(vi.fn())
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

test('reviews three matches and deduplicates real sample text before estimate and explicit task submission', async () => {
  const ocr = { ...row, text: observed, source: 'ocr', region: '-600,20,-20,90', status: 'ocr_review',
    action: 'OCR 待校对', similar: original, review: true } as const
  const locatedTwice = { ...row, source: 'ocr', region: '10,20,600,90' }
  const translated = { ...row, text: '已有译文示例', status: 'check_mount', action: '已有译文，检查挂载' } as const
  let reviewed = false
  mockApi({
    list: (body) => {
      if (body.confirm) reviewed = true
      const novel = reviewed ? { ...ocr, status: 'confirmed', review: false, action: '已收录，待译' } as const : ocr
      return json(page([row, locatedTwice, translated, novel]))
    },
    estimate: () => json({ estimated: { missing_lines: 2, cost_cny: 0.0142, batches: 1 }, price_label: '参考价' }),
    translate: () => json({ task_id: 'existing-task', queue_id: 'existing-queue' }),
  })
  const panel = await mountPanel()
  expect(panel.text()).toContain('已有译文，检查挂载')
  expect(panel.text()).not.toContain('查看挂载检查')
  await panel.setProps({ canInspectMount: true })
  await click('查看挂载检查')
  expect(panel.emitted('openHealth')).toHaveLength(1)
  expect(panel.findAll('li')[2].find('input').exists()).toBe(false)
  await click('预览收录')
  expect(panel.text()).toContain('可能对应的静态原文')
  expect(calls('list')).toHaveLength(1)
  await click('确认收录原文')
  expect(calls('list')[1]).toEqual({ op: 'list', offset: 0, installation, confirm: observed, source: 'ocr', region: ocr.region })
  const boxes = panel.findAll('input[type=checkbox]')
  await boxes[0].setValue(true)
  expect(boxes[1].element).toHaveProperty('checked', true)
  await boxes[2].setValue(true)
  expect(panel.text()).toContain('已选 2 条唯一原文')
  await click('估算所选费用')
  expect(calls('estimate')).toEqual([{ op: 'estimate', installation, texts: [original, observed] }])
  expect(panel.text()).toContain('¥0.0142')
  expect(requests.some(({ path }) => path.endsWith('/translate'))).toBe(false)
  await click('确认提交翻译任务')
  expect(requests.at(-1)).toEqual({ path: '/api/projects/' + encodeURIComponent(projectId) + '/translate',
    body: { runtime_selection: { installation, texts: [original, observed], confirmed: true } } })
  expect(panel.emitted('task')).toEqual([['existing-task']])
})

test('refreshes missed files, pauses, downloads all records and confirms clearing', async () => {
  mockApi({
    list: () => json(page([row])),
    refresh: () => json(page([row], { result: { status: 'refreshed', imported: 0, repeated: 1 } })),
    pause: (body) => json(page([row], { paused: Boolean(body.paused) })),
    export: () => json(page([row], { export: { version: 1, project_id: projectId, installation, items: [row] } })),
    clear: () => json(page([], { paused: true })),
  })
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const createUrl = vi.fn(() => 'blob:runtime-test')
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = createUrl
    static revokeObjectURL = vi.fn()
  })
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const panel = await mountPanel('')
  expect(calls('list')[0]).not.toHaveProperty('installation')
  await click('读取漏翻文件')
  expect(panel.text()).toContain('新增 0 条 · 已读 1 条')
  await click('暂停观察')
  expect(calls('pause')[0]).toEqual({ op: 'pause', installation, paused: true, offset: 0 })
  expect(panel.text()).toContain('观察已暂停')
  await click('导出 JSON')
  expect(download).toHaveBeenCalledOnce()
  expect(createUrl.mock.calls).toHaveLength(1)
  await click('清空观察')
  expect(calls('clear')).toHaveLength(0)
  await click('确认清空观察')
  expect(calls('clear')[0]).toEqual({ op: 'clear', installation, confirm: true, offset: 0 })
  expect(panel.text()).toContain('已清空观察记录')
  expect(panel.text()).not.toContain(original)
  await vi.advanceTimersByTimeAsync(1000)
})

test('polls local stable OCR serially and stops the old session on install switch', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const first = deferred<Response>()
  const late = deferred<Response>()
  const box = [-620, 20, -20, 90]
  mockApi({
    list: (body) => json(page([], { installation: String(body.installation) })),
    capture: () => json({ ok: true, box }),
    'ocr-start': () => json({ session: 'first-session' }),
    'ocr-tick': () => calls('ocr-tick').length === 1 ? first.promise : late.promise,
    'ocr-stop': () => json({ status: 'stopped' }),
  })
  const panel = await mountPanel()
  await click('框选并开始观察 OCR')
  expect(calls('ocr-start')).toEqual([{ op: 'ocr-start', installation, box }])
  await vi.advanceTimersByTimeAsync(2800)
  expect(calls('ocr-tick')).toHaveLength(1)
  first.resolve(json({ status: 'stabilizing' }))
  await flushPromises()
  expect(panel.text()).toContain('等待画面稳定')
  await vi.advanceTimersByTimeAsync(950)
  expect(calls('ocr-tick')).toHaveLength(2)
  await panel.setProps({ installation: 'inst_2' })
  late.resolve(json({ status: 'recorded', text: observed }))
  await flushPromises()
  expect(calls('ocr-stop')).toEqual([{ op: 'ocr-stop', installation, session: 'first-session' }])
  expect(panel.text()).toContain('inst_2')
  expect(panel.text()).not.toContain('已记录 · 请在下方审查')
  await vi.advanceTimersByTimeAsync(3000)
  expect(calls('ocr-tick')).toHaveLength(2)
  expect(requests.some(({ path }) => ['/translate', '/image', '/screen'].some((suffix) => path.endsWith(suffix)))).toBe(false)
})

test('stops a session whose start response arrives after unmount', async () => {
  const late = deferred<Response>()
  mockApi({
    list: () => json(page()), capture: () => json({ ok: true, box: [0, 0, 50, 50] }),
    'ocr-start': () => late.promise, 'ocr-stop': () => json({ status: 'stopped' }),
  })
  const panel = await mountPanel()
  await click('框选并开始观察 OCR')
  panel.unmount()
  wrapper = undefined
  late.resolve(json({ session: 'late-session' }))
  await flushPromises()
  expect(calls('ocr-stop')).toEqual([{ op: 'ocr-stop', installation, session: 'late-session' }])
  expect(calls('ocr-tick')).toHaveLength(0)
})

test('invalidates a quote on a same-project installation conflict before any subsequent submission', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const next = 'inst_2'
  mockApi({
    list: (body) => body.installation ? json({ error: '当前安装已切换' }, 409) :
      calls('list').length === 1 ? json(page([row])) : json(page([], { installation: next })),
    estimate: () => json({ estimated: { missing_lines: 1, cost_cny: 0.01, batches: 1 }, price_label: '参考价' }),
  })
  const panel = await mountPanel('')
  await panel.get('input[type=checkbox]').setValue(true)
  await click('估算所选费用')
  await vi.advanceTimersByTimeAsync(3000)
  expect(panel.get('[role=alert]').text()).toContain('当前安装已切换')
  expect(panel.text()).not.toContain('确认提交翻译任务')
  await click('刷新观察')
  expect(calls('list')[2]).toEqual({ op: 'list', offset: 0 })
  expect(panel.text()).toContain('安装 ' + next)
  expect(panel.text()).not.toContain('已选')
  expect(requests.some(({ path }) => path.endsWith('/translate'))).toBe(false)
})

test('shows a bad request, preserves selection and consumes the quote on a failed submission', async () => {
  mockApi({
    list: () => json(page([row])),
    estimate: () => json({ estimated: { missing_lines: 1, cost_cny: 0.01, batches: 1 }, price_label: '参考价' }),
    translate: () => json({ error: '请先配置模型' }, 400),
  })
  const panel = await mountPanel()
  await panel.get('input[type=checkbox]').setValue(true)
  await click('估算所选费用')
  expect(requests.filter(({ path }) => path.endsWith('/translate'))).toHaveLength(0)
  await click('确认提交翻译任务')
  expect(panel.get('[role=alert]').text()).toBe('请先配置模型')
  expect(panel.get('input[type=checkbox]').element).toHaveProperty('checked', true)
  expect(panel.text()).not.toContain('确认提交翻译任务')
  await click('估算所选费用')
  expect(requests.filter(({ path }) => path.endsWith('/translate'))).toHaveLength(1)
  expect(panel.emitted('task')).toBeUndefined()
})

test('external companion hide discards a quote and stops the bound OCR session before reopening', async () => {
  const companion = await mountCompanion({
    list: () => json(page([row])),
    capture: () => json({ ok: true, box: [0, 0, 50, 50] }),
    'ocr-start': () => json({ session: 'hidden-session' }),
    'ocr-stop': () => json({ status: 'stopped' }),
    estimate: () => json({ estimated: { missing_lines: 1, cost_cny: 0.01, batches: 1 }, price_label: '参考价' }),
  })
  await companion.get('input[type=checkbox]').setValue(true)
  await click('估算所选费用')
  await click('框选并开始观察 OCR')
  expect(companion.text()).toContain('确认提交翻译任务')
  expect(companion.text()).toContain('停止 OCR')
  notifyCompanionHidden()
  await flushPromises()
  expect(companion.find('[aria-label="运行期查漏"]').exists()).toBe(false)
  expect(calls('ocr-stop')).toEqual([{ op: 'ocr-stop', installation, session: 'hidden-session' }])
  await click('运行期查漏')
  expect(companion.get('input[type=checkbox]').element).toHaveProperty('checked', false)
  expect(companion.text()).not.toContain('确认提交翻译任务')
  expect(requests.filter(({ path }) => path.endsWith('/translate'))).toHaveLength(0)
})

test('a late picker result cannot reshow an externally hidden companion or start OCR', async () => {
  const capture = deferred<Response>()
  await mountCompanion({ list: () => json(page()), capture: () => capture.promise })
  await click('框选并开始观察 OCR')
  expect(native.hide).toHaveBeenCalledOnce()
  expect(requests.filter(({ path }) => path.endsWith('/capture'))).toHaveLength(1)
  notifyCompanionHidden()
  await flushPromises()
  capture.resolve(json({ ok: true, box: [0, 0, 50, 50] }))
  await flushPromises()
  expect(native.show).not.toHaveBeenCalled()
  expect(calls('ocr-start')).toHaveLength(0)
})

test('discards an initial list response that arrives after the installation changes', async () => {
  const late = deferred<Response>()
  mockApi({
    list: (body) => body.installation === installation ? late.promise : json(page([], { installation: 'next' })),
  })
  const panel = await mountPanel()
  await panel.setProps({ installation: 'next' })
  late.resolve(json(page([row])))
  await flushPromises()
  expect(panel.text()).toContain('安装 next')
  expect(panel.text()).not.toContain(original)
  expect(panel.find('[role=alert]').exists()).toBe(false)
})

test('drops a late estimate instead of arming translation for a different installation', async () => {
  const late = deferred<Response>()
  mockApi({
    list: (body) => json(body.installation === installation ? page([row]) : page([], { installation: 'next' })),
    estimate: () => late.promise,
  })
  const panel = await mountPanel()
  await panel.get('input[type=checkbox]').setValue(true)
  await click('估算所选费用')
  await panel.setProps({ installation: 'next' })
  late.resolve(json({ estimated: { missing_lines: 1, cost_cny: 0.01, batches: 1 }, price_label: '参考价' }))
  await flushPromises()
  expect(panel.text()).toContain('安装 next')
  expect(panel.text()).not.toContain('确认提交翻译任务')
  expect(panel.text()).not.toContain(original)
})

test('restores the window after cancelling its native picker, with no session or model request', async () => {
  mockApi({ list: () => json(page()), capture: () => json({ ok: true, cancelled: true }) })
  const panel = await mountPanel()
  await click('框选并开始观察 OCR')
  expect(native.hide).toHaveBeenCalled()
  expect(native.show).toHaveBeenCalled()
  expect(calls('ocr-start')).toHaveLength(0)
  expect(panel.findAll('button').find((button) => button.text() === '框选并开始观察 OCR')!.attributes('disabled'))
    .toBeUndefined()
  expect(requests.map(({ path }) => path.split('/').at(-1))).toEqual(['runtime-observations', 'capture'])
})
