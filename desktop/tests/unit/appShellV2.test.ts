// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import App from '@/App.vue'
import SettingsView from '@/views/SettingsView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import { useAppStore } from '@/stores/app'
import * as systemApi from '@/api/system'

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
  // 标签栏隐藏滚动条且无负底边距触发纵向滚动条溢出
  const tablist = w2.get('[role="tablist"]')
  expect(tablist.classes()).toContain('kt-no-scrollbar')
  expect(tablist.classes()).toContain('overflow-y-hidden')
  expect(w2.get('[role="tab"]').classes()).not.toContain('-mb-px')
  w2.unmount()
})

test('SettingsView 默认直接显示安装目录下的存档备份路径（支持恢复默认），且移除 GitHub 下载加速前缀输入框', async () => {
  const defaultVault = 'C:\\Program Files\\KotoDeck\\projects\\_saves_vault'
  vi.spyOn(systemApi, 'fetchSettings').mockResolvedValue({
    settings: {
      save_backup_dir: '',
      default_save_backup_dir: defaultVault,
      update_channel: 'stable',
      auto_check_update: true,
    } as systemApi.AppSettings,
  })
  vi.spyOn(systemApi, 'fetchLlmPresets').mockResolvedValue({ presets: [] })
  vi.spyOn(systemApi, 'fetchUpdateInfo').mockResolvedValue({ version: '0.10.0', is_frozen: true })
  const saveSpy = vi.spyOn(systemApi, 'saveSettings').mockImplementation(async (patch) => ({
    settings: {
      ...(patch as systemApi.AppSettings),
      default_save_backup_dir: defaultVault,
    },
  }))

  const app = useAppStore()
  app.settingsInitialTab = 'general'
  const wrapper = mount(SettingsView)
  await flushPromises()

  expect(wrapper.text()).not.toContain('GitHub 下载加速前缀')

  const inputs = wrapper.findAll('input[type="text"]')
  const vaultInput = inputs[0]
  expect((vaultInput.element as HTMLInputElement).value).toBe(defaultVault)

  // 默认路径下保存时保持后端便携空串，界面继续展示安装目录默认路径
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(saveSpy).toHaveBeenCalledWith(expect.objectContaining({ save_backup_dir: '' }))
  expect((vaultInput.element as HTMLInputElement).value).toBe(defaultVault)

  // 自定义修改后出现「恢复默认」按钮
  await vaultInput.setValue('D:\\MySaves')
  expect(wrapper.text()).toContain('恢复默认')
  wrapper.unmount()
})
