import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount, enableAutoUnmount } from '@vue/test-utils'
import { h } from 'vue'
import type { ChineseLocalization, ChineseLocalizationSource, ProjectSummary } from '@/api/client'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import LibraryGameCard from '@/components/LibraryGameCard.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import ProjectChineseLocalization from '@/components/ProjectChineseLocalization.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import DetailVersionsTab from '@/views/detail/DetailVersionsTab.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'

// 标题和中文脚本证据来自 2026-12-30 新问题整理，安装路径为占位符。
const pending: ChineseLocalization = {
  has_chinese: null, source: 'unknown', verified: false, reason: '', evidence: [],
}
const detected: ChineseLocalization = {
  ...pending, has_chinese: true, reason: 'tl/chinese 有 29 个明文翻译脚本，文件头无可核验署名',
}
const original: ProjectSummary = {
  id: 'PC_My_Bully_is_My_Lover_8d7fef', name: 'My Bully is My Lover', engine: 'renpy',
  game_dir: 'fixture/install-a', active_installation_id: 'a', total_unique: 0,
  chinese_localization: pending, installations: [
    { id: 'a', game_dir: 'fixture/install-a', chinese_localization: pending },
    { id: 'b', game_dir: 'fixture/install-b', chinese_localization: detected },
  ],
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.restoreAllMocks())
enableAutoUnmount(afterEach)

function mockReview(response: (payload: Record<string, unknown>) => Response | Promise<Response>) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options) => {
    if (String(url).endsWith('/api/auth/handshake')) return Response.json({ token: 'fixture' })
    expect(String(url)).toContain('/api/projects/' + original.id + '/chinese-localization')
    expect(options?.method).toBe('POST')
    return response(JSON.parse(String(options?.body)))
  })
}

function mountReview(project = original) {
  const app = useAppStore()
  app.setProjects([project])
  app.openWorkbench(project.id)
  const wrapper = mount({ setup: () => () => {
    const project = app.selectedProject!
    return h('div', [
      h(ProjectChineseLocalization, { project }),
      h(LibraryGameCard, { project, portraitMode: false, canLoadCovers: false, coverRev: 0,
        selected: false, batchMode: false, launching: false }),
      h(LibraryQuickDrawer, { project }),
    ])
  } }, { attachTo: document.body })
  const panel = wrapper.get('section[aria-label="安装中文标签"]')
  const button = (label: string) => panel.findAll('button').find(button => button.text() === label)!
  return { app, wrapper, panel, button }
}

const reviewed = (source: ChineseLocalizationSource, hasChinese: boolean | null = true): ChineseLocalization => ({
  ...pending, has_chinese: hasChinese, manual_source: source, manual_evidence: '备注',
})

test.each([
  ['official', '有中文 · 手动标记 官中', true],
  ['community', '有中文 · 手动标记 精翻', true],
  ['machine', '有中文 · 手动标记 机翻', true],
  ['unknown', '无中文 · 手动标记 未知', false],
  ['unknown', '待对照 · 手动标记 未知', null],
] as const)('安装可直接保存手动标签 %s 并刷新概览、卡片和抽屉', async (source, label, hasChinese) => {
  const localization = reviewed(source, hasChinese)
  mockReview(payload => {
    expect(payload).toEqual({
      action: 'review', installation_id: 'a', expected_game_dir: original.game_dir,
      manual_source: source, manual_evidence: '备注',
    })
    return Response.json({ localization, project: { ...original, chinese_localization: localization } })
  })
  const { app, wrapper, panel, button } = mountReview()
  expect(wrapper.get('article').text()).toContain('待对照')
  await button('手动标记').trigger('click')
  const select = panel.get<HTMLSelectElement>('select')
  expect(document.activeElement).toBe(select.element)
  expect(Array.from(select.element.options, option => option.value)).toEqual(['unknown', 'official', 'community', 'machine'])
  await select.setValue(source)
  await panel.get('textarea').setValue('备注')
  await panel.get('form').trigger('submit')
  await flushPromises()
  expect(panel.get('[role="status"]').text()).toBe('已保存手动标签（' + label + '）')
  expect(useToastStore().items.at(-1)).toMatchObject({ type: 'success', message: expect.stringContaining(label) })
  expect(document.activeElement).toBe(button('手动标记').element)
  expect(wrapper.get('article').text()).toContain(label)
  expect(wrapper.findComponent(LibraryQuickDrawer).text()).toContain(label)
  expect(app.selectedProject?.installations?.map(install => install.chinese_localization)).toEqual([localization, detected])
})

