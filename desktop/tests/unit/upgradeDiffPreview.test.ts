// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ProjectVersionsSection from '@/components/ProjectVersionsSection.vue'
import UpgradeDiffPreview from '@/components/UpgradeDiffPreview.vue'
import { useAppStore } from '@/stores/app'

const mocks = vi.hoisted(() => ({
  previewProjectUpgrade: vi.fn(),
  launchProject: vi.fn(),
  manageProjectInstallations: vi.fn(),
  browsePath: vi.fn(),
}))

vi.mock('@/api/upgradeDiff', async (original) => ({
  ...(await original<typeof import('@/api/upgradeDiff')>()),
  previewProjectUpgrade: mocks.previewProjectUpgrade,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  launchProject: mocks.launchProject,
  manageProjectInstallations: mocks.manageProjectInstallations,
  browsePath: mocks.browsePath,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('UpgradeDiffPreview 展示可复用/新增/变更/失效/冲突五类差异并支持切换查看明细', async () => {
  mocks.previewProjectUpgrade.mockResolvedValue({
    preview: {
      old_game_dir: 'D:/Game_v1',
      new_game_dir: 'D:/Game_v2',
      old_engine: 'renpy',
      new_engine: 'renpy',
      old_version_preserved: true,
      reuse_rate: 50.0,
      counts: {
        old_unique: 3,
        new_unique: 4,
        reusable: 2,
        added: 1,
        changed: 1,
        obsolete: 1,
        conflicts: 1,
        need_translate: 2,
      },
      samples: {
        reusable: [{ src: 'おはよう', dst: '早安', source: 'llm', locked: false }],
        added: [{ src: '新規台詞' }],
        changed: [{ old_src: '旧句', new_src: '新句', old_dst: '旧译', similarity: 80, locked: true }],
        obsolete: [{ src: '削除済' , dst: '已删', locked: false }],
        conflicts: [{ src: '新句', dst: '旧译', kind: 'locked_changed', reason: '人工锁定句在新版发生改写' }],
      },
    },
  })

  const w = mount(UpgradeDiffPreview, {
    props: { projectId: 'p1', newGameDir: 'D:/Game_v2' },
  })
  await w.findAll('button').find((b) => b.text().includes('预览升级差异'))!.trigger('click')
  await flushPromises()

  expect(mocks.previewProjectUpgrade).toHaveBeenCalledWith('p1', 'D:/Game_v2')
  for (const txt of ['可复用', '新增', '变更', '失效', '冲突', '旧版本将保留可启动', '人工锁定句在新版发生改写']) {
    expect(w.text()).toContain(txt)
  }
  await w.findAll('button').find((b) => b.text().includes('新增'))!.trigger('click')
  expect(w.text()).toContain('新規台詞')
  w.unmount()
})

test('ProjectVersionsSection 允许直接启动旧版本目录', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  mocks.launchProject.mockResolvedValue({
    result: { launched: 'D:/Game_v1/Game.exe', pid: 1234, auto_mounted: false },
    project: { id: 'p1', name: 'Demo', engine: 'renpy', game_dir: 'D:/Game_v2' },
  })

  const w = mount(ProjectVersionsSection, {
    props: {
      project: {
        id: 'p1',
        name: 'Demo',
        engine: 'renpy',
        game_dir: 'D:/Game_v2',
        active_installation_id: 'inst_v2',
        installations: [
          { id: 'inst_v1', game_dir: 'D:/Game_v1', version: '1.0' },
          { id: 'inst_v2', game_dir: 'D:/Game_v2', version: '2.0' },
        ],
      },
    },
  })

  const launchButtons = w.findAll('button').filter((b) => b.text().trim() === '启动')
  expect(launchButtons.length).toBe(2)
  await launchButtons[0].trigger('click')
  await flushPromises()
  expect(mocks.launchProject).toHaveBeenCalledWith('p1', 'inst_v1')
  w.unmount()
})
