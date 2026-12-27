import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import * as workbench from '@/api/workbench'
import TabPipeline from '@/views/workbench/TabPipeline.vue'

const project: ProjectSummary = {
  id: 'wolf/game', name: 'Wolf', engine: 'wolf', game_dir: 'D:/Wolf', active_installation_id: 'a',
}

beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
})

function pipeline(p: ProjectSummary) {
  const wrapper = mount(TabPipeline, {
    props: { project: p },
    global: { stubs: { BudgetEstimateCard: true, QualityControlsCard: true } },
  })
  return {
    wrapper,
    language: wrapper.get<HTMLSelectElement>('select[aria-label="源语言"]'),
    button: (label: string) => wrapper.findAll('button').find(b => b.text() === label)!,
  }
}

test('Wolf 前后台提取传源语言，无选项的旧调用保持缺省', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options) => {
    if (!options?.body) return Response.json({ token: 'test' })
    expect(String(url)).toContain('/api/projects/wolf%2Fgame/extract')
    return Response.json({})
  })
  await workbench.extractProject(project.id)
  await workbench.extractProject(project.id, { source_language: 'unlocalized' })
  await workbench.startProjectExtraction(project.id, { source_language: 'ja' })
  await workbench.startProjectExtraction(project.id, 'cp932')
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'POST').map(([, options]) =>
    JSON.parse(String(options?.body)),
  )).toEqual([
    {}, { source_language: 'unlocalized' },
    { background: true, source_language: 'ja' }, { background: true, encoding: 'cp932' },
  ])
})

test('显示自动实选与覆盖缺口，手选语言重提，切换安装回到自动', async () => {
  const extracted: ProjectSummary = {
    ...project, total_unique: 16,
    wolf_summary: {
      source_language: 'auto', effective_language: 'ja', unique_sources: 16, existing_translations: 7,
      untranslated: 9, imported_existing: 2, source_counts: { mtool: 2, map: 4, localized: 12 },
      languages: { zh: { total: 70, scanned: 0, ui_items: 0 }, ja: { total: 25, scanned: 20, ui_items: 12 } },
      coverage: { text: { total: 95, scanned: 20, skipped_language: 70, skipped_file_limit: 5 } },
      truncated: true, wolf_archives: 11, needs_review: 2, reason: '明文覆盖有限',
    },
  }
  const extract = vi.spyOn(workbench, 'startProjectExtraction').mockRejectedValue(new Error('测试请求失败'))
  const { wrapper, language, button } = pipeline(extracted)
  expect(Array.from(language.element.options, o => o.value)).toEqual(['auto', 'ja', 'en', 'ko', 'zh', 'unlocalized'])
  for (const text of ['上次请求 自动 · 实际选择 日文', '已有译文 7 条', '待译 9 条', '本次导入译文 2 条',
    '地图 4', '中文 0/70', '按语言跳过 70', '文件数超限跳过 5', '未读取 11 个 .wolf 封包',
    '另有中文目录，请优先检查游戏自带译文', '已有缓存未通过校验 2 条', '明文覆盖有限']) {
    expect(wrapper.text()).toContain(text)
  }
  expect(button('开始翻译').element.disabled).toBe(false)
  await language.setValue('en')
  expect(button('开始翻译').element.disabled).toBe(true)
  await button('重新提取').trigger('click')
  await flushPromises()
  expect(extract).toHaveBeenCalledWith(project.id, { source_language: 'en' })
  expect(language.element.value).toBe('en')
  expect(button('开始翻译').element.disabled).toBe(true)
  await wrapper.setProps({ project: { ...project, active_installation_id: 'b' } })
  expect(language.element.value).toBe('auto')
  expect(wrapper.text()).not.toContain('明文覆盖有限')
  wrapper.unmount()
})

test.each([
  ['保留旧快照', { retained: true, untranslated: 3 }, '请重新选择源语言并重新提取后再翻译', true],
  ['仅中文且待译为零', { untranslated: 0, unique_sources: 3, skipped_localized: 3 }, '没有待译原文', true],
  ['已有译文覆盖所有原文', { untranslated: 0, existing_translations: 3, effective_language: 'ja' }, '没有待译原文', false],
] as const)('Wolf %s 时禁用增量翻译', async (_, result, message, blocksRetranslate) => {
  const translate = vi.spyOn(workbench, 'startTranslate')
  const { wrapper, button } = pipeline({
    ...project, total_unique: 3, wolf_summary: { source_language: 'zh', effective_language: 'zh', ...result },
  })
  expect(wrapper.text()).toContain(message)
  expect(button('开始翻译').element.disabled).toBe(true)
  expect(button('保留旧人名重译').element.disabled).toBe(blocksRetranslate)
  await button('开始翻译').trigger('click')
  expect(translate).not.toHaveBeenCalled()
  expect(button('重新提取').element.disabled).toBe(false)
  await button('局内 OCR 伴随窗').trigger('click')
  expect(wrapper.emitted('toggleOverlay')).toHaveLength(1)
  wrapper.unmount()
})

test.each([
  { effective: 'zh', sourceCounts: { localized: 3, map: 2 }, skipped: 3, warning: '中文目录仅供核对，不送翻' },
  { effective: 'unlocalized', sourceCounts: { mtool: 5 }, skipped: 0, warning: '仅提取到 MTool 词典' },
] as const)('Wolf $effective 来源需确认费用后才开始翻译', async ({ effective, sourceCounts, skipped, warning }) => {
  const translate = vi.spyOn(workbench, 'startTranslate').mockResolvedValue({ task_id: 'translate' })
  vi.spyOn(workbench, 'subscribeTaskStream').mockReturnValue(() => {})
  const { wrapper, language, button } = pipeline({
    ...project, total_unique: 5, wolf_summary: {
      source_language: effective, effective_language: effective, source_counts: sourceCounts,
      unique_sources: 5, existing_translations: 3 - skipped, skipped_localized: skipped, untranslated: 2,
    },
  })
  expect(language.element.value).toBe(effective)
  expect(wrapper.text()).toContain(warning)
  expect(wrapper.text()).toContain('待译 2 条')
  if (skipped) expect(wrapper.text()).toContain('中文免送翻 3 条')
  expect(button('开始翻译').element.disabled).toBe(true)
  const confirm = wrapper.get<HTMLInputElement>('section[aria-label="Wolf 提取来源"] input[type="checkbox"]')
  await confirm.setValue(true)
  expect(button('开始翻译').element.disabled).toBe(false)
  await button('开始翻译').trigger('click')
  await flushPromises()
  expect(translate).toHaveBeenCalledTimes(1)
  expect(translate).toHaveBeenCalledWith(project.id, {})
  expect(confirm.element.checked).toBe(false)
  wrapper.unmount()
})
