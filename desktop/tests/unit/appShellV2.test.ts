// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import App from '@/App.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import { useAppStore } from '@/stores/app'

vi.mock('@/api/overlay', () => ({
  toggleOverlayWindow: vi.fn(),
  registerGlobalOcrHotkey: vi.fn().mockResolvedValue(undefined),
}))

vi.mock('@/api/libraryOrg', async (original) => ({
  ...(await original<typeof import('@/api/libraryOrg')>()),
  fetchSmartCollections: vi.fn().mockResolvedValue({ collections: [] }),
  autoFillLibraryCovers: vi.fn().mockResolvedValue({ result: {} }),
  translateLibraryTitles: vi.fn().mockResolvedValue({ result: { updated: 0 } }),
}))

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})

test('AppShell 采用单层 48px 顶栏主导航，无常驻左侧边栏，并支持三套语义主题切换与 Ctrl+K 命令面板', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'connect').mockResolvedValue()

  const wrapper = mount(App, {
    global: {
      stubs: {
        LibraryView: { template: '<div data-test="lib-stub">lib</div>' },
        WorkbenchView: { template: '<div data-test="wb-stub">wb</div>' },
        SavesView: { template: '<div data-test="saves-stub">saves</div>' },
        TasksView: { template: '<div data-test="tasks-stub">tasks</div>' },
        SettingsView: { template: '<div data-test="settings-stub">settings</div>' },
      },
    },
  })
  await flushPromises()

  // 绝不渲染旧版左侧导航 aside
  expect(wrapper.find('aside').exists()).toBe(false)
  const navText = wrapper.get('header nav').text()
  expect(navText).toContain('游戏库')
  expect(navText).toContain('存档')
  expect(navText).toContain('任务中心')
  expect(navText).toContain('设置')

  // 三套语义主题切换
  expect(document.documentElement.getAttribute('data-theme')).toBe('obsidian')
  app.setThemePreset('warm-ink')
  expect(document.documentElement.getAttribute('data-theme')).toBe('warm-ink')
  expect(document.documentElement.classList.contains('dark')).toBe(true)
  app.setThemePreset('paper')
  expect(document.documentElement.getAttribute('data-theme')).toBe('paper')
  expect(document.documentElement.classList.contains('dark')).toBe(false)

  // Ctrl+K 打开全局命令面板，Esc 关闭
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))
  await flushPromises()
  expect(wrapper.find('[aria-label="全局命令面板"]').exists()).toBe(true)

  await wrapper.get('[aria-label="全局命令面板"] input').trigger('keydown', { key: 'Escape' })
  await flushPromises()
  expect(wrapper.find('[aria-label="全局命令面板"]').exists()).toBe(false)
  wrapper.unmount()
})

test('WorkbenchView 压平为单行头 + 5 个一级标签，自带官中游戏自动裁剪为极简 2 标签', async () => {
  const app = useAppStore()
  const normalProj = {
    id: 'g1',
    name: 'StarCorridor',
    title_zh: '苍穹回廊',
    engine: 'rpgmaker',
    total_lines: 1200,
    translated_lines: 600,
  }
  const w1 = mount(WorkbenchView, {
    props: { project: normalProj },
    global: {
      stubs: {
        DetailOverviewTab: true,
        DetailVersionsTab: true,
        DetailHealthTab: true,
        ProjectSavesCard: true,
        TabPipeline: true,
        TabDict: true,
        TabMeta: true,
        TabOcr: true,
        TabExport: true,
      },
    },
  })
  const tabs1 = w1.findAll('[role="tab"]').map((t) => t.text())
  expect(tabs1.length).toBe(5)
  expect(tabs1.join(' ')).toContain('1. 概览与启动')
  expect(tabs1.join(' ')).toContain('3. 校对工作台')

  // 切换到校对工作台时默认呈现右侧人设·术语同屏抽屉
  app.workbenchTab = 'proofread'
  await flushPromises()
  expect(w1.find('[aria-label="人设与术语同屏参考栏"]').exists()).toBe(true)
  w1.unmount()

  // 自带官中游戏仅保留 2 个极简标签
  const officialProj = { ...normalProj, id: 'g2', translation_mode: 'official_zh' as const }
  const w2 = mount(WorkbenchView, {
    props: { project: officialProj },
    global: {
      stubs: {
        DetailOverviewTab: true,
        DetailVersionsTab: true,
        DetailHealthTab: true,
        ProjectSavesCard: true,
        TabPipeline: true,
        TabDict: true,
        TabMeta: true,
        TabOcr: true,
        TabExport: true,
      },
    },
  })
  await flushPromises()
  const tabs2 = w2.findAll('[role="tab"]').map((t) => t.text())
  expect(tabs2.length).toBe(2)
  expect(tabs2.join(' ')).not.toContain('校对工作台')
  w2.unmount()
})
