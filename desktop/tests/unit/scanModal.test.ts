// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ScanModal from '@/components/ScanModal.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  browsePath: vi.fn(),
  scanGamesRoot: vi.fn(),
  openProject: vi.fn(),
}))

vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  browsePath: mocks.browsePath,
  scanGamesRoot: mocks.scanGamesRoot,
  openProject: mocks.openProject,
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

  mocks.openProject
    .mockResolvedValueOnce({
      project: { id: 'scarlet_law_1', name: 'Scarlet Law', engine: 'renpy', game_dir: 'D:\\Games\\Scarlet Law v1.0' },
    })
    .mockResolvedValueOnce({
      need_confirm: true,
      matched_project: {
        id: 'scarlet_law_1',
        name: 'Scarlet Law',
        engine: 'renpy',
        game_dir: 'D:\\Games\\Scarlet Law v1.0',
      },
    })
    .mockResolvedValueOnce({
      attached: true,
      project: {
        id: 'scarlet_law_1',
        name: 'Scarlet Law',
        engine: 'renpy',
        game_dir: 'D:\\Games\\Scarlet Law v2.0',
        version_count: 2,
      },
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

  expect(mocks.openProject).toHaveBeenNthCalledWith(1, {
    game_dir: 'D:\\Games\\Scarlet Law v1.0',
    engine: 'renpy',
    force_new: false,
    auto_scrape: true,
  })
  expect(mocks.openProject).toHaveBeenNthCalledWith(2, {
    game_dir: 'D:\\Games\\Scarlet Law v2.0',
    engine: 'renpy',
    force_new: false,
    auto_scrape: true,
  })
  expect(mocks.openProject).toHaveBeenNthCalledWith(3, {
    game_dir: 'D:\\Games\\Scarlet Law v2.0',
    engine: 'renpy',
    attach_to_project_id: 'scarlet_law_1',
  })
  w.unmount()
})
