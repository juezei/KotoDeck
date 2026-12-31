// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { ApiError, type ProjectSummary } from '@/api/client'
import type { DictImportPreview } from '@/api/dictImport'
import ExistingTranslationPanel from '@/views/workbench/ExistingTranslationPanel.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const mocks = vi.hoisted(() => ({
  previewDictImport: vi.fn(),
  applyDictImport: vi.fn(),
  fetchDictSnapshots: vi.fn(),
  rollbackDictImport: vi.fn(),
  browsePath: vi.fn(),
  mountProject: vi.fn(),
  unmountProject: vi.fn(),
  launchProject: vi.fn(),
  updateProjectMeta: vi.fn(),
  extractProject: vi.fn(),
  tauriOpen: vi.fn(),
}))

vi.mock('@tauri-apps/plugin-dialog', () => ({ open: mocks.tauriOpen }))
vi.mock('@/api/dictImport', async (original) => ({
  ...(await original<typeof import('@/api/dictImport')>()),
  previewDictImport: mocks.previewDictImport,
  applyDictImport: mocks.applyDictImport,
  fetchDictSnapshots: mocks.fetchDictSnapshots,
  rollbackDictImport: mocks.rollbackDictImport,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  browsePath: mocks.browsePath,
  mountProject: mocks.mountProject,
  unmountProject: mocks.unmountProject,
  launchProject: mocks.launchProject,
  updateProjectMeta: mocks.updateProjectMeta,
}))
vi.mock('@/api/workbench', async (original) => ({
  ...(await original<typeof import('@/api/workbench')>()),
  extractProject: mocks.extractProject,
}))

function makePreview(overrides: Partial<DictImportPreview> = {}): DictImportPreview {
  return {
    path: 'D:/packs/ManualTransFile.json',
    mode: 'fill_blank',
    encoding_format: 'json',
    file_size: 128,
    file_fingerprint: 'filefp123',
    project_fingerprint: 'projfp123',
    preview_token: 'filefp123:projfp123:fill_blank',
    counts: {
      total_raw: 2,
      valid_entries: 2,
      matched_valid: 2,
      new: 2,
      same: 0,
      conflict: 0,
      locked: 0,
      unmatched: 0,
      token_error: 0,
      empty_translation: 0,
      metadata: 0,
      will_apply: 2,
      will_insert: 2,
      will_replace: 0,
      context_manual_protected: 0,
    },
    rates: {
      extracted: true,
      extracted_unique_count: 4,
      coverage_unknown: false,
      coverage_notice: '',
      can_extract_first: false,
      dict_hit_rate: 100,
      game_coverage_before_rate: 0,
      game_coverage_rate: 50,
      covered_before: 0,
      covered_after: 2,
    },
    total_items: 1,
    offset: 0,
    limit: 200,
    items: [
      {
        raw_key: 'おはよう',
        src: 'おはよう',
        dst: '早安',
        existing_dst: '',
        existing_source: '',
        existing_status: '',
        category: 'new',
        will_apply: true,
        action: 'insert',
        reason: '新增译文（当前为空）',
        has_context_manual: false,
      },
    ],
    ...overrides,
  }
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchDictSnapshots.mockResolvedValue({ snapshots: [] })
  mocks.tauriOpen.mockResolvedValue('D:/packs/ManualTransFile.json')
})