test('保存中阻止重复提交，400 显示错误并保留来源和依据', async () => {
  let complete!: (response: Response) => void
  const requests = vi.fn(() => new Promise<Response>(resolve => { complete = resolve }))
  mockReview(requests)
  const { panel, button } = mountReview()
  await button('手动标记').trigger('click')
  await panel.get('select').setValue('community')
  await panel.get('textarea').setValue('夹具中的核验备注')
  await panel.get('form').trigger('submit')
  await flushPromises()
  expect(panel.get('fieldset').attributes()).toHaveProperty('disabled')
  expect(button('正在保存…')).toBeDefined()
  await panel.get('form').trigger('submit')
  expect(requests).toHaveBeenCalledTimes(1)
  complete(Response.json({ error: '安装目录已变更，请重新核验' }, { status: 400 }))
  await flushPromises()
  expect(panel.get('[role="alert"]').text()).toBe('安装目录已变更，请重新核验')
  expect(panel.get<HTMLSelectElement>('select').element.value).toBe('community')
  expect(panel.get<HTMLTextAreaElement>('textarea').element.value).toBe('夹具中的核验备注')
  expect(panel.get('fieldset').attributes()).not.toHaveProperty('disabled')
  await panel.get('select').trigger('keydown', { key: 'Escape' })
  expect(panel.find('form').exists()).toBe(false)
  expect(document.activeElement).toBe(button('手动标记').element)
})

test('清除手动标签后保留对照状态，发送显式 null', async () => {
  mockReview(payload => {
    expect(payload).toEqual({
      action: 'review', installation_id: 'a', expected_game_dir: original.game_dir, manual_source: null, manual_evidence: '',
    })
    return Response.json({ localization: detected, project: { ...original, chinese_localization: detected } })
  })
  const { app, panel, wrapper, button } = mountReview({ ...original, chinese_localization: reviewed('machine') })
  await button('手动标记').trigger('click')
  expect(panel.get<HTMLSelectElement>('select').element.value).toBe('machine')
  expect(panel.get<HTMLTextAreaElement>('textarea').element.value).toBe('备注')
  await button('清除标签').trigger('click')
  await flushPromises()
  expect(panel.get('[role="status"]').text()).toBe('已清除手动标签（有中文）')
  expect(app.selectedProject?.chinese_localization).toEqual(detected)
  expect(wrapper.get('article').text()).toContain('有中文')
  await button('手动标记').trigger('click')
  expect(button('清除标签')).toBeUndefined()
})

test('切换安装后，迟到的核验仅更新原安装记录', async () => {
  let complete!: (response: Response) => void
  mockReview(() => new Promise<Response>(resolve => { complete = resolve }))
  const { app, panel, wrapper, button } = mountReview()
  await button('手动标记').trigger('click')
  await panel.get('select').setValue('machine')
  await panel.get('form').trigger('submit')
  await flushPromises()
  app.upsertProject({
    ...original, active_installation_id: 'b', game_dir: 'fixture/install-b', chinese_localization: detected,
  })
  const localization = reviewed('machine')
  complete(Response.json({ localization, project: { ...original, chinese_localization: localization } }))
  await flushPromises()
  expect(app.selectedProject?.active_installation_id).toBe('b')
  expect(app.selectedProject?.installations?.[0].chinese_localization).toEqual(localization)
  expect(wrapper.get('article').text()).toContain('有中文')
  expect(panel.get('[role="status"]').text()).toBe('')
  expect(panel.find('form').exists()).toBe(false)
})

test('升级默认值与目标安装标签无关，保留手动选择', async () => {
  const project = { ...original, installations: [
    { ...original.installations![0], chinese_localization: reviewed('official') },
    original.installations![1],
  ] }
  const versions = mount(DetailVersionsTab, {
    props: { project },
    global: { stubs: { ProjectVersionsSection: true, ProjectLaunchOptionsSection: true, UpgradeDiffPreview: true } },
  })
  const target = versions.get<HTMLInputElement>('input[placeholder="选择新版游戏所在目录..."]')
  const pipelineDefaults = () => versions.findAll<HTMLInputElement>('input[type="checkbox"]')
    .slice(1).map(input => input.element.checked)
  await target.setValue('fixture/install-a')
  expect(pipelineDefaults()).toEqual([true, true, true])
  await versions.findAll('input[type="checkbox"]')[3].setValue(false)
  await target.setValue('fixture/install-b')
  expect(pipelineDefaults()).toEqual([true, true, false])
})

