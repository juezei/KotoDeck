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

test('ScanModal 默认跳过已入库项，并将同作品不同版本自动归入同一作品', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()

  mocks.scanGamesRoot.mockResolvedValue({
    root_dir: 'D:\\Games',
    count: 3,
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
  expect(app.refreshProjects).toHaveBeenCalledWith({ bingFallbackIds: ['scarlet_law_1'] })
  w.unmount()
})

test('autoResolveMissingTitles 仅对显式传入的 bingFallbackIds 启用 Bing 兜底，消费后不粘滞污染后续项目', async () => {
  const app = useAppStore()
  app.setProjects([
    { id: 'batch_new', name: 'New Game', engine: 'renpy', game_dir: 'D:\\G1' },
    { id: 'existing_old', name: 'Old Game', engine: 'unity', game_dir: 'D:\\G2' },
  ])
  mocks.translateLibraryTitles.mockResolvedValue({
    result: { total: 1, updated: 0, skipped: 1, failed: 0, items: [] },
    projects: app.projects,
  })

  await app.autoResolveMissingTitles({ bingFallbackIds: ['batch_new'] })

  expect(mocks.translateLibraryTitles).toHaveBeenCalledTimes(2)
  expect(mocks.translateLibraryTitles).toHaveBeenNthCalledWith(1, {
    project_ids: ['batch_new'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: true,
  })
  expect(mocks.translateLibraryTitles).toHaveBeenNthCalledWith(2, {
    project_ids: ['existing_old'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: false,
  })

  // 后续新增普通项目时不再隐式携带 bing_cover_fallback=true
  app.upsertProject({ id: 'single_add', name: 'Single Add', engine: 'rpgmaker', game_dir: 'D:\\G3' })
  await app.autoResolveMissingTitles()
  expect(mocks.translateLibraryTitles).toHaveBeenNthCalledWith(3, {
    project_ids: ['single_add'],
    force: false,
    use_online_db: true,
    bing_cover_fallback: false,
  })
})
