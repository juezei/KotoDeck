// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import LibraryCollectionsBar from '@/components/LibraryCollectionsBar.vue'
import ProjectLaunchOptionsSection from '@/components/ProjectLaunchOptionsSection.vue'
import SaveTimelineList from '@/components/SaveTimelineList.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  fetchSmartCollections: vi.fn(),
  saveSmartCollection: vi.fn(),
  deleteSmartCollection: vi.fn(),
  batchOrganizeLibrary: vi.fn(),
  migrateProjectDir: vi.fn(),
  launchProject: vi.fn(),
  updateProjectMeta: vi.fn(),
  browsePath: vi.fn(),
}))

vi.mock('@/api/libraryOrg', async (original) => ({
  ...(await original<typeof import('@/api/libraryOrg')>()),
  fetchSmartCollections: mocks.fetchSmartCollections,
  saveSmartCollection: mocks.saveSmartCollection,
  deleteSmartCollection: mocks.deleteSmartCollection,
  batchOrganizeLibrary: mocks.batchOrganizeLibrary,
  migrateProjectDir: mocks.migrateProjectDir,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  launchProject: mocks.launchProject,
  updateProjectMeta: mocks.updateProjectMeta,
  browsePath: mocks.browsePath,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('LibraryCollectionsBar 展示智能集合并支持新建集合与批量整理', async () => {
  const cols = [
    { id: 'builtin:all', name: '全部游戏', builtin: true, rules: {}, count: 2, project_ids: ['p1', 'p2'] },
    { id: 'builtin:favorite', name: '我的收藏', builtin: true, rules: { favorite: true }, count: 1, project_ids: ['p1'] },
  ]
  mocks.fetchSmartCollections.mockResolvedValue({ collections: cols })
  mocks.batchOrganizeLibrary.mockResolvedValue({
    result: { ok: true, updated: 2, projects: [] },
  })

  const w = mount(LibraryCollectionsBar, {
    props: { activeCollectionId: '', batchMode: true, selectedIds: ['p1'], visibleIds: ['p1', 'p2', 'p3'] },
  })
  await flushPromises()

  expect(w.text()).toContain('我的收藏')
  expect(w.text()).toContain('已选 1 款')

  await w.findAll('button').find((b) => b.text().includes('全选当前 (3)'))!.trigger('click')
  expect(w.emitted('setSelection')?.[0]).toEqual([['p1', 'p2', 'p3']])

  await w.setProps({ selectedIds: ['p1', 'p2'] })
  await w.findAll('button').find((b) => b.text().includes('设为收藏'))!.trigger('click')
  await flushPromises()
  expect(mocks.batchOrganizeLibrary).toHaveBeenCalledWith({
    project_ids: ['p1', 'p2'],
    favorite: true,
  })
  w.unmount()
})

test('ProjectLaunchOptionsSection 支持保存启动参数、退出备份、原版启动与目录迁移', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  mocks.updateProjectMeta.mockResolvedValue({
    result: { ok: true },
    project: { id: 'p1', name: 'Demo', engine: 'renpy', game_dir: 'D:/Demo', launch_args: '--windowed', backup_on_exit: true },
  })
  mocks.launchProject.mockResolvedValue({
    result: { launched: 'D:/Demo/Game.exe', pid: 100, auto_mounted: false, vanilla: true },
    project: { id: 'p1', name: 'Demo', engine: 'renpy', game_dir: 'D:/Demo' },
  })
  mocks.migrateProjectDir.mockResolvedValue({
    result: { ok: true, mode: 'relocate', old_dir: 'D:/Demo', new_dir: 'E:/Demo', exe_path: 'E:/Demo/Game.exe' },
    project: { id: 'p1', name: 'Demo', engine: 'renpy', game_dir: 'E:/Demo' },
  })

  const w = mount(ProjectLaunchOptionsSection, {
    props: { project: { id: 'p1', name: 'Demo', engine: 'renpy', game_dir: 'D:/Demo' } },
  })
  await w.get('input[placeholder*="--windowed"]').setValue('--windowed')
  await w.get('select[aria-label="退出备份策略"]').setValue('on')
  await w.findAll('button').find((b) => b.text().includes('保存启动设置'))!.trigger('click')
  await flushPromises()
  expect(mocks.updateProjectMeta).toHaveBeenCalledWith('p1', {
    launch_args: '--windowed',
    backup_on_exit: true,
  })

  await w.findAll('button').find((b) => b.text().includes('原版启动'))!.trigger('click')
  await flushPromises()
  expect(mocks.launchProject).toHaveBeenCalledWith('p1', { vanilla: true })

  await w.get('input[placeholder*="目标新目录"]').setValue('E:/Demo')
  await w.findAll('button').find((b) => b.text().includes('执行迁移'))!.trigger('click')
  await flushPromises()
  expect(mocks.migrateProjectDir).toHaveBeenCalledWith({
    project_id: 'p1',
    new_game_dir: 'E:/Demo',
    mode: 'relocate',
  })
  w.unmount()
})

test('SaveTimelineList 按日期分组展示存档时间线与大小变化', () => {
  const w = mount(SaveTimelineList, {
    props: {
      loading: false,
      groups: [
        {
          date: '2026-12-17',
          count: 1,
          items: [
            {
              id: 's1',
              project_id: 'p1',
              game_name: 'Demo',
              note: '退出游戏后自动备份',
              kind: 'auto_exit',
              date: '2026-12-17',
              time_str: '12:30:00',
              raw_size: 2048,
              delta_bytes: 512,
            },
          ],
        },
      ],
    },
  })
  expect(w.text()).toContain('2026-12-17')
  expect(w.text()).toContain('退出后自动')
  expect(w.text()).toContain('+512 B')
  w.unmount()
})

test('游戏名称显示方式支持突出中文、仅中文、突出原名与仅原名四种模式实时切换', async () => {
  const { getProjectDisplayTitle, getProjectSubtitle } = await import('@/api/projects')
  const { setTitleDisplayMode } = await import('@/constants/titleDisplay')
  const sample = {
    id: 'winter_1',
    name: 'Winter Memories v1.2',
    title_zh: '冬日狂想曲',
    original_title: 'Winter Memories',
    engine: 'rpgmaker',
  }

  setTitleDisplayMode('zh_primary')
  expect(getProjectDisplayTitle(sample)).toBe('冬日狂想曲')
  expect(getProjectSubtitle(sample)).toBe('Winter Memories')

  setTitleDisplayMode('zh_only')
  expect(getProjectDisplayTitle(sample)).toBe('冬日狂想曲')
  expect(getProjectSubtitle(sample)).toBe('')

  setTitleDisplayMode('orig_primary')
  expect(getProjectDisplayTitle(sample)).toBe('Winter Memories')
  expect(getProjectSubtitle(sample)).toBe('冬日狂想曲')

  setTitleDisplayMode('orig_only')
  expect(getProjectDisplayTitle(sample)).toBe('Winter Memories')
  expect(getProjectSubtitle(sample)).toBe('')

  setTitleDisplayMode('zh_primary')
})

test('LibraryStatsModal 按 Escape 键关闭弹窗', async () => {
  const { default: LibraryStatsModal } = await import('@/components/LibraryStatsModal.vue')
  const projectsApi = await import('@/api/projects')
  const spy = vi.spyOn(projectsApi, 'fetchLibraryAnalytics').mockResolvedValue({
    year: 2026,
    available_years: [2026],
    overview: {
      total_games: 1,
      total_play_seconds: 60,
      total_launches: 1,
      translated_games: 0,
      covered_games: 1,
      missing_meta_games: 0,
      active_days: 1,
      longest_streak: 1,
      peak_day: '2026-12-23',
      peak_day_seconds: 60,
    },
    status_counts: { unplayed: 1 },
    engine_counts: { renpy: 1 },
    top_played: [],
    heatmap: [],
  })
  const w = mount(LibraryStatsModal)
  await flushPromises()
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  expect(w.emitted('close')?.length).toBe(1)
  w.unmount()
  spy.mockRestore()
})

