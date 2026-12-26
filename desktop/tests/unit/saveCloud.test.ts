import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import ToastHost from '@/components/ToastHost.vue'
import SavesView from '@/views/SavesView.vue'
import ProjectSavesCard from '@/views/detail/ProjectSavesCard.vue'
import type { CloudSaveFile, SaveSyncResult } from '@/api/system'

const game = { id: 'demo', name: 'Demo', engine: 'renpy', game_dir: 'game' }
const snapshot = { project_id: game.id, id: 'slot1', note: '第一章', created_at: '2026-12-27 01:23' }
const remote = { path: 'demo/saves/slot1.zip', filename: 'slot1.zip', size: 128, etag: '"v1"' }
const warnings = ['云端 bad.zip 损坏，请移除后重试', '本地 broken.zip 无有效元数据，请重新备份']

beforeEach(() => {
  setActivePinia(createPinia())
  useAppStore().projects = [game, { ...game, id: 'second', name: 'Second' }]
})
enableAutoUnmount(afterEach)
afterEach(() => { vi.restoreAllMocks() })

function backend() {
  const state = {
    url: 'https://example.test/dav/',
    backups: [snapshot],
    files: [remote] as CloudSaveFile[],
    sync: { uploaded: ['demo/saves/up.zip'], downloaded: ['a.zip', 'b.zip'], warnings } as SaveSyncResult,
    list: vi.fn(async (_pid: string): Promise<Response> => Response.json({ files: state.files })),
    deleteError: '',
  }
  const posts: { path: string; body: Record<string, unknown> }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, options) => {
    const path = new URL(String(input)).pathname
    const body = JSON.parse(String(options?.body || '{}'))
    if (options?.method === 'POST') posts.push({ path, body })
    switch (path) {
      case '/api/auth/handshake': return Response.json({ token: 'test' })
      case '/api/settings': return Response.json({ settings: { webdav_url: state.url } })
      case '/api/saves': return Response.json({ backups: state.backups })
      case '/api/saves/timeline':
        return Response.json({ groups: state.backups.length ? [{ date: '2026-12-27', count: 1, items: state.backups }] : [] })
      case '/api/saves/cloud/sync': return Response.json({ result: state.sync })
      case '/api/saves/cloud/list': return state.list(body.project_id)
      case '/api/saves/cloud/delete':
      case '/api/saves/delete':
        if (state.deleteError) return Response.json({ error: state.deleteError }, { status: 400 })
        if (path === '/api/saves/delete') state.backups = []
        if (path === '/api/saves/cloud/delete' || body.sync_delete) state.files = []
        return Response.json({ result: {} })
      default:
        if (path.endsWith('/save-dirs')) return Response.json({ candidates: [] })
        throw new Error(path)
    }
  })
  return { state, posts }
}

async function click(wrapper: VueWrapper, label: string) {
  const button = wrapper.findAll('button').find(b => b.text() === label)
  expect(button, label).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}

test.each(['存档中心', '项目详情'])('%s 展示完整部分同步、已传路径及旧版无警告结果', async page => {
  const { state, posts } = backend()
  const view = page === '存档中心' ? mount(SavesView) : mount(ProjectSavesCard, { props: { project: game } })
  const action = page === '存档中心' ? 'WebDAV 同步' : 'WebDAV 云同步'
  await flushPromises()
  await click(view, action)
  expect(posts).toEqual([{ path: '/api/saves/cloud/sync', body: { project_id: game.id, direction: 'both' } }])
  const alert = view.get('[role="alert"]')
  expect(alert.text()).toContain('部分同步，上传 1 份，下载 2 份')
  expect(alert.findAll('ul')[0].findAll('li').map(li => li.text())).toEqual(warnings)
  for (const file of ['demo/saves/up.zip', 'a.zip', 'b.zip']) expect(alert.text()).toContain(file)
  expect(useToastStore().items.some(item => item.type === 'success')).toBe(false)
  state.sync = { uploaded: [], downloaded: [] }
  await click(view, action)
  expect(view.find('[role="alert"]').exists()).toBe(false)
  expect(useToastStore().items.at(-1)).toMatchObject({ type: 'success', message: 'WebDAV 同步完成，上传 0 份，下载 0 份' })
})

test.each(['存档时间线', '项目详情'])('%s 同步删除先确认范围，取消保留，确认后刷新', async page => {
  const { posts } = backend()
  const host = mount(ToastHost)
  const view = page === '项目详情' ? mount(ProjectSavesCard, { props: { project: game } }) : mount(SavesView)
  await flushPromises()
  if (page === '项目详情') await view.get('summary').trigger('click')
  else await click(view, '存档时间线')
  await click(view, '同步删除')
  for (const value of [snapshot.id, snapshot.note, snapshot.created_at, '本地及 WebDAV', '冲突时会停止删除']) {
    expect(host.text()).toContain(value)
  }
  await click(host, '取消')
  expect(posts).toHaveLength(0)
  await click(view, '同步删除')
  await click(host, '同步删除')
  expect(posts).toEqual([{ path: '/api/saves/delete', body: { snap_id: snapshot.id, sync_delete: true } }])
  expect(view.text()).not.toContain(snapshot.note)
})

