// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ScanModal from '@/components/ScanModal.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  browsePath: vi.fn(),
  scanGamesRoot: vi.fn(),
  batchOpenProjects: vi.fn(),
  translateLibraryTitles: vi.fn(),
  fetchProjects: vi.fn(),
  autoFillLibraryCovers: vi.fn(),
}))

vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  browsePath: mocks.browsePath,
  scanGamesRoot: mocks.scanGamesRoot,
  fetchProjects: mocks.fetchProjects,
}))

vi.mock('@/api/libraryOrg', async (original) => ({
  ...(await original<typeof import('@/api/libraryOrg')>()),
  batchOpenProjects: mocks.batchOpenProjects,
  translateLibraryTitles: mocks.translateLibraryTitles,
  autoFillLibraryCovers: mocks.autoFillLibraryCovers,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('扫盘命中 My Bully 已移出的安装路径时引导恢复原记录', async () => {
  const id = 'PC_My_Bully_is_My_Lover_8d7fef'
  mocks.scanGamesRoot.mockResolvedValueOnce({ games: [{
    game_dir: 'D:/Telegram Desktop/My Bully is My Lover/【PC】My Bully is My Lover',
    name: 'My Bully is My Lover',
    engine: 'renpy',
    status: 'trashed',
    matched_project_id: id,
  }] })
  const wrapper = mount(ScanModal)
  await wrapper.get('input[type="text"]').setValue('D:/Telegram Desktop/My Bully is My Lover')
  await wrapper.findAll('button').find((b) => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()

  expect(wrapper.text()).toContain('已在回收站，可恢复')
  expect(wrapper.get('input[type="checkbox"]:disabled').element).toHaveProperty('checked', false)
  await wrapper.findAll('button').find((b) => b.text() === '查看回收记录')!.trigger('click')
  expect(wrapper.emitted('openTrash')).toEqual([[id]])
  expect(mocks.batchOpenProjects).not.toHaveBeenCalled()
  wrapper.unmount()
})

test('扫盘将吉里吉里标为实验性离线提取，NScripter 保留仅 OCR', async () => {
  mocks.scanGamesRoot.mockResolvedValueOnce({ games: [
    { game_dir: 'D:/Games/K', name: 'KAG', engine: 'kirikiri' },
    { game_dir: 'D:/Games/N', name: 'NS', engine: 'nscripter' },
  ] })
  const wrapper = mount(ScanModal)
  await wrapper.get('input[type="text"]').setValue('D:/Games')
  await wrapper.findAll('button').find(b => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()
  expect(wrapper.get('span[title*="吉里吉里"]').text()).toBe('离线提取（实验性）')
  expect(wrapper.get('span[title*="NScripter"]').text()).toBe('仅 OCR')
  wrapper.unmount()
})

test('ScanModal 默认跳过已入库项，并将同作品不同版本自动归入同一作品', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()

  mocks.scanGamesRoot.mockResolvedValue({
    root_dir: 'D:\\Games',
    count: 3,
    warning: '已跳过 1 个无法访问的路径，请检查读取权限。D:/Games/locked（没有读取权限）',
    games: [
      {
        game_dir: 'D:\\Games\\AlreadyIn',
        name: 'AlreadyIn',
        engine: 'renpy',
        matched: true,
        status: 'installed',
        matched_project_id: 'already_in',
        matched_project_name: 'AlreadyIn',
      },
      {
        game_dir: 'D:\\Games\\Scarlet Law v1.0',
        name: 'Scarlet Law v1.0',
        engine: 'renpy',
        matched: false,
        status: 'new',
      },
      {
        game_dir: 'D:\\Games\\Scarlet Law v2.0',
        name: 'Scarlet Law v2.0',
        engine: 'renpy',
        matched: false,
        status: 'new',
      },
    ],
  })

  mocks.batchOpenProjects.mockResolvedValueOnce({
    imported: 1,
    merged: 1,
    skipped: 0,
    failed: 0,
    errors: [],
    touched_ids: ['scarlet_law_1'],
    projects: [
      {
        id: 'scarlet_law_1',
        name: 'Scarlet Law',
        engine: 'renpy',
        game_dir: 'D:\\Games\\Scarlet Law v2.0',
        version_count: 2,
      },
    ],
  })

  const w = mount(ScanModal)
  await w.get('input[type="text"]').setValue('D:\\Games')
  await w.findAll('button').find((b) => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()

  // 已入库项不勾选，仅勾选 2 个新发现目录
  expect(w.text()).toContain('已入库')
  expect(w.text()).toContain('已勾选 2 款待入库')
  expect(w.get('[role="status"]').text()).toContain('D:/Games/locked（没有读取权限）')

  await w.findAll('button').find((b) => b.text().includes('入库选中'))!.trigger('click')
  await flushPromises()

  expect(mocks.batchOpenProjects).toHaveBeenCalledTimes(1)
  expect(mocks.batchOpenProjects).toHaveBeenCalledWith({
    auto_group_versions: true,
    items: [
      {
        game_dir: 'D:\\Games\\Scarlet Law v1.0',
        engine: 'renpy',
        force_new: false,
      },
      {
        game_dir: 'D:\\Games\\Scarlet Law v2.0',
        engine: 'renpy',
        force_new: false,
      },
    ],
  })
  expect(app.refreshProjects).toHaveBeenCalledWith({ bingFallbackIds: ['scarlet_law_1'], preserveOrder: true })
  w.unmount()
})

test('autoResolveMissingTitles 默认开启 bing_cover_fallback，且支持 forceRetryTitles 重试未译中文名项目', async () => {
  const app = useAppStore()
  app.setProjects([
    { id: 'already_zh', name: 'Known', title_zh: '已知中文名', cover: 'cover.png', engine: 'renpy', game_dir: 'D:\\G0' },
    { id: 'batch_new', name: 'New Game', engine: 'renpy', game_dir: 'D:\\G1' },
    { id: 'existing_old', name: 'Old Game', cover: 'cover.png', engine: 'unity', game_dir: 'D:\\G2' },
  ])
  mocks.translateLibraryTitles.mockResolvedValue({
    result: { total: 2, updated: 0, skipped: 2, failed: 0, items: [] },
    projects: app.projects,
  })

  await app.autoResolveMissingTitles()
  expect(mocks.translateLibraryTitles).toHaveBeenCalledTimes(1)
  expect(mocks.translateLibraryTitles).toHaveBeenNthCalledWith(1, {
    only_requested_projects: true,
    project_ids: ['batch_new', 'existing_old'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: true,
  })

  // 默认去重不重复请求；当设置页新开启机翻兜底传 forceRetryTitles=true 时仅重试仍缺中文名的项目
  await app.autoResolveMissingTitles()
  expect(mocks.translateLibraryTitles).toHaveBeenCalledTimes(1)
  await app.autoResolveMissingTitles({ forceRetryTitles: true })
  expect(mocks.translateLibraryTitles).toHaveBeenCalledTimes(2)
  expect(mocks.translateLibraryTitles).toHaveBeenNthCalledWith(2, {
    only_requested_projects: true,
    project_ids: ['batch_new', 'existing_old'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: true,
  })
})

test('ScanModal 在后端拦截低置信不同名归并时进入待确认队列，默认单独入库防污染（问题 60）', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()

  mocks.scanGamesRoot.mockResolvedValue({
    root_dir: 'D:\\Games',
    count: 2,
    games: [
      {
        game_dir: 'D:\\Games\\Wordless Christmas Eve',
        name: 'Wordless Christmas Eve',
        engine: 'tyrano',
        matched: false,
        status: 'new',
      },
      {
        game_dir: 'D:\\Games\\The Sky Above (PT-BR)',
        name: 'The Sky Above (PT-BR)',
        engine: 'tyrano',
        matched: true,
        status: 'upgrade_candidate',
        needs_confirm: true,
        auto_merge: false,
        title_similarity: 0.12,
        matched_project_id: 'wordless_christmas',
        matched_project_name: 'Wordless Christmas Eve',
      },
    ],
  })

  mocks.batchOpenProjects
    .mockResolvedValueOnce({
      imported: 1,
      merged: 0,
      skipped: 0,
      failed: 0,
      errors: [],
      touched_ids: ['wordless_christmas'],
      pending_confirmations: [
        {
          game_dir: 'D:\\Games\\The Sky Above (PT-BR)',
          name: 'The Sky Above (PT-BR)',
          engine: 'tyrano',
          match_type: 'hard_fingerprint',
          confidence: 0.58,
          title_similarity: 0.12,
          reason: '标题差异较大，禁止自动归并，请人工确认',
          matched_project_id: 'wordless_christmas',
          matched_project_name: 'Wordless Christmas Eve',
        },
      ],
      projects: [
        {
          id: 'wordless_christmas',
          name: 'Wordless Christmas Eve',
          engine: 'tyrano',
          game_dir: 'D:\\Games\\Wordless Christmas Eve',
        },
      ],
    })
    .mockResolvedValueOnce({
      imported: 1,
      merged: 0,
      skipped: 0,
      failed: 0,
      errors: [],
      touched_ids: ['the_sky_above'],
      pending_confirmations: [],
      projects: [
        {
          id: 'wordless_christmas',
          name: 'Wordless Christmas Eve',
          engine: 'tyrano',
          game_dir: 'D:\\Games\\Wordless Christmas Eve',
        },
        {
          id: 'the_sky_above',
          name: 'The Sky Above (PT-BR)',
          engine: 'tyrano',
          game_dir: 'D:\\Games\\The Sky Above (PT-BR)',
        },
      ],
    })

  const w = mount(ScanModal)
  await w.get('input[type="text"]').setValue('D:\\Games')
  await w.findAll('button').find((b) => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()

  expect(w.text()).toContain('疑似关联（需确认）')
  await w.findAll('button').find((b) => b.text().includes('入库选中'))!.trigger('click')
  await flushPromises()

  // 第一次入库对 needs_confirm 项不自动带 attach_to_project_id
  expect(mocks.batchOpenProjects).toHaveBeenNthCalledWith(1, {
    auto_group_versions: true,
    items: [
      { game_dir: 'D:\\Games\\Wordless Christmas Eve', engine: 'tyrano', force_new: false },
      { game_dir: 'D:\\Games\\The Sky Above (PT-BR)', engine: 'tyrano', force_new: false },
    ],
  })

  // 切换到待确认归并队列，默认选中「单独入库（推荐）」
  expect(w.text()).toContain('待确认归并队列 (1)')
  expect(w.text()).toContain('标题相似度 12%')
  await w.findAll('button').find((b) => b.text().includes('确认并完成入库'))!.trigger('click')
  await flushPromises()

  expect(mocks.batchOpenProjects).toHaveBeenNthCalledWith(2, {
    auto_group_versions: true,
    items: [
      { game_dir: 'D:\\Games\\The Sky Above (PT-BR)', engine: 'tyrano', force_new: true },
    ],
  })
  w.unmount()
})

test('ScanModal 取消勾选 Bing 搜图兜底后，autoResolveMissingTitles 实际传递 bing_cover_fallback=false', async () => {
  const app = useAppStore()
  const refreshSpy = vi.spyOn(app, 'refreshProjects').mockResolvedValue()

  mocks.scanGamesRoot.mockResolvedValue({
    root_dir: 'D:\\Games',
    count: 1,
    games: [
      {
        game_dir: 'D:\\Games\\NoBingGame',
        name: 'NoBingGame',
        engine: 'renpy',
        matched: false,
        status: 'new',
      },
    ],
  })
  mocks.batchOpenProjects.mockResolvedValueOnce({
    imported: 1,
    merged: 0,
    skipped: 0,
    failed: 0,
    errors: [],
    touched_ids: ['no_bing_1'],
    projects: [{ id: 'no_bing_1', name: 'NoBingGame', engine: 'renpy', game_dir: 'D:\\Games\\NoBingGame' }],
  })

  const w = mount(ScanModal)
  await w.get('input[type="text"]').setValue('D:\\Games')
  await w.findAll('button').find((b) => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()

  const bingCheckbox = w
    .findAll('label')
    .find((l) => l.text().includes('Bing 搜图兜底'))!
    .get('input[type="checkbox"]')
  await bingCheckbox.setValue(false)
  await w.findAll('button').find((b) => b.text().includes('入库选中'))!.trigger('click')
  await flushPromises()

  expect(refreshSpy).toHaveBeenCalledWith({
    bingFallbackIds: [],
    disableBingIds: ['no_bing_1'],
    preserveOrder: true,
  })
  w.unmount()

  refreshSpy.mockRestore()
  mocks.translateLibraryTitles.mockResolvedValue({
    result: { total: 1, updated: 0, skipped: 0, failed: 0, items: [] },
    projects: app.projects,
  })
  await app.autoResolveMissingTitles({ disableBingIds: ['no_bing_1'] })
  expect(mocks.translateLibraryTitles).toHaveBeenCalledWith({
    only_requested_projects: true,
    project_ids: ['no_bing_1'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: false,
  })
})

test('ScanModal 在扫盘接口报错（如 PermissionError）时在弹窗内持久显示错误横幅而非静默 0 款（问题 63）', async () => {
  mocks.scanGamesRoot.mockRejectedValueOnce(new Error('PermissionError: meta.json locked'))
  const w = mount(ScanModal)
  await w.get('input[type="text"]').setValue('D:\\Games')
  await w.findAll('button').find((b) => b.text().includes('开始扫描'))!.trigger('click')
  await flushPromises()

  const alert = w.find('[role="alert"]')
  expect(alert.exists()).toBe(true)
  expect(alert.text()).toContain('扫盘失败')
  expect(alert.text()).toContain('PermissionError: meta.json locked')
  w.unmount()
})
