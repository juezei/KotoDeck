import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { Compass } from 'lucide-vue-next'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import { getEngineCapabilities, isEngineMountSupported } from '@/api/projects'
import * as workbench from '@/api/workbench'
import LibraryGuide from '@/components/LibraryGuide.vue'
import WorkbenchGuide from '@/components/WorkbenchGuide.vue'
import { useAppStore } from '@/stores/app'
import { guideExtractionKey, useFirstGuide } from '@/stores/firstGuide'
import TabExport from '@/views/workbench/TabExport.vue'

const project: ProjectSummary = {
  id: 'witch', name: 'Witch House', engine: 'rpgmaker_rgss', game_dir: 'D:/WitchHouse',
  total_unique: 967, translated: 0, last_extract_at: 100,
}

function reload() {
  setActivePinia(createPinia())
  useFirstGuide().initialize(false)
}

function showGuide(changes: Partial<ProjectSummary> = {}) {
  return mount(WorkbenchGuide, {
    props: { project: { ...project, ...changes }, launching: false, mounting: false },
  })
}

enableAutoUnmount(afterEach)
beforeEach(() => {
  localStorage.clear()
  reload()
  useFirstGuide().setActive(true)
})
afterEach(() => vi.restoreAllMocks())

test.each(['rpgmaker_rgss', 'godot', 'wolf'])('%s 离线引擎可导出 MTool JSON，单独保留挂载和补丁限制', engine => {
  expect(getEngineCapabilities(engine)).toMatchObject({
    canStaticExtract: true, canExportMtool: true, canMount: false, canExportPatch: false,
  })
  const game = { ...project, engine }
  useFirstGuide().viewed.add(guideExtractionKey(game))
  reload()
  const guide = showGuide(game)
  expect(guide.text()).toContain('已查看')
  expect(guide.text()).toContain('导出待翻模板')
  expect(guide.text()).toContain('去导出')
  expect(guide.text()).not.toMatch(/挂载译文|完成向导/)
})

test('离线项目从导出页成功导出后重开仍可完成，重新提取后需再次导出', async () => {
  const translated = { ...project, translated: 1 }
  const out = 'D:/译文/Witch House.ntpack'
  vi.spyOn(workbench, 'exportNtpack').mockResolvedValue({ result: {
    out, entries_count: 1, matched_extracted_count: 1,
  } })
  const tab = mount(TabExport, { props: { project: translated } })
  await tab.findAll('button').find(b => b.text() === '导出 .ntpack')!.trigger('click')
  await flushPromises()
  reload()
  const guide = showGuide(translated)
  expect(guide.text()).toContain('译文包已导出')
  expect(guide.get('p[title$=".ntpack"]').attributes('title')).toBe(out)
  expect(guide.text()).toContain('完成向导')
  await guide.setProps({ project: { ...translated, last_extract_at: 101 } })
  expect(guide.text()).toContain('第 4 步 · 导出译文包')
  expect(guide.text()).not.toContain(out)
})

test('Ren’Py 卸载后重开保留曾成功挂载，安装切换后失效', async () => {
  const game = { ...project, engine: 'renpy', total_unique: 64, translated: 2, hook_installed: false }
  useFirstGuide().mountedByExtraction.add(guideExtractionKey(game))
  reload()
  const guide = showGuide(game)
  expect(guide.text()).toContain('曾成功挂载')
  expect(guide.text()).toContain('完成向导')
  expect(guide.text()).not.toContain('卸载还原')
  await guide.setProps({ project: { ...game, active_installation_id: 'inst_2' } })
  expect(guide.text()).toContain('挂载译文')
  expect(guide.text()).not.toContain('完成向导')
})