test('工作台并列展示使用已有翻译与自主翻译，无模型新项目可完成导入、挂载、切回原版与再次启用', async () => {
  const project: ProjectSummary = {
    id: 'p_new',
    name: 'NewVN',
    engine: 'renpy',
    game_dir: 'D:/Games/NewVN',
    installations: [{ id: 'i1', game_dir: 'D:/Games/NewVN', version: '1.0' }],
    active_installation_id: 'i1',
    cache_size: 0,
    hook_installed: false,
    display_verified: false,
  }
  const app = useAppStore()
  app.upsertProject(project)

  mocks.previewDictImport.mockResolvedValue({ preview: makePreview() })
  mocks.applyDictImport.mockResolvedValue({
    result: { imported: 2, snapshot_id: 'snap_1' },
    project: { ...project, cache_size: 2, translation_mode: 'pack_only' },
  })
  mocks.updateProjectMeta.mockImplementation(async (_id, patch) => ({
    result: { ok: true },
    project: { ...project, cache_size: 2, ...patch },
  }))
  mocks.mountProject.mockResolvedValue({
    result: { dict: 'nexttrans_dict.zlib' },
    project: { ...project, cache_size: 2, hook_installed: true, translation_mode: 'pack_only' },
  })
  mocks.unmountProject.mockResolvedValue({
    result: { removed: true },
    project: { ...project, cache_size: 2, hook_installed: false, translation_mode: 'pack_only' },
  })

  const wrapper = mount(TabPipeline, { props: { project } })
  const btnExisting = wrapper.findAll('button').find((b) => b.text().includes('使用已有翻译'))!
  const btnAuto = wrapper.findAll('button').find((b) => b.text().includes('自主翻译'))!
  expect(btnExisting).toBeTruthy()
  expect(btnAuto).toBeTruthy()

  await btnExisting.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('目标游戏：NewVN')
  expect(wrapper.text()).toContain('已入库')
  expect(wrapper.text()).toContain('已生成挂载文件')
  expect(wrapper.text()).toContain('已验证游戏内显示')

  await wrapper.get('input[type="radio"][value="false"]').setValue()
  // 选择文件并自动预览
  await wrapper.findAll('button').find((b) => b.text().includes('选择词典文件'))!.trigger('click')
  await flushPromises()
  expect(mocks.previewDictImport).toHaveBeenCalledTimes(1)
  expect(wrapper.text()).toContain('词典命中率')

  // 应用并挂载
  await wrapper.findAll('button').find((b) => b.text().includes('应用词典并挂载'))!.trigger('click')
  await flushPromises()
  expect(mocks.applyDictImport).toHaveBeenCalledTimes(1)
  expect(mocks.applyDictImport).toHaveBeenCalledWith('p_new', expect.objectContaining({ pack_only: true }))
  expect(mocks.updateProjectMeta).not.toHaveBeenCalled()
  expect(mocks.mountProject).toHaveBeenCalledTimes(1)

  // 更新 prop 模拟挂载成功，随后卸载切回原版，再重新启用挂载
  await wrapper.setProps({
    project: { ...project, cache_size: 2, hook_installed: true, translation_mode: 'pack_only' },
  })
  await wrapper.findAll('button').find((b) => b.text().includes('卸载切回原版'))!.trigger('click')
  await flushPromises()
  expect(mocks.unmountProject).toHaveBeenCalledTimes(1)

  await wrapper.setProps({
    project: { ...project, cache_size: 2, hook_installed: false, translation_mode: 'pack_only' },
  })
  await wrapper.findAll('button').find((b) => b.text().includes('重新启用挂载'))!.trigger('click')
  await flushPromises()
  expect(mocks.mountProject).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})

