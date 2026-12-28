// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import LibraryGameCard from '@/components/LibraryGameCard.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import ProjectMetadataLookup from '@/components/ProjectMetadataLookup.vue'
import ProjectSavesCard from '@/views/detail/ProjectSavesCard.vue'
import DetailHeroBanner from '@/views/detail/DetailHeroBanner.vue'
import { matchesProjectSearch } from '@/utils/projectSearch'
import type { ProjectSummary } from '@/api/client'
import { getProjectCapabilities, launchMessage } from '@/api/projects'
import * as systemApi from '@/api/system'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

test('Digital 旧运行时显示原版启动和 OCR，切换兼容安装后恢复挂载', async () => {
  const reason = "Ren'Py 6.10.2e（Python 2.5）版本过旧，无法挂载汉化补丁。仅支持原版启动，可使用局内 OCR 翻译。"
  const project = {
    id: 'digital', name: 'Digital: A Love Story', engine: 'renpy', game_dir: 'D:/renpy-old-digital/game',
    total_lines: 181, translated_lines: 2, hook_installed: true, mount_block_reason: reason,
  }
  expect(getProjectCapabilities(project)).toMatchObject({ canStaticExtract: true, canMount: false, canExportPatch: false })
  expect(launchMessage({ mount_block_reason: reason }, '已启动')).toContain('已原版启动。' + reason)
  const drawer = mount(LibraryQuickDrawer, { props: { project } })
  const hero = mount(DetailHeroBanner, { props: { project, favorite: false } })
  for (const view of [drawer, hero]) {
    expect(view.text()).toContain(reason)
    expect(view.text()).not.toMatch(/已挂载|卸载补丁|Loader 生效/)
    expect(view.find('button[role="switch"]').exists()).toBe(false)
  }
  await drawer.setProps({ project: { ...project, mount_block_reason: '', hook_installed: false } })
  expect(drawer.find('button[role="switch"]').exists()).toBe(true)
  drawer.unmount()
  hero.unmount()
})

test('True Remembrance 旧库残留句数和挂载标记时，卡片、抽屉与详情统一提示实验性离线提取', async () => {
  const project = {
    id: 'true', name: 'True Remembrance', original_title: 'kirikiri true remembrance',
    engine: 'kirikiri', game_dir: 'D:/kirikiri-true-remembrance/game', total_lines: 12, translated_lines: 0, hook_installed: true,
  }
  const card = mount(LibraryGameCard, { props: {
    project, portraitMode: false, canLoadCovers: false, coverRev: 0, selected: false, batchMode: false, launching: false,
  } })
  const drawer = mount(LibraryQuickDrawer, { props: { project } })
  const hero = mount(DetailHeroBanner, { props: { project, favorite: false } })
  for (const component of [card, drawer, hero]) {
    expect(component.text()).toContain('离线提取（实验性）')
    expect(component.text()).not.toMatch(/仅 OCR|已挂载|卸载补丁|Loader 生效/)
    await component.setProps({ project: { ...project, extraction_summary: {
      state: 'dictionary', scripts: 0, dialogues: 0, choices: 0, dictionary: 12, reason: '未读到剧情',
    } } })
    expect(component.text()).toContain('仅提取到词典')
    component.unmount()
  }
  const lookup = mount(ProjectMetadataLookup, { props: { project } })
  expect(lookup.get('input').element.value).toBe('true remembrance')
  lookup.unmount()
})

test('已提取但未翻译的游戏在卡片与详情头统一展示「已提取」语义', () => {
  const proj: ProjectSummary = {
    id: 'p_extracted',
    name: 'Scarlet Law',
    engine: 'renpy',
    game_dir: 'D:\\Games\\Scarlet Law',
    total_lines: 420,
    translated_lines: 0,
    hook_installed: false,
  }
  const card = mount(LibraryGameCard, {
    props: {
      project: proj,
      portraitMode: false,
      canLoadCovers: false,
      coverRev: 0,
      selected: false,
      batchMode: false,
      launching: false,
    },
  })
  expect(card.text()).toContain('已提取')
  expect(card.text()).not.toContain('未翻译')
  card.unmount()

  const hero = mount(DetailHeroBanner, {
    props: { project: proj, favorite: false },
  })
  expect(hero.text()).toContain('已提取 420 句 · 待翻译')
  hero.unmount()
})