test.each([
  ['nscripter', 'auto', '仅 OCR · 原版启动'],
  ['godot', 'auto', '提取到 0 句'],
])('%s 可直接完成向导，关闭后重开应用保持关闭', async (engine, translation_mode, heading) => {
  const guide = showGuide({ engine, translation_mode, total_unique: 0, last_extract_reason: '资源无明文' })
  expect(guide.text()).toContain(heading)
  expect(guide.findComponent(Compass).exists()).toBe(true)
  expect(guide.text()).not.toMatch(/已导出|已挂载|跳过向导|游戏运行中/)
  if (engine === 'godot') expect(guide.text()).toContain('资源无明文')
  expect(guide.text()).toContain('局内 OCR 伴随窗')
  await guide.findAll('button').find(b => b.text() === '完成向导')!.trigger('click')
  expect(useFirstGuide().active).toBe(false)
  reload()
  expect(useFirstGuide().active).toBe(false)
})

test.each(['unknown_xyz', '', '   ', 'nscripter'])('引擎「%s」进入概览，忽略旧句数与挂载状态', async engine => {
  const game = { ...project, engine, translated: 2, hook_installed: true }
  const caps = getEngineCapabilities(engine)
  expect(caps).toMatchObject({
    canStaticExtract: false, canMount: false, canExportPatch: false, canExportMtool: false, tier: 'ocr_only',
  })
  expect(isEngineMountSupported(engine)).toBe(false)
  const library = mount(LibraryGuide, { props: { project: game, adding: false } })
  expect(library.text()).toContain('仅 OCR')
  useAppStore().workbenchTab = 'pipeline'
  await library.get('button').trigger('click')
  expect(useAppStore().workbenchTab).toBe('overview')
  const guide = showGuide(game)
  expect(guide.text()).toContain('仅 OCR')
  expect(guide.findAll('button').map(b => b.text()).join(' ')).not.toMatch(/挂载|提取|导出|卸载/)
})

test('吉里吉里历史 0 句可进入流水线，当前安装无脚本时保留重试、词典和 OCR', async () => {
  const game = { ...project, engine: 'kirikiri', total_unique: 0, last_extract_reason: '旧版仅 OCR', hook_installed: true }
  expect(getEngineCapabilities(game.engine)).toMatchObject({
    canStaticExtract: true, canMount: false, canExportPatch: false, canExportMtool: true, tier: 'extract_only',
  })
  const library = mount(LibraryGuide, { props: { project: game, adding: false } })
  expect(library.text()).toContain('可尝试提取')
  await library.get('button').trigger('click')
  expect(useAppStore().workbenchTab).toBe('pipeline')
  const guide = showGuide(game)
  expect(guide.text()).not.toMatch(/旧版仅 OCR|完成向导|卸载还原/)
  await guide.setProps({ project: { ...game, extraction_summary: {
    state: 'ocr', scripts: 0, dialogues: 0, choices: 0, dictionary: 0, reason: '没有可读脚本',
  } } })
  expect(guide.text()).toContain('没有可读脚本')
  expect(guide.text()).toContain('导入现成词典')
  expect(guide.text()).toContain('局内 OCR 伴随窗')
  await guide.setProps({ project: { ...game, total_unique: 2, translated: 1, extraction_summary: {
    state: 'script', scripts: 1, dialogues: 2, choices: 0, dictionary: 0, reason: '',
  } } })
  expect(guide.text()).toContain('已提取脚本')
  expect(guide.text()).toContain('去导出')
  expect(guide.text()).not.toMatch(/挂载译文|已挂载|卸载还原/)
})

test('显式 generic 可明文扫描和导出模板，未提取时引导进入流水线', async () => {
  const game = { ...project, engine: 'generic', total_unique: 0, last_extract_at: 0 }
  expect(getEngineCapabilities(game.engine)).toMatchObject({
    canStaticExtract: true, canMount: false, canExportPatch: false, canExportMtool: true, tier: 'extract_only',
  })
  const library = mount(LibraryGuide, { props: { project: game, adding: false } })
  expect(library.text()).toContain('明文扫描 / OCR')
  await library.get('button').trigger('click')
  expect(useAppStore().workbenchTab).toBe('pipeline')
  const guide = showGuide(game)
  expect(guide.text()).toContain('明文扫描 / OCR')
  expect(guide.text()).toContain('跳过向导')
  expect(guide.text()).not.toMatch(/完成向导|仅 OCR/)
})