test('零匹配错包不提示挂载成功，挂载失败提供重试与回滚快照，Generic/Unity 展示引擎提示', async () => {
  const toast = useToastStore()
  vi.spyOn(toast, 'confirm').mockResolvedValue(true)
  const baseProj: ProjectSummary = {
    id: 'p_old',
    name: 'UnityGame',
    engine: 'unity',
    game_dir: 'D:/Games/UnityGame',
    cache_size: 0,
    hook_installed: false,
  }

  // 1) Unity 提示与零匹配错包保护
  const zeroPreview = makePreview({
    counts: {
      ...makePreview().counts,
      matched_valid: 0,
      new: 0,
      unmatched: 2,
      will_apply: 0,
      will_insert: 0,
    },
    rates: { ...makePreview().rates, dict_hit_rate: 0, game_coverage_rate: 0, covered_after: 0 },
  })
  mocks.previewDictImport.mockResolvedValueOnce({ preview: zeroPreview })
  const w1 = mount(ExistingTranslationPanel, { props: { project: baseProj } })
  await flushPromises()
  expect(w1.text()).toContain('BepInEx')
  await w1.findAll('button').find((b) => b.text().includes('选择词典文件'))!.trigger('click')
  await flushPromises()
  const applyBtn = w1.findAll('button').find((b) => b.text().includes('应用词典并挂载'))!
  expect((applyBtn.element as HTMLButtonElement).disabled).toBe(true)
  expect(mocks.mountProject).not.toHaveBeenCalled()
  w1.unmount()

  // 2) 已有人工词库的旧项目：409 过期自动重比对 + 挂载失败后可重试与回滚快照
  const oldProj: ProjectSummary = { ...baseProj, cache_size: 10 }
  const freshPreview = makePreview({ preview_token: 'new:tok:fill_blank' })
  mocks.previewDictImport.mockResolvedValueOnce({ preview: makePreview() })
  mocks.applyDictImport
    .mockRejectedValueOnce(new ApiError('词典已变化', 409, { stale: true, preview: freshPreview }))
    .mockResolvedValueOnce({
      result: { imported: 2, snapshot_id: 'snap_old' },
      project: { ...oldProj, cache_size: 12, translation_mode: 'pack_only' },
    })
  mocks.mountProject.mockRejectedValueOnce(new Error('权限不足')).mockResolvedValueOnce({
    result: { out: 'NextTrans.txt' },
    project: { ...oldProj, cache_size: 12, hook_installed: true },
  })
  mocks.rollbackDictImport.mockResolvedValue({ result: { ok: true }, project: oldProj })
  mocks.updateProjectMeta.mockResolvedValue({ result: { ok: true }, project: oldProj })

  const w2 = mount(ExistingTranslationPanel, { props: { project: oldProj } })
  await w2.findAll('button').find((b) => b.text().includes('选择词典文件'))!.trigger('click')
  await flushPromises()
  // 首次点击触发 409 刷新预览
  await w2.findAll('button').find((b) => b.text().includes('应用词典并挂载'))!.trigger('click')
  await flushPromises()
  expect(toast.items.some((x) => x.message.includes('已自动重新比对'))).toBe(true)

  // 再次点击应用成功但挂载失败，显示重试挂载与回滚词库快照
  await w2.findAll('button').find((b) => b.text().includes('应用词典并挂载'))!.trigger('click')
  await flushPromises()
  expect(w2.text()).toContain('挂载失败：权限不足')
  await w2.findAll('button').find((b) => b.text().includes('重试挂载'))!.trigger('click')
  await flushPromises()
  expect(mocks.mountProject).toHaveBeenCalledTimes(2)
  await w2.findAll('button').find((b) => b.text().includes('撤销上次导入'))!.trigger('click')
  await flushPromises()
  expect(mocks.rollbackDictImport).toHaveBeenCalledWith('p_old', {
    snapshot_id: 'snap_old',
    preserve_current_locks: true,
  })
  w2.unmount()

  // 3) Generic 引擎提示
  const w3 = mount(ExistingTranslationPanel, {
    props: { project: { ...baseProj, engine: 'generic' } },
  })
  expect(w3.text()).toContain('Generic 通用模式')
  expect(w3.text()).toContain('OCR')
  w3.unmount()
})

test('吉里吉里词典比对使用所选编码，确认导入不触发挂载', async () => {
  const project = { id: 'k', name: 'KAG', engine: 'kirikiri', game_dir: 'D:/K', translation_mode: 'pack_only' }
  const preview = makePreview()
  mocks.previewDictImport.mockResolvedValueOnce({ preview: makePreview({
    rates: { ...preview.rates, coverage_unknown: true, can_extract_first: true },
  }) }).mockResolvedValueOnce({ preview })
  mocks.extractProject.mockResolvedValueOnce({ result: {}, project: { ...project, total_unique: 2 } })
  mocks.applyDictImport.mockResolvedValueOnce({ result: { imported: 2 }, project })
  const wrapper = mount(TabPipeline, { props: { project }, global: { stubs: { TranslationPacksManager: true } } })
  const click = async (name: string) => {
    await wrapper.findAll('button').find(b => b.text() === name)!.trigger('click')
    await flushPromises()
  }
  await wrapper.get('select[aria-label="脚本编码"]').setValue('cp932')
  await click('选择词典文件')
  await click('先提取再比对')
  expect(mocks.extractProject).toHaveBeenCalledWith('k', 'cp932')
  expect(mocks.previewDictImport).toHaveBeenCalledTimes(2)
  await click('确认导入词库')
  expect(mocks.applyDictImport).toHaveBeenCalledTimes(1)
  expect(mocks.mountProject).not.toHaveBeenCalled()
  wrapper.unmount()
})