test('matchesProjectSearch 支持忽略空格/符号差异、全角归一化、隐藏中文检索名 search_title_zh 与多词 AND 容错搜索', () => {
  const proj: ProjectSummary = {
    id: 'sky_1',
    name: 'The Sky Above (PT-BR)',
    original_title: 'The Sky Above',
    title_zh: '苍穹之上',
    engine: 'tyrano',
    rj_code: 'RJ01234567',
    game_dir: 'D:\\Games\\The Sky Above (PT-BR)',
  }
  expect(matchesProjectSearch(proj, 'theskyabove')).toBe(true)
  expect(matchesProjectSearch(proj, 'ptbr')).toBe(true)
  expect(matchesProjectSearch(proj, 'sky   tyrano')).toBe(true)
  expect(matchesProjectSearch(proj, 'Ｓｋｙ－Ａｂｏｖｅ')).toBe(true)
  expect(matchesProjectSearch(proj, 'rj01234567')).toBe(true)
  expect(matchesProjectSearch(proj, '不存在的游戏')).toBe(false)

  // 无权威译名但有隐藏 Google 翻译检索名：卡片不展示，但搜索框能命中
  const hiddenProj: ProjectSummary = {
    id: 'hidden_1',
    name: 'Shadow Chronicle',
    original_title: 'Shadow Chronicle',
    title_zh: '',
    search_title_zh: '暗影编年史',
    engine: 'renpy',
    game_dir: 'D:\\Games\\Shadow Chronicle',
  }
  expect(matchesProjectSearch(hiddenProj, '暗影编年史')).toBe(true)
  expect(matchesProjectSearch(hiddenProj, '编年史 renpy')).toBe(true)
  const hiddenCard = mount(LibraryGameCard, {
    props: {
      project: hiddenProj,
      portraitMode: false,
      canLoadCovers: false,
      coverRev: 0,
      selected: false,
      batchMode: false,
      launching: false,
    },
  })
  expect(hiddenCard.text()).toContain('Shadow Chronicle')
  expect(hiddenCard.text()).not.toContain('暗影编年史')
  hiddenCard.unmount()
})

test('ProjectSavesCard 在尚未生成存档或目录无文件时禁用「立即备份存档」按钮', async () => {
  const proj: ProjectSummary = {
    id: 'p_nosave',
    name: 'FreshGame',
    engine: 'renpy',
    game_dir: 'D:\\Games\\FreshGame',
  }
  const spy = vi.spyOn(systemApi, 'fetchProjectSaveDirs').mockResolvedValueOnce({
    primary: 'C:\\Users\\demo\\AppData\\Roaming\\RenPy\\FreshGame',
    candidates: [
      {
        path: 'C:\\Users\\demo\\AppData\\Roaming\\RenPy\\FreshGame',
        label: 'RenPy AppData',
        exists: false,
        file_count: 0,
        size: 0,
      },
    ],
  })

  const w1 = mount(ProjectSavesCard, { props: { project: proj } })
  await flushPromises()
  const btn1 = w1.findAll('button').find((b) => b.text().includes('立即备份存档'))!
  expect(btn1.attributes('disabled')).toBeDefined()
  expect(btn1.attributes('title')).toContain('尚未生成存档目录')
  w1.unmount()

  spy.mockResolvedValueOnce({
    primary: 'C:\\Users\\demo\\AppData\\Roaming\\RenPy\\FreshGame',
    candidates: [
      {
        path: 'C:\\Users\\demo\\AppData\\Roaming\\RenPy\\FreshGame',
        label: 'RenPy AppData',
        exists: true,
        file_count: 3,
        size: 4096,
      },
    ],
  })
  const w2 = mount(ProjectSavesCard, { props: { project: proj } })
  await flushPromises()
  const btn2 = w2.findAll('button').find((b) => b.text().includes('立即备份存档'))!
  expect(btn2.attributes('disabled')).toBeUndefined()
  w2.unmount()
})

test('项目 WebDAV 按备份快照启用，并持久显示同步失败', async () => {
  const game = { id: 'with_backup', name: 'Game', engine: 'renpy', game_dir: 'Game' }
  vi.spyOn(systemApi, 'fetchProjectSaveDirs').mockResolvedValue({ primary: '', candidates: [] })
  vi.spyOn(systemApi, 'fetchSaves')
    .mockResolvedValueOnce({ vault_dir: 'vault', backups: [{ id: 'snapshot', project_id: game.id }] })
    .mockResolvedValueOnce({ vault_dir: 'vault', backups: [] })
  const sync = vi.spyOn(systemApi, 'syncSavesCloud').mockRejectedValue(new Error('连接超时'))
  const w = mount(ProjectSavesCard, { props: { project: game } })
  const syncButton = () => w.findAll('button').find((b) => b.text().includes('WebDAV 云同步'))!

  await flushPromises()
  expect(syncButton().attributes('disabled')).toBeUndefined()
  await syncButton().trigger('click')
  await flushPromises()
  expect(sync).toHaveBeenCalledWith(game.id, 'both')
  expect(w.get('[role="alert"]').text()).toContain('连接超时')

  await w.setProps({ project: { ...game, id: 'no_backup' } })
  await flushPromises()
  expect(syncButton().attributes('disabled')).toBeDefined()
  expect(w.find('[role="alert"]').exists()).toBe(false)
  w.unmount()
})
