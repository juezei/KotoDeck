import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import * as workbench from '@/api/workbench'
import * as projects from '@/api/projects'
import LibraryStatsModal from '@/components/LibraryStatsModal.vue'
import VersionMatchModal from '@/components/VersionMatchModal.vue'
import { useToastStore } from '@/stores/toast'
import TabExport from '@/views/workbench/TabExport.vue'

// 2026-12-26 全面测试报告 #108，Butterfly Soup 的 17 条词库仅命中 2/64。
const butterfly = {
  id: 'butterfly', name: 'Butterfly Soup', engine: 'renpy', game_dir: 'ButterflySoup-2.20-pc',
  total_unique: 64, translated: 2, cache_size: 17,
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.restoreAllMocks())

async function exportFromTab(button: string, project = butterfly) {
  const wrapper = mount(TabExport, { props: { project } })
  const btn = wrapper.findAll('button').find((b) => b.text() === button)
  expect(btn).toBeDefined()
  await btn!.trigger('click')
  await flushPromises()
  wrapper.unmount()
  return useToastStore().items[0]?.message
}

test.each([
  ['exportStandalonePatch', '导出补丁 ZIP', 'patch.zip'],
  ['exportRenpyTl', '导出 tl/schinese', 'nexttrans_strings.rpy'],
  ['exportNtpack', '导出 .ntpack', 'butterfly.ntpack'],
] as const)('%s 优先展示本作命中，保留额外、总数和路径', async (api, button, file) => {
  vi.spyOn(workbench, api).mockResolvedValue({ result: {
    out: file, entries: 17, entries_count: 17, matched_extracted_count: 2, extra_entries_count: 15,
  } })
  expect(await exportFromTab(button)).toContain(`（本作命中 2 条，额外 15 条，共 17 条）：${file}`)
})

test('MTool 待翻模板展示零命中，另列原文和角色名', async () => {
  vi.spyOn(workbench, 'exportMtool').mockResolvedValue({ result: {
    out: 'template.json', total: 65, translated: 0, entries_count: 65,
    matched_extracted_count: 0, extra_entries_count: 1, untranslated_count: 64,
  } })
  expect(await exportFromTab('导出 MTool JSON', { ...butterfly, translated: 0 }))
    .toContain('本作命中 0 条，额外 1 条，待翻原文 64 条，共 65 条')
})

test('兼容旧版导出的总条数、译文数和路径别名', async () => {
  vi.spyOn(workbench, 'exportStandalonePatch').mockResolvedValue({ result: { count: 17, zip_path: 'old.zip' } })
  expect(await exportFromTab('导出补丁 ZIP')).toContain('（共 17 条）：old.zip')
  vi.spyOn(workbench, 'exportMtool').mockResolvedValue({ result: { total: 64, translated: 2, path: 'old.json' } })
  await exportFromTab('导出 MTool JSON')
  expect(useToastStore().items[1].message).toContain('（本作命中 2 条，共 64 条）：old.json')
})

test('Witch House 导入 17 条无命中词条后，匹配版本仍显示已译 0 句', () => {
  const matchedProject = {
    id: 'witch', name: 'Witch House', engine: 'rpgmaker_rgss', game_dir: 'WitchHouse',
    total_unique: 967, translated: 0, cache_size: 17,
  }
  const wrapper = mount(VersionMatchModal, { props: { context: { matchedProject, pickedPath: 'NewVersion' } } })
  expect(wrapper.text()).toContain('已译 0 句')
  wrapper.unmount()
})

test('游戏库已汉化汇总只显示有中文、已挂载与本作词库命中', async () => {
  vi.spyOn(projects, 'fetchLibraryAnalytics').mockResolvedValue({
    year: 2026, available_years: [2026],
    overview: {
      total_games: 15, total_play_seconds: 0, total_launches: 0, translated_games: 2,
      chinese_games: 1, mounted_games: 0, dict_translated_games: 1,
      covered_games: 0, missing_meta_games: 0, active_days: 0, longest_streak: 0,
      peak_day: '', peak_day_seconds: 0,
    },
    status_counts: {}, engine_counts: {}, top_played: [], heatmap: [],
  })
  const wrapper = mount(LibraryStatsModal)
  await flushPromises()
  expect(wrapper.text()).toContain('15 / 2')
  expect(wrapper.text()).toContain('有中文 1 · 挂载 0 · 词库命中 1')
  wrapper.unmount()
})


test.each(['wolf', 'unity', 'rpgmaker', 'renpy', 'kirikiri', 'generic', 'godot', 'rpgmaker_rgss', 'tyrano'])('%s 合并后可直接导出 MTool JSON 已有译文', async engine => {
  const spy = vi.spyOn(workbench, 'exportMtool').mockResolvedValue({ result: {
    out: 'ManualTransFile.json', total: 2, translated: 2,
  } })
  const project = { ...butterfly, engine, existing_chinese: 2, translated: 0 }
  expect(await exportFromTab('导出 MTool JSON', project)).toContain('ManualTransFile.json')
  expect(spy).toHaveBeenCalledWith(project.id, { include_empty: false })
})
