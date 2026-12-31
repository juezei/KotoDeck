// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import DetailHeroBanner from '@/views/detail/DetailHeroBanner.vue'
import DetailVersionsTab from '@/views/detail/DetailVersionsTab.vue'
import PipelineStepsGrid from '@/views/workbench/PipelineStepsGrid.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import TabExport from '@/views/workbench/TabExport.vue'
import * as workbench from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import type { ProjectSummary } from '@/api/client'
import * as projectsApi from '@/api/projects'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

const baseGenericProj: ProjectSummary = {
  id: 'nothing_mz',
  name: 'Nothing',
  engine: 'generic',
  game_dir: 'D:\\Games\\Nothing',
  play_status: 'unplayed',
  hook_installed: false,
}

test('吉里吉里旧项目可按编码重新提取并分步翻译、校对和导出，切换安装清除旧提示', async () => {
  const project = {
    ...baseGenericProj, engine: 'kirikiri', active_installation_id: 'old', last_extract_at: 1,
    last_extract_reason: '历史零句', total_unique: 0, hook_installed: true,
  }
  const fetch = vi.spyOn(globalThis, 'fetch')
  const wrapper = mount(TabPipeline, {
    props: { project },
    global: { stubs: { BudgetEstimateCard: true, QualityControlsCard: true } },
  })
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  const encoding = wrapper.get<HTMLSelectElement>('select[aria-label="脚本编码"]')
  expect(Array.from(encoding.element.options, o => o.value)).toEqual(['auto', 'utf-8', 'cp932', 'utf-16-le', 'utf-16-be'])
  expect(wrapper.text()).not.toMatch(/历史零句|已挂载|卸载还原/)
  expect(button('暂不支持挂载').element.disabled).toBe(true)
  expect(button('暂不支持全自动流水线').element.disabled).toBe(true)
  expect(button('需先提取文本').element.disabled).toBe(true)
  await encoding.setValue('utf-16-le')
  await button('重新提取').trigger('click')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/nothing_mz/extract'), expect.objectContaining({
    method: 'POST', body: JSON.stringify({ background: true, encoding: 'utf-16-le' }),
  }))
  expect(encoding.element.value).toBe('utf-16-le')
  const extracted: ProjectSummary = { ...project, total_unique: 17, extraction_summary: {
    state: 'partial', scripts: 3, dialogues: 20, choices: 2, dictionary: 1, reason: '跳过一个脚本',
  } }
  await wrapper.setProps({ project: extracted })
  expect(wrapper.text()).toContain('已提取部分内容')
  expect(wrapper.text()).toContain('本次读取 3 个脚本 · 对白及旁白 20 句 · 选项 2 条 · 词典 1 条')
  expect(wrapper.text()).toContain('跳过一个脚本')
  const translate = vi.spyOn(workbench, 'startTranslate').mockResolvedValue({ task_id: 't1' })
  vi.spyOn(workbench, 'subscribeTaskStream').mockReturnValue(() => {})
  await button('开始翻译').trigger('click')
  expect(translate).toHaveBeenCalledWith(project.id, { translation_scope: 'missing' })
  await button('去校对').trigger('click')
  expect(useAppStore().workbenchTab).toBe('proofread')
  await button('导出词典与译文包').trigger('click')
  expect(useAppStore().workbenchTab).toBe('export')
  const tab = mount(TabExport, { props: { project: extracted } })
  expect(tab.findAll('button').find(b => b.text() === '导出 MTool JSON')!.element.disabled).toBe(false)
  tab.unmount()
  await wrapper.setProps({ project: { ...project, active_installation_id: 'new' } })
  expect(encoding.element.value).toBe('auto')
  expect(wrapper.text()).toContain('可尝试提取')
  expect(wrapper.text()).not.toContain('跳过一个脚本')
  await button('局内 OCR 伴随窗').trigger('click')
  expect(wrapper.emitted('toggleOverlay')).toHaveLength(1)
  wrapper.unmount()
})

test.each(['kirikiri', 'wolf'])('%s 升级版本禁用自动翻译和挂载', async engine => {
  const project = { ...baseGenericProj, engine }
  const upgrade = vi.spyOn(projectsApi, 'upgradeProjectVersion').mockResolvedValue({ task_id: 'u1' })
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  const wrapper = mount(DetailVersionsTab, {
    props: { project },
    global: { stubs: { ProjectVersionsSection: true, UpgradeDiffPreview: true, ProjectLaunchOptionsSection: true } },
  })
  expect(wrapper.text()).not.toMatch(/自动挂载|仅补翻新增文本/)
  await wrapper.get('input[type="text"]').setValue('D:/New')
  await wrapper.findAll('button').find(b => b.text() === '升级版本')!.trigger('click')
  expect(upgrade).toHaveBeenCalledWith(project.id, {
    new_game_dir: 'D:/New', migrate_saves: true, auto_mount: false, auto_extract: true, auto_translate: false,
    translate_only_added: false,
  })
  wrapper.unmount()
})

test.each([0, 18])('Wolf 提取 %i 句仍显示来源说明，无脚本编码选项', total_unique => {
  const project = { ...baseGenericProj, engine: 'wolf', total_unique, last_extract_reason: '未读取封包内容' }
  const wrapper = mount(TabPipeline, { props: { project } })
  expect(wrapper.text()).toContain('未读取封包内容')
  expect(wrapper.find('[aria-label="脚本编码"]').exists()).toBe(false)
  wrapper.unmount()
})

test('DetailHeroBanner 支持手动切换引擎与点击「重识」逃生口（问题 62）', async () => {
  const updSpy = vi.spyOn(projectsApi, 'updateProjectMeta').mockResolvedValue({
    result: { ok: true },
    project: { ...baseGenericProj, engine: 'rpgmaker' },
  })
  const redetectSpy = vi.spyOn(projectsApi, 'redetectProjectEngine').mockResolvedValue({
    result: {
      previous_engine: 'generic',
      detected_engine: 'rpgmaker',
      display_name: 'RPG Maker MV/MZ',
      changed: true,
      game_dir: 'D:\\Games\\Nothing',
    },
    project: { ...baseGenericProj, engine: 'rpgmaker' },
  })

  const w = mount(DetailHeroBanner, {
    props: { project: baseGenericProj, favorite: false },
  })

  const sel = w.get('select[aria-label="游戏引擎"]')
  await sel.setValue('rpgmaker')
  await flushPromises()
  expect(updSpy).toHaveBeenCalledWith('nothing_mz', { engine: 'rpgmaker' })

  const redetectBtn = w.findAll('button').find((b) => b.text().includes('重识'))
  expect(redetectBtn).toBeTruthy()
  await redetectBtn!.trigger('click')
  await flushPromises()
  expect(redetectSpy).toHaveBeenCalledWith('nothing_mz')
  w.unmount()
})

test('PipelineStepsGrid STEP 1 发出 change-engine 与 redetect-engine 事件（问题 62）', async () => {
  const w = mount(PipelineStepsGrid, {
    props: {
      project: baseGenericProj,
      totalLines: 0,
      translatedLines: 0,
      progressPct: 0,
      busyStep: null,
      running: false,
    },
  })

  const sel = w.get('select[aria-label="步骤一引擎选择"]')
  await sel.setValue('rpgmaker')
  expect(w.emitted('change-engine')?.[0]).toEqual(['rpgmaker'])

  const btn = w.findAll('button').find((b) => b.text().includes('重新识别'))
  expect(btn).toBeTruthy()
  await btn!.trigger('click')
  expect(w.emitted('redetect-engine')).toHaveLength(1)
  w.unmount()
})