test('列表中双击同步删除只提交一次，冲突时保留快照并恢复操作', async () => {
  const { state, posts } = backend()
  state.deleteError = '同名快照冲突，已保留本地和云端原件'
  const view = mount(SavesView)
  const host = mount(ToastHost)
  await flushPromises()
  const action = view.get('[title^="同步删除"]')
  await Promise.all([action.trigger('click'), action.trigger('click')])
  expect(host.text()).toContain('两端内容冲突时会停止删除')
  await click(host, '同步删除')
  expect(posts).toEqual([{ path: '/api/saves/delete', body: { snap_id: snapshot.id, sync_delete: true } }])
  expect(host.text()).toContain(state.deleteError)
  expect(view.text()).toContain(snapshot.note)
  expect(view.get('[title^="同步删除"]').attributes('disabled')).toBeUndefined()
})

test('仅有损坏件的零传输仍报告部分同步，切换项目清除旧提示', async () => {
  const { state } = backend()
  state.sync = { uploaded: [], downloaded: [], warnings: [warnings[1]] }
  const view = mount(SavesView)
  await flushPromises()
  await click(view, 'WebDAV 同步')
  expect(view.get('[role="alert"]').text()).toContain('部分同步，上传 0 份，下载 0 份')
  expect(view.text()).toContain(warnings[1])
  await view.findAll('aside button')[1].trigger('click')
  await flushPromises()
  expect(view.text()).not.toContain(warnings[1])
})

test('未配置时隐藏同步删除，时间线仍可仅删本地并提示重新下载', async () => {
  const { state, posts } = backend()
  state.url = '  '
  const host = mount(ToastHost)
  const view = mount(SavesView)
  const card = mount(ProjectSavesCard, { props: { project: game } })
  await flushPromises()
  for (const wrapper of [view, card]) {
    expect(wrapper.text()).toContain('请先在云存档设置中配置')
    expect(wrapper.find('[title^="同步删除"]').exists()).toBe(false)
  }
  await click(view, '存档时间线')
  expect(view.find('[title^="同步删除"]').exists()).toBe(false)
  await click(view, '仅删本地')
  expect(host.text()).toContain('下次双向同步会重新下载')
  await click(host, '仅删除本地')
  expect(posts).toEqual([{ path: '/api/saves/delete', body: { snap_id: snapshot.id, sync_delete: false } }])
})

test('本地零快照仍能仅删云端，取消和确认走真实弹窗，精确传路径和原始 ETag', async () => {
  const { state, posts } = backend()
  state.backups = []
  const view = mount(SavesView)
  const host = mount(ToastHost)
  await flushPromises()
  await click(view, '云端快照')
  expect(view.text()).toContain(remote.path)
  await click(view, '仅删除云端')
  expect(host.text()).toContain(remote.path)
  expect(host.text()).toContain('本地快照会保留')
  expect(host.text()).toContain('重新上传')
  await click(host, '取消')
  expect(posts).toEqual([{ path: '/api/saves/cloud/list', body: { project_id: game.id } }])
  await click(view, '仅删除云端')
  await click(host, '仅删除云端')
  expect(posts.filter(post => post.path.endsWith('/delete'))).toEqual([{
    path: '/api/saves/cloud/delete', body: { project_id: game.id, filename: remote.path, etag: remote.etag },
  }])
  expect(state.list).toHaveBeenCalledTimes(2)
  expect(view.text()).toContain('还没有云端快照')
})

test('云端替换后拒删，刷新列表，保留本地副本', async () => {
  const { state } = backend()
  const view = mount(SavesView)
  const host = mount(ToastHost)
  await flushPromises()
  await click(view, '云端快照')
  await click(view, '仅删除云端')
  state.deleteError = '云端文件已变化，停止删除'
  state.files = [{ ...remote, etag: '"v2"', size: 512 }]
  await click(host, '仅删除云端')
  expect(host.text()).toContain(state.deleteError)
  expect(view.text()).toContain('512 B')
  await click(view, '快照列表')
  expect(view.text()).toContain(snapshot.note)
})

test('无 ETag 重新核对大小，变化停删，再确认仅发送完整路径和项目', async () => {
  const { state, posts } = backend()
  state.files = [{ ...remote, etag: null }]
  const view = mount(SavesView)
  const host = mount(ToastHost)
  await flushPromises()
  await click(view, '云端快照')
  await click(view, '仅删除云端')
  state.files[0].size++
  await click(host, '仅删除云端')
  expect(host.text()).toContain('已停止删除')
  expect(posts.some(post => post.path.endsWith('/delete'))).toBe(false)
  await click(view, '仅删除云端')
  await click(host, '仅删除云端')
  expect(posts.find(post => post.path.endsWith('/delete'))?.body).toEqual({ project_id: game.id, filename: remote.path })
})

test('列表加载失败可刷新，换游戏后忽略旧响应及待确认删除', async () => {
  const { state, posts } = backend()
  const view = mount(SavesView)
  const host = mount(ToastHost)
  state.list.mockResolvedValueOnce(Response.json({ error: '连接失败' }, { status: 400 }))
  await flushPromises()
  await click(view, '云端快照')
  expect(view.get('[role="alert"]').text()).toContain('连接失败')
  let finish!: (res: Response) => void
  state.list.mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve }))
  await click(view, '刷新云端列表')
  state.files = [{ ...remote, path: 'second/saves/slot1.zip' }]
  await view.findAll('aside button')[1].trigger('click')
  await flushPromises()
  finish(Response.json({ files: [remote] }))
  await flushPromises()
  expect(view.text()).toContain(state.files[0].path)
  expect(view.text()).not.toContain(remote.path)
  await click(view, '仅删除云端')
  await view.findAll('aside button')[0].trigger('click')
  await flushPromises()
  await click(host, '仅删除云端')
  expect(posts.some(post => post.path.endsWith('/delete'))).toBe(false)
})
