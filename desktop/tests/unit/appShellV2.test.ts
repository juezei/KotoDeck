// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import App from '@/App.vue'
import SettingsView from '@/views/SettingsView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import TabExport from '@/views/workbench/TabExport.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import * as systemApi from '@/api/system'
import * as clientApi from '@/api/client'
import * as workbenchApi from '@/api/workbench'
import * as projectsApi from '@/api/projects'

vi.mock('@/api/overlay', () => ({
  isTauriRuntime: vi.fn(() => false),
  toggleOverlayWindow: vi.fn(),
  broadcastActiveProject: vi.fn().mockResolvedValue(undefined),
  registerGlobalOcrHotkey: vi.fn().mockResolvedValue(undefined),
  syncMinimizeToTray: vi.fn().mockResolvedValue(undefined),
  syncNativeBridgeToBackend: vi.fn().mockResolvedValue(false),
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

  // 顶栏空白拖拽区交由 Tauri data-tauri-drag-region 原生接管，不叠加冲突的 dblclick 切换最大化监听
  ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = { invoke: vi.fn() }
  try {
    const invokeSpy = (window as unknown as { __TAURI_INTERNALS__: { invoke: ReturnType<typeof vi.fn> } }).__TAURI_INTERNALS__.invoke
    await wrapper.get('header div[data-tauri-drag-region]').trigger('dblclick')
    expect(invokeSpy).not.toHaveBeenCalled()
  } finally {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
  }
  wrapper.unmount()
})

test('WorkbenchView 压平为单行头 + 5 个一级标签，旧官中和已核验官中保留 5 标签', async () => {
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

  const officialProj = {
    ...normalProj, id: 'g2', translation_mode: 'official_zh' as const,
    chinese_localization: { has_chinese: true, source: 'official' as const, verified: true, reason: '', evidence: [] },
  }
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
  expect(tabs2.length).toBe(5)
  expect(tabs2.join(' ')).toContain('校对工作台')
  expect(app.workbenchTab).toBe('proofread')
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

test('TabPipeline / WorkbenchView / LibraryQuickDrawer 兼容 total_unique 与 translated 字段并准确记录提取句数', async () => {
  const app = useAppStore()
  vi.spyOn(app, 'refreshProjects').mockResolvedValue()
  vi.spyOn(app, 'refreshStatus').mockResolvedValue()
  const proj = {
    id: 'rp1',
    name: 'Scarlet Law',
    engine: 'renpy',
    game_dir: 'D:\\Games\\ScarletLaw',
    total_unique: 22196,
    translated: 11098,
  }

  vi.spyOn(workbenchApi, 'startProjectExtraction').mockResolvedValue({ task_id: 'extract-1' })
  let finishExtraction = () => {}
  vi.spyOn(workbenchApi, 'subscribeTaskStream').mockImplementation((id, onUpdate, onDone) => {
    const task = { id, type: 'extract', status: 'running', progress: { message: '正在提取地图 3/9', percent: 25 } }
    onUpdate(task)
    finishExtraction = () => {
      const finished = { ...task, status: 'done', result: { result: { scenes: 5 }, project: proj } }
      onUpdate(finished)
      onDone?.(finished)
    }
    return () => {}
  })

  const wPipe = mount(TabPipeline, {
    props: { project: proj },
    global: {
      stubs: {
        BudgetEstimateCard: true,
        QualityControlsCard: true,
        ExistingTranslationPanel: true,
        TranslationPacksManager: true,
        PreserveNamesModal: true,
        TaskReportSummary: true,
      },
    },
  })
  await flushPromises()
  expect(wPipe.text()).toContain('已提取 22,196 句')
  expect(wPipe.text()).toContain('进度 50% (11098/22196)')

  const extractBtn = wPipe.findAll('button').find((b) => b.text().includes('重新提取'))
  expect(extractBtn).toBeTruthy()
  await extractBtn!.trigger('click')
  await flushPromises()
  expect(wPipe.text()).toContain('正在提取地图 3/9')
  expect(wPipe.get('progress').attributes('value')).toBe('25')
  finishExtraction()
  await flushPromises()
  expect(wPipe.text()).toContain('静态文本提取完成（共 22196 句）')
  wPipe.unmount()

  const wDrawer = mount(LibraryQuickDrawer, {
    props: { project: proj },
  })
  await flushPromises()
  expect(wDrawer.text()).toContain('50%')
  wDrawer.unmount()

  // 回归问题 64：未提取原文但已挂载空词库时不得误报 100%，应明确显示「未提取」
  const emptyMountedDrawer = mount(LibraryQuickDrawer, {
    props: {
      project: {
        id: 'empty_mounted',
        name: 'Empty Mounted',
        engine: 'renpy',
        game_dir: 'D:\\Games\\EmptyMounted',
        hook_installed: true,
        total_unique: 0,
        translated: 0,
        cache_size: 0,
      },
    },
  })
  await flushPromises()
  expect(emptyMountedDrawer.text()).toContain('未提取')
  expect(emptyMountedDrawer.text()).not.toContain('100%')
  emptyMountedDrawer.unmount()

  const wWb = mount(WorkbenchView, {
    props: { project: proj },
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
  const proofTab = wWb.findAll('[role="tab"]').find((t) => t.text().includes('校对工作台'))
  expect(proofTab?.text()).toContain('22196')
  wWb.unmount()
})

test('Tauri 桌面端启动在 backendReady 前阻止封面提前裂图，就绪后启用封面并刷新 coverRev', async () => {
  ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {}
  try {
    const app = useAppStore()
    app.backendReady = false
    expect(app.canLoadCovers).toBe(false)

    const beforeRev = app.coverRev
    vi.spyOn(clientApi, 'waitForBackendReady').mockResolvedValue({
      service: 'KotoDeck API',
      version: '0.10.0',
      ok: true,
      token: 'tok',
    })
    vi.spyOn(systemApi, 'fetchSettings').mockResolvedValue({ settings: {} as systemApi.AppSettings })
    vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({ projects: [] })
    vi.spyOn(projectsApi, 'fetchRunningGames').mockResolvedValue({ running: [] })
    vi.spyOn(projectsApi, 'fetchTasks').mockResolvedValue({ tasks: [] })

    await app.connect()
    expect(app.backendReady).toBe(true)
    expect(app.canLoadCovers).toBe(true)
    expect(app.coverRev).toBeGreaterThan(beforeRev)
    app.stopPolling()
  } finally {
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
  }
})

test('TabExport 导出 MTool JSON 支持 include_empty 并在 Toast 中提示真实输出路径与条数', async () => {
  const toast = useToastStore()
  const toastSpy = vi.spyOn(toast, 'success')
  const exportSpy = vi.spyOn(workbenchApi, 'exportMtool').mockResolvedValue({
    result: { out: 'D:\\KotoDeck\\projects\\p1\\mtool_export.json', total: 22196 },
  })

  const wExport = mount(TabExport, {
    props: {
      project: {
        id: 'p1',
        name: 'Scarlet Law',
        engine: 'renpy',
        game_dir: 'D:\\Games\\ScarletLaw',
        total_unique: 22196,
        translated: 0,
      },
    },
  })
  await flushPromises()
  expect(wExport.text()).toContain('包含未翻译原文')

  const btn = wExport.findAll('button').find((b) => b.text().includes('导出 MTool JSON'))
  expect(btn).toBeTruthy()
  await btn!.trigger('click')
  await flushPromises()

  expect(exportSpy).toHaveBeenCalledWith('p1', { include_empty: true })
  expect(toastSpy).toHaveBeenCalledWith(expect.stringContaining('22196 条'))
  expect(toastSpy).toHaveBeenCalledWith(expect.stringContaining('mtool_export.json'))
  wExport.unmount()
})

test('SettingsView 将 minimize_to_tray 同步给 Tauri 原生层，且开启机翻兜底时触发未译标题补全', async () => {
  const overlayApi = await import('@/api/overlay')
  vi.spyOn(systemApi, 'fetchSettings').mockResolvedValue({
    settings: {
      minimize_to_tray: true,
      auto_translate_titles: false,
    } as systemApi.AppSettings,
  })
  vi.spyOn(systemApi, 'fetchLlmPresets').mockResolvedValue({ presets: [] })
  vi.spyOn(systemApi, 'fetchUpdateInfo').mockResolvedValue({ version: '0.10.0', is_frozen: false })
  vi.spyOn(systemApi, 'saveSettings').mockImplementation(async (patch) => ({
    settings: { ...(patch as systemApi.AppSettings) },
  }))

  const app = useAppStore()
  const retrySpy = vi.spyOn(app, 'autoResolveMissingTitles').mockResolvedValue()
  app.settingsInitialTab = 'ui'
  const wrapper = mount(SettingsView)
  await flushPromises()

  expect(overlayApi.syncMinimizeToTray).toHaveBeenCalledWith(true)
  expect(wrapper.text()).toContain('允许使用 AI / 在线机翻自动兜底')

  const checkboxes = wrapper.findAll('input[type="checkbox"]')
  // 第 1 个复选框为 auto_translate_titles，最后 1 个为 minimize_to_tray
  await checkboxes[0].setValue(true)
  await checkboxes[checkboxes.length - 1].setValue(false)
  await wrapper.get('button').trigger('click')
  await flushPromises()

  expect(overlayApi.syncMinimizeToTray).toHaveBeenLastCalledWith(false)
  expect(app.autoTranslateTitles).toBe(true)
  expect(retrySpy).toHaveBeenCalledWith({ forceRetryTitles: true })
  wrapper.unmount()
})