test.each([
  [0, 10, 0, '待提取'],
  [0, 0, 1, '未提取到文本'],
  [34849, 0, 1, '已提取'],
  [34849, 1, 1, '已译 <1%'],
] as const)('卡片进度 %i 句原文、%i 句译文、提取时间 %i 显示 %s', (total, translated, lastExtractAt, label) => {
  const card = mount(LibraryGameCard, { props: {
    project: { ...original, chinese_localization: null, total_unique: total, translated, last_extract_at: lastExtractAt },
    portraitMode: false, canLoadCovers: false, coverRev: 0, selected: false, batchMode: false, launching: false,
  } })
  expect(card.text()).toContain(label)
  expect(card.text()).not.toContain('翻译中 0%')
})

test('只有运行任务显示翻译中，零进度省略百分比', async () => {
  const card = mount(LibraryGameCard, { props: {
    project: { ...original, chinese_localization: reviewed('official'), last_extract_at: 0 },
    portraitMode: false, canLoadCovers: false, coverRev: 0, selected: false, batchMode: false, launching: false,
  } })
  expect(card.text()).toContain('有中文 · 手动标记 官中')
  const task = { id: 't', project_id: original.id, type: 'translate', status: 'running' }
  await card.setProps({ translationTask: task })
  expect(card.text()).toContain('翻译中')
  expect(card.text()).not.toContain('翻译中 0%')
  await card.setProps({ translationTask: { ...task, progress: { percent: 12 } } })
  expect(card.text()).toContain('翻译中 12%')
  await card.setProps({ translationTask: { ...task, progress: { phase: 'extract', percent: 0 } } })
  expect(card.text()).toContain('流水线运行中')
  await card.setProps({ translationTask: undefined })
  expect(card.text()).toContain('有中文 · 手动标记 官中')
})

test.each(['official', 'community', 'machine', 'unknown'] as const)('人工来源 %s 保留五个工作台入口、提取、运行期查漏', async source => {
  const project = { ...original, chinese_localization: reviewed(source) }
  const workbench = mount(WorkbenchView, {
    props: { project },
    global: { stubs: { DetailOverviewTab: true, DetailVersionsTab: true, DetailHealthTab: true, ProjectSavesCard: true } },
  })
  expect(workbench.findAll('[role="tab"]')).toHaveLength(5)
  const pipeline = mount(TabPipeline, {
    props: { project },
    global: { stubs: { BudgetEstimateCard: true, QualityControlsCard: true, RuntimeObservationsPanel: true } },
  })
  const extract = pipeline.findAll('button').find(button => button.text() === '提取文本')
  expect(extract?.element.disabled).toBe(false)
  const runtime = pipeline.findAll('button').find(button => button.text() === '运行期查漏')!
  expect(runtime.element.disabled).toBe(false)
  await runtime.trigger('click')
  expect(pipeline.find('#workbench-runtime-observations').exists()).toBe(true)
})


test('My Bully 对照摘要只读实际差集，自动来源和旧字段不能推断标签', () => {
  const { wrapper, panel } = mountReview({
    ...original, total_unique: 36039, existing_chinese: 36026, missing: 13, update_added: 0,
    chinese_localization: { ...detected, comparison_state: 'present', source: 'machine', verified: true },
  })
  for (const surface of [wrapper.get('article'), wrapper.findComponent(LibraryQuickDrawer)]) {
    expect(surface.text()).toContain('已有中文 36026 条 · 更新新增 0 条 · 待补 13 条')
    expect(surface.text()).not.toMatch(/待补 36039|机翻|已核验/)
  }
  expect(panel.text()).toContain('有中文')
  expect(panel.text()).not.toContain('人工核验')
})

test('密封包无法确认中文时保留流水线入口，显示未知并省略旧引导', () => {
  const project: ProjectSummary = {
    ...original, name: 'Sickly Days', engine: 'kirikiri', last_extract_at: 5, missing: 0, existing_chinese: 0,
    chinese_localization: { ...pending, comparison_state: 'unknown', reason: '请安装插件' },
    last_extract_reason: '请使用局内 OCR',
    extraction_summary: { state: 'ocr', scripts: 0, dialogues: 0, choices: 0, dictionary: 0, reason: '可切换编码重试' },
  }
  const { wrapper } = mountReview(project)
  const pipeline = mount(TabPipeline, { props: { project }, global: { stubs: { BudgetEstimateCard: true, QualityControlsCard: true } } })
  for (const view of [wrapper, pipeline]) {
    expect(view.text()).toContain('中文未知')
    expect(view.text()).not.toMatch(/无中文|请使用局内 OCR|可切换编码重试|请安装插件|已有中文 0 条/)
  }
  expect(pipeline.text()).toContain('运行期查漏')
})