test('Wolf 词典比对使用所选语言，保留旧快照时停止自动比对', async () => {
  const project: ProjectSummary = { id: 'w', name: 'Wolf', engine: 'wolf', game_dir: 'D:/W', translation_mode: 'pack_only' }
  const preview = makePreview()
  mocks.previewDictImport.mockResolvedValueOnce({ preview: makePreview({
    rates: { ...preview.rates, coverage_unknown: true, can_extract_first: true },
  }) })
  mocks.extractProject.mockResolvedValueOnce({ result: {}, project: { ...project, total_unique: 4, wolf_summary: { retained: true } } })
  const wrapper = mount(TabPipeline, { props: { project }, global: { stubs: { TranslationPacksManager: true } } })
  await wrapper.get('select[aria-label="源语言"]').setValue('ko')
  await wrapper.findAll('button').find(b => b.text() === '选择词典文件')!.trigger('click')
  await flushPromises()
  await wrapper.findAll('button').find(b => b.text() === '先提取再比对')!.trigger('click')
  await flushPromises()
  expect(mocks.extractProject).toHaveBeenCalledWith('w', { source_language: 'ko' })
  expect(mocks.previewDictImport).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})

test('后端未确认离线模式时停止自动挂载', async () => {
  const project = { id: 'offline', name: 'VN', engine: 'renpy', game_dir: 'D:/VN', cache_size: 0, hook_installed: false }
  mocks.previewDictImport.mockResolvedValueOnce({ preview: makePreview() })
  mocks.applyDictImport.mockResolvedValueOnce({
    result: { imported: 2 }, project: { ...project, translation_mode: 'auto' },
  })
  const wrapper = mount(ExistingTranslationPanel, { props: { project } })
  await wrapper.get('input[type="radio"][value="false"]').setValue()
  await wrapper.findAll('button').find((b) => b.text().includes('选择词典文件'))!.trigger('click')
  await flushPromises()
  await wrapper.findAll('button').find((b) => b.text().includes('应用词典并挂载'))!.trigger('click')
  await flushPromises()
  expect(mocks.applyDictImport).toHaveBeenCalledTimes(1)
  expect(mocks.mountProject).not.toHaveBeenCalled()
})


test('手选 MTool JSON 预览与应用都只填空，合并后继续使用普通词库', async () => {
  const project = { id: 'merge', engine: 'renpy', name: 'Demo', game_dir: 'fixture/merge' }
  mocks.previewDictImport.mockResolvedValueOnce({ preview: makePreview() })
  mocks.applyDictImport.mockResolvedValueOnce({ result: { imported: 1 }, project })
  const wrapper = mount(ExistingTranslationPanel, { props: { project } })
  const click = async (label: string) => {
    await wrapper.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
  }
  await click('选择词典文件')
  await click('仅导入词库')
  for (const fn of [mocks.previewDictImport, mocks.applyDictImport]) {
    expect(fn).toHaveBeenCalledWith('merge', expect.objectContaining({ mode: 'fill_blank', reuse_mtool: true }))
    expect(fn.mock.calls[0][1]).not.toHaveProperty('pack_only')
  }
  expect(mocks.mountProject).not.toHaveBeenCalled()
  expect(wrapper.text()).not.toContain('替换未锁定的已有机翻')
  expect(useToastStore().items.at(-1)?.type).toBe('success')
  wrapper.unmount()
})
